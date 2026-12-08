"""TTS streaming, reply tracking, migration, config and options flows."""

from __future__ import annotations

import asyncio

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.tts import TTSAudioRequest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelector

from custom_components.soniox.agent_turn import SpokenReply, played_text

from .conftest import API_KEY, setup_entry


def tts_entity(hass: HomeAssistant, entry: MockConfigEntry):
    from homeassistant.components.tts import get_engine_instance

    entity_id = er.async_get(hass).async_get_entity_id(
        "tts", "soniox", f"{entry.entry_id}-tts"
    )
    return get_engine_instance(hass, entity_id)


async def _message(*chunks: str):
    for chunk in chunks:
        yield chunk


async def _stream(hass, entry, *chunks):
    response = await tts_entity(hass, entry).async_stream_tts_audio(
        TTSAudioRequest(language="en", options={}, message_gen=_message(*chunks))
    )
    return [c async for c in response.data_gen]


# The TTS websocket keeps its heartbeat; aiohttp re-arms it if data lands in
# the same tick as close (pre-existing, harmless).
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_tts_stream_auth_and_model(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    assert await asyncio.wait_for(_stream(hass, entry, "Hello ", "there."), timeout=5)
    session = fake_soniox.tts_sessions[0]
    assert session["headers"]["Authorization"] == f"Bearer {API_KEY}"
    assert "api_key" not in session["config"]
    assert session["config"]["model"] == "tts-rt-v2"
    assert "return_timestamps" not in session["config"]
    assert session["text"] == "Hello there."
    assert entry.runtime_data.last_reply is None


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_tts_stream_records_reply(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass, {"stt_agent_text": True})
    await asyncio.wait_for(_stream(hass, entry, "Which ", "room?"), timeout=5)
    assert fake_soniox.tts_sessions[0]["config"]["return_timestamps"] is True
    reply = entry.runtime_data.last_reply
    assert reply is not None
    assert reply.text == "Which room?"
    assert "".join(reply.chars) == "Which room?"
    assert reply.char_end_times[-1] == 1.1


async def test_migration_moves_retired_models(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(
        hass,
        {"stt_model": "stt-rt-v4", "tts_model": "tts-rt-v1", "tts_voice": "Kenji"},
        minor_version=1,
    )
    assert entry.state is ConfigEntryState.LOADED
    assert entry.minor_version == 2
    assert entry.options["stt_model"] == "stt-rt-v6"
    assert entry.options["tts_model"] == "tts-rt-v2"
    assert entry.options["tts_voice"] == "Kenji"


async def test_migration_keeps_custom_models(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(
        hass, {"stt_model": "stt-rt-v7", "tts_model": "tts-rt-v3"}, minor_version=1
    )
    assert entry.options["stt_model"] == "stt-rt-v7"
    assert entry.options["tts_model"] == "tts-rt-v3"


async def test_api_key_field_is_masked(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    for result in (
        await hass.config_entries.flow.async_init("soniox", context={"source": "user"}),
        await entry.start_reconfigure_flow(hass),
    ):
        selector = result["data_schema"].schema["api_key"]
        assert isinstance(selector, TextSelector)
        assert selector.config["type"] == "password"


async def test_options_flow(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    defaults = {str(key): key.default() for key in result["data_schema"].schema}
    assert defaults["stt_model"] == "stt-rt-v6"
    assert defaults["stt_endpoint_delay_ms"] == 1500
    assert defaults["stt_max_duration"] == 15
    assert defaults["stt_entity_context"] is True
    assert defaults["stt_lock_speaker"] is False
    assert defaults["stt_agent_text"] is False
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {**defaults, "stt_lock_speaker": True, "stt_endpoint_sensitivity": 0.3},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["stt_lock_speaker"] is True
    assert entry.options["stt_endpoint_sensitivity"] == 0.3


def test_played_text_with_timestamps():
    reply = SpokenReply(text="Hello world", started=100.0)
    reply.add_timestamps(list("Hello world"), [(i + 1) * 0.1 for i in range(11)])
    assert played_text(reply, 100.0) is None  # nothing heard yet
    assert played_text(reply, 100.55) == "Hello"
    assert played_text(reply, 102.0) == "Hello world"
    assert played_text(reply, 100.0 + 1.1 + 8.5) is None  # too old


def test_played_text_estimates_without_timestamps():
    reply = SpokenReply(text="a" * 30, started=0.0)  # ~2 s at 15 chars/s
    assert played_text(reply, 1.0) == "a" * 15
    assert played_text(reply, 5.0) == "a" * 30
    assert played_text(reply, 11.0) is None


def test_played_text_strips_audio_tags():
    reply = SpokenReply(text="[laughs] Sure thing!", started=0.0)
    assert played_text(reply, 3.0) == " Sure thing!"
    assert played_text(SpokenReply(text="[sighs]", started=0.0), 3.0) is None

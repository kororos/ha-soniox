"""Speech-to-text behaviour against a fake Soniox server."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
)
from homeassistant.components.stt import PartialSpeechResult, SpeechResultState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar

from custom_components.soniox.agent_turn import SpokenReply

from .conftest import API_KEY, METADATA, AudioSource, setup_entry, stt_entity, tokens


async def _transcribe(hass, entry, audio=None):
    return await asyncio.wait_for(
        stt_entity(hass, entry).internal_async_process_audio_stream(
            METADATA, audio or AudioSource()
        ),
        timeout=5,
    )


def _say_at(chunk: int, *responses: dict):
    """Reply with responses once the given 100 ms chunk has arrived."""
    return lambda total: list(responses) if total == 3200 * chunk else []


async def test_returns_at_endpoint_while_audio_keeps_coming(hass: HomeAssistant, fake_soniox):
    """A TV keeps the audio going; the command still ends at Soniox's <end>."""
    entry = await setup_entry(hass)

    def script(total):
        if total == 3200 * 5:
            return [
                tokens(("Turn",), (" on",), (" the",), (" lights",)),
                tokens(("<end>",)),
            ]
        if total > 3200 * 5:
            return [tokens((" breaking",), (" news",), final=False)]
        return []

    fake_soniox.on_audio = script
    audio = AudioSource()  # never ends on its own
    result = await _transcribe(hass, entry, audio)
    assert result.result == SpeechResultState.SUCCESS
    assert result.text == "Turn on the lights"
    assert audio.sent < 20

    session = fake_soniox.stt_sessions[0]
    assert session["headers"]["Authorization"] == f"Bearer {API_KEY}"
    config = session["config"]
    assert "api_key" not in config
    assert config["model"] == "stt-rt-v6"
    assert config["enable_endpoint_detection"] is True
    assert config["max_endpoint_delay_ms"] == 1500
    assert "endpoint_sensitivity" not in config
    assert "endpoint_latency_adjustment_level" not in config
    assert "enable_speaker_diarization" not in config
    assert "enable_agent_text_input" not in config
    assert config["context"]["general"][0] == {
        "key": "domain",
        "value": "Smart home voice assistant",
    }


async def test_endpoint_without_text_keeps_listening(hass: HomeAssistant, fake_soniox):
    """An <end> before any words must not end the command empty."""
    entry = await setup_entry(hass)

    def script(total):
        if total == 3200 * 2:
            return [tokens(("<end>",))]
        if total == 3200 * 6:
            return [tokens(("Hello",)), tokens(("<end>",))]
        return []

    fake_soniox.on_audio = script
    assert (await _transcribe(hass, entry)).text == "Hello"


async def test_max_duration_backstop_finalizes(hass: HomeAssistant, fake_soniox):
    """Speech that never reaches an endpoint is cut off and finalized."""
    entry = await setup_entry(hass, {"stt_max_duration": 1})
    fake_soniox.on_audio = _say_at(1, tokens(("Turn",), (" off",), (" the",), (" TV",)))
    fake_soniox.on_finalize = lambda: [tokens((" please",)), tokens(("<fin>",))]
    loop = asyncio.get_running_loop()
    started = loop.time()
    result = await _transcribe(hass, entry)
    assert 0.9 < loop.time() - started < 2.5
    assert result.text == "Turn off the TV please"
    assert ("json", {"type": "finalize"}) in fake_soniox.stt_sessions[0]["frames"]


async def test_no_speech_returns_empty_success(hass: HomeAssistant, fake_soniox):
    """Silence ends as 'no text recognized', not as a stream failure."""
    entry = await setup_entry(hass)
    with patch("custom_components.soniox.stt._NO_SPEECH_TIMEOUT", 0.5):
        result = await _transcribe(hass, entry)
    assert result.result == SpeechResultState.SUCCESS
    assert result.text == ""


async def test_finalize_unanswered_gives_up(hass: HomeAssistant, fake_soniox):
    """If Soniox never answers finalize, return what we have."""
    entry = await setup_entry(hass, {"stt_max_duration": 1})
    fake_soniox.on_audio = _say_at(1, tokens(("Hi",)))
    fake_soniox.on_finalize = lambda: []
    with patch("custom_components.soniox.stt._FINALIZE_TIMEOUT", 0.3):
        assert (await _transcribe(hass, entry)).text == "Hi"


async def test_stream_end_finishes(hass: HomeAssistant, fake_soniox):
    """When Home Assistant ends the audio, Soniox's finished reply ends it."""
    entry = await setup_entry(hass)
    fake_soniox.on_end = lambda: [
        tokens(("What",), (" time",), (" is",), (" it",)),
        {"tokens": [], "finished": True},
    ]
    result = await _transcribe(hass, entry, AudioSource(chunks=3))
    assert result.text == "What time is it"
    assert fake_soniox.stt_sessions[0]["frames"][-1] == ("end", None)


async def test_soniox_error(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    fake_soniox.on_audio = _say_at(1, {"error_code": 400, "error_message": "bad"})
    assert (await _transcribe(hass, entry)).result == SpeechResultState.ERROR


async def test_lock_speaker_drops_other_voices(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass, {"stt_lock_speaker": True})
    fake_soniox.on_audio = _say_at(
        3,
        tokens(("Turn", "1"), (" off", "1"), (" Breaking", "2"), (" news", "2")),
        tokens((" the", "1"), (" heater", "1")),
        tokens(("<end>",)),
    )
    assert (await _transcribe(hass, entry)).text == "Turn off the heater"
    assert fake_soniox.stt_sessions[0]["config"]["enable_speaker_diarization"] is True


async def test_partials_are_yielded(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    fake_soniox.on_audio = lambda total: {
        3200: [tokens(("Turn",), (" on",), final=False)],
        6400: [tokens(("Turn",), (" on",)), tokens((" the",), final=False)],
        9600: [tokens((" the",), (" fan",)), tokens(("<end>",))],
    }.get(total, [])
    results = [
        r
        async for r in stt_entity(hass, entry).internal_async_process_audio_stream_with_progress(
            METADATA, AudioSource()
        )
    ]
    partials = [r.text for r in results if isinstance(r, PartialSpeechResult)]
    assert partials == ["Turn on", "Turn on the", "Turn on the fan"]
    assert results[-1].text == "Turn on the fan"


async def test_endpoint_options_sent(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(
        hass,
        {
            "stt_endpoint_delay_ms": 1000.0,
            "stt_endpoint_sensitivity": 0.3,
            "stt_endpoint_latency_level": 2.0,
            "stt_entity_context": False,
        },
    )
    fake_soniox.on_audio = _say_at(1, tokens(("Hi",)), tokens(("<end>",)))
    await _transcribe(hass, entry)
    config = fake_soniox.stt_sessions[0]["config"]
    assert config["max_endpoint_delay_ms"] == 1000
    assert config["endpoint_sensitivity"] == 0.3
    assert config["endpoint_latency_adjustment_level"] == 2
    assert "context" not in config


async def test_context_names_exposed_entities(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    ar.async_get(hass).async_create("Living Room", aliases={"Lounge"})
    hass.states.async_set("light.desk", "on", {"friendly_name": "Desk Lamp"})
    hass.states.async_set("light.hidden", "on", {"friendly_name": "Secret Light"})
    async_expose_entity(hass, "conversation", "light.desk", True)
    async_expose_entity(hass, "conversation", "light.hidden", False)
    fake_soniox.on_audio = _say_at(1, tokens(("Hi",)), tokens(("<end>",)))
    await _transcribe(hass, entry)
    terms = fake_soniox.stt_sessions[0]["config"]["context"]["terms"]
    assert {"Living Room", "Lounge", "Desk Lamp"} <= set(terms)
    assert "Secret Light" not in terms


async def test_agent_text_sent_before_audio(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass, {"stt_agent_text": True})
    now = asyncio.get_running_loop().time()
    reply = SpokenReply(text="Which room? [laughs]", started=now - 5)
    reply.add_timestamps(list("Which room?"), [(i + 1) * 0.1 for i in range(11)])
    entry.runtime_data.last_reply = reply
    fake_soniox.on_audio = _say_at(1, tokens(("Kitchen",)), tokens(("<end>",)))
    assert (await _transcribe(hass, entry)).text == "Kitchen"
    session = fake_soniox.stt_sessions[0]
    assert session["config"]["enable_agent_text_input"] is True
    assert session["frames"][0] == (
        "json",
        {"type": "agent_text", "text": "Which room?", "end_of_segment": True},
    )
    assert session["frames"][1][0] == "audio"
    # Consumed: the next command doesn't repeat it.
    assert entry.runtime_data.last_reply is None


async def test_agent_text_partial_on_interruption(hass: HomeAssistant, fake_soniox):
    """Only the part already played is sent, split into small frames."""
    entry = await setup_entry(hass, {"stt_agent_text": True})
    now = asyncio.get_running_loop().time()
    text = "x" * 500
    reply = SpokenReply(text=text, started=now - 30)
    reply.add_timestamps(list(text), [(i + 1) * 0.1 for i in range(500)])
    entry.runtime_data.last_reply = reply  # 30 s in: 300 chars heard
    fake_soniox.on_audio = _say_at(1, tokens(("Stop",)), tokens(("<end>",)))
    await _transcribe(hass, entry)
    frames = [f[1] for f in fake_soniox.stt_sessions[0]["frames"] if f[0] == "json"]
    assert [len(f["text"]) for f in frames] == [200, 100]
    assert "end_of_segment" not in frames[0]
    assert frames[1]["end_of_segment"] is True


async def test_agent_text_stale_reply_ignored(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass, {"stt_agent_text": True})
    now = asyncio.get_running_loop().time()
    entry.runtime_data.last_reply = SpokenReply(text="Done.", started=now - 120)
    fake_soniox.on_audio = _say_at(1, tokens(("Hi",)), tokens(("<end>",)))
    await _transcribe(hass, entry)
    session = fake_soniox.stt_sessions[0]
    assert "enable_agent_text_input" not in session["config"]
    assert session["frames"][0][0] == "audio"


async def test_agent_text_skipped_on_legacy_model(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass, {"stt_agent_text": True, "stt_model": "stt-rt-v5"})
    now = asyncio.get_running_loop().time()
    entry.runtime_data.last_reply = SpokenReply(text="Which room?", started=now - 1)
    fake_soniox.on_audio = _say_at(1, tokens(("Hi",)), tokens(("<end>",)))
    await _transcribe(hass, entry)
    assert "enable_agent_text_input" not in fake_soniox.stt_sessions[0]["config"]


async def test_audio_processing_disables_external_vad(hass: HomeAssistant, fake_soniox):
    entry = await setup_entry(hass)
    processing = stt_entity(hass, entry).audio_processing
    assert processing.requires_external_vad is False
    assert processing.prefers_noise_reduction_enabled is True

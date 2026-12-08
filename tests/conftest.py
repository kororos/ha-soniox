"""Fixtures: a fake Soniox server and a configured Soniox entry."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pytest
from aiohttp import WSMsgType, web
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.stt import (
    AudioBitRates,
    AudioChannels,
    AudioCodecs,
    AudioFormats,
    AudioSampleRates,
    SpeechMetadata,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

import custom_components.soniox.stt  # noqa: F401 — patched below
import custom_components.soniox.tts  # noqa: F401 — patched below

API_KEY = "test-key-12345678"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakeSoniox:
    """Records what the integration sends and replies from a script."""

    def __init__(self) -> None:
        self.stt_sessions: list[dict[str, Any]] = []
        self.tts_sessions: list[dict[str, Any]] = []
        # Called with the total audio bytes received after each audio frame.
        self.on_audio: Callable[[int], list[dict]] = lambda total: []
        self.on_finalize: Callable[[], list[dict]] = lambda: [
            {"tokens": [{"text": "<fin>", "is_final": True}]}
        ]
        self.on_end: Callable[[], list[dict]] = lambda: [
            {"tokens": [], "finished": True}
        ]
        self.tts_chars_per_frame = 5

    async def stt_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        session: dict[str, Any] = {
            "headers": dict(request.headers),
            "config": None,
            "frames": [],
            "audio_bytes": 0,
        }
        self.stt_sessions.append(session)
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                if msg.data == "":
                    session["frames"].append(("end", None))
                    for payload in self.on_end():
                        await ws.send_json(payload)
                    continue
                data = json.loads(msg.data)
                if session["config"] is None:
                    session["config"] = data
                    continue
                session["frames"].append(("json", data))
                if data.get("type") == "finalize":
                    for payload in self.on_finalize():
                        await ws.send_json(payload)
            elif msg.type == WSMsgType.BINARY:
                session["audio_bytes"] += len(msg.data)
                session["frames"].append(("audio", len(msg.data)))
                for payload in self.on_audio(session["audio_bytes"]):
                    await ws.send_json(payload)
        return ws

    async def tts_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        session: dict[str, Any] = {
            "headers": dict(request.headers),
            "config": None,
            "text": "",
        }
        self.tts_sessions.append(session)
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            if session["config"] is None:
                session["config"] = data
                continue
            session["text"] += data.get("text", "")
            if not data.get("text_end"):
                continue
            sid = session["config"]["stream_id"]
            text = session["text"]
            step = self.tts_chars_per_frame
            for i in range(0, len(text), step):
                frame: dict[str, Any] = {
                    "stream_id": sid,
                    "audio": base64.b64encode(b"\x00" * 100).decode(),
                }
                if session["config"].get("return_timestamps"):
                    chars = list(text[i : i + step])
                    frame["timestamps"] = {
                        "characters": chars,
                        "character_start_times_seconds": [
                            (i + k) * 0.1 for k in range(len(chars))
                        ],
                        "character_end_times_seconds": [
                            (i + k + 1) * 0.1 for k in range(len(chars))
                        ],
                    }
                await ws.send_json(frame)
            await ws.send_json(
                {
                    "stream_id": sid,
                    "audio": base64.b64encode(b"\x00" * 10).decode(),
                    "audio_end": True,
                }
            )
            await ws.send_json({"stream_id": sid, "terminated": True})
        return ws


@pytest.fixture
async def fake_soniox(socket_enabled):
    """Run the fake server on localhost and point the integration at it."""
    fake = FakeSoniox()
    app = web.Application()
    app.router.add_get("/stt", fake.stt_handler)
    app.router.add_get("/tts", fake.tts_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    with (
        patch(
            "custom_components.soniox.stt.STT_WEBSOCKET_URL",
            f"ws://127.0.0.1:{port}/stt",
        ),
        patch(
            "custom_components.soniox.tts.TTS_WEBSOCKET_URL",
            f"ws://127.0.0.1:{port}/tts",
        ),
    ):
        yield fake
    await runner.cleanup()


async def setup_entry(
    hass: HomeAssistant, options: dict[str, Any] | None = None, **kwargs: Any
) -> MockConfigEntry:
    """Add and set up a Soniox config entry."""
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(
        domain="soniox",
        data={"api_key": API_KEY},
        options=options or {},
        version=1,
        minor_version=kwargs.pop("minor_version", 2),
        **kwargs,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def stt_entity(hass: HomeAssistant, entry: MockConfigEntry):
    from homeassistant.components.stt import async_get_speech_to_text_entity

    entity_id = er.async_get(hass).async_get_entity_id(
        "stt", "soniox", f"{entry.entry_id}-stt"
    )
    return async_get_speech_to_text_entity(hass, entity_id)


METADATA = SpeechMetadata(
    language="en",
    format=AudioFormats.WAV,
    codec=AudioCodecs.PCM,
    bit_rate=AudioBitRates.BITRATE_16,
    sample_rate=AudioSampleRates.SAMPLERATE_16000,
    channel=AudioChannels.CHANNEL_MONO,
)


class AudioSource:
    """Endless (or bounded) 100 ms PCM chunks, like a TV-filled room."""

    def __init__(self, chunks: int | None = None) -> None:
        self.limit = chunks
        self.sent = 0

    async def __aiter__(self):
        while self.limit is None or self.sent < self.limit:
            self.sent += 1
            yield b"\x01\x00" * 1600
            await asyncio.sleep(0.01)


def tokens(*items: tuple, final: bool = True) -> dict:
    """Build a Soniox response from (text,) or (text, speaker) tuples."""
    out = []
    for item in items:
        token = {"text": item[0], "is_final": final}
        if len(item) > 1:
            token["speaker"] = item[1]
        out.append(token)
    return {"tokens": out}

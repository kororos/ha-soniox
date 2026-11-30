"""Soniox real-time speech-to-text platform."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing, suppress
from typing import Any

import aiohttp

from homeassistant.components.stt import (
    AudioBitRates,
    AudioChannels,
    AudioCodecs,
    AudioFormats,
    AudioSampleRates,
    SpeechMetadata,
    SpeechResult,
    SpeechResultState,
    SpeechToTextEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SonioxConfigEntry
from .agent_turn import played_text
from .const import (
    CONF_API_KEY,
    CONF_STT_AGENT_TEXT,
    CONF_STT_ENDPOINT_DELAY_MS,
    CONF_STT_ENDPOINT_LATENCY_LEVEL,
    CONF_STT_ENDPOINT_SENSITIVITY,
    CONF_STT_ENTITY_CONTEXT,
    CONF_STT_LOCK_SPEAKER,
    CONF_STT_MAX_DURATION,
    CONF_STT_MODEL,
    DEFAULT_STT_AGENT_TEXT,
    DEFAULT_STT_ENDPOINT_DELAY_MS,
    DEFAULT_STT_ENDPOINT_LATENCY_LEVEL,
    DEFAULT_STT_ENDPOINT_SENSITIVITY,
    DEFAULT_STT_ENTITY_CONTEXT,
    DEFAULT_STT_LOCK_SPEAKER,
    DEFAULT_STT_MAX_DURATION,
    DEFAULT_STT_MODEL,
    DOMAIN,
    LEGACY_STT_MODELS,
    STT_WEBSOCKET_URL,
    SUPPORTED_LANGUAGES,
)
from .context import async_build_context

try:  # Home Assistant 2026.5+
    from homeassistant.components.stt import SpeechAudioProcessing
except ImportError:  # pragma: no cover - older Home Assistant
    SpeechAudioProcessing = None  # type: ignore[assignment,misc]

try:  # Home Assistant 2026.11+
    from homeassistant.components.stt import PartialSpeechResult
except ImportError:  # pragma: no cover - older Home Assistant
    PartialSpeechResult = None  # type: ignore[assignment,misc]

_LOGGER = logging.getLogger(__name__)

# Soniox's preferred raw encoding for low-latency streaming.
_AUDIO_FORMAT = "pcm_s16le"

# Marker tokens: <end> closes an utterance (endpoint detection), <fin> answers
# a finalize request. Neither is speech.
_END_TOKEN = "<end>"
_FIN_TOKEN = "<fin>"

# Give up if nothing at all is recognized this long after the stream starts.
_NO_SPEECH_TIMEOUT = 8.0

# How long to wait for Soniox to answer a finalize request.
_FINALIZE_TIMEOUT = 3.0

# Agent text is sent in pieces no longer than this; Soniox caps one frame.
_AGENT_TEXT_PIECE = 200


class SonioxError(Exception):
    """Soniox reported an error for the session."""


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonioxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Register the Soniox STT entity for this config entry."""
    async_add_entities([SonioxSTTEntity(entry)])


class _Transcript:
    """Accumulates Soniox tokens into the user's transcript.

    Soniox sends each final token once and resends all current non-final
    tokens in every response. With speaker locking, the speaker of the first
    final word is taken to be the user (the person who said the wake word,
    closest to the microphone) and other speakers' words are dropped.
    """

    def __init__(self, lock_speaker: bool) -> None:
        self._lock_speaker = lock_speaker
        self._final: list[tuple[str, str | None]] = []
        self._non_final: list[tuple[str, str | None]] = []
        self.speaker: str | None = None
        self.heard_speech = False

    def update(self, tokens: list[dict[str, Any]]) -> tuple[bool, bool]:
        """Apply one response's tokens; return (endpoint seen, finalize done)."""
        self._non_final = []
        endpoint = finalized = False
        for token in tokens:
            text = token.get("text") or ""
            if text == _END_TOKEN:
                endpoint = True
                continue
            if text == _FIN_TOKEN:
                finalized = True
                continue
            if not text:
                continue
            speaker = token.get("speaker")
            if text.strip():
                self.heard_speech = True
            if token.get("is_final"):
                if (
                    self._lock_speaker
                    and self.speaker is None
                    and speaker is not None
                    and text.strip()
                ):
                    self.speaker = speaker
                self._final.append((text, speaker))
            else:
                self._non_final.append((text, speaker))
        return endpoint, finalized

    def _keep(self, speaker: str | None) -> bool:
        return (
            not self._lock_speaker
            or self.speaker is None
            or speaker is None
            or speaker == self.speaker
        )

    @property
    def final_text(self) -> str:
        """Finalized transcript of the user."""
        return "".join(t for t, s in self._final if self._keep(s)).strip()

    @property
    def partial_text(self) -> str:
        """Transcript so far, including words that may still change."""
        return "".join(
            t for t, s in (*self._final, *self._non_final) if self._keep(s)
        ).strip()


class SonioxSTTEntity(SpeechToTextEntity):
    """Streams Home Assistant audio to Soniox and returns the transcript."""

    _attr_has_entity_name = True
    _attr_name = "Speech-to-Text"

    def __init__(self, entry: SonioxConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}-stt"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Soniox",
            manufacturer="Soniox",
            model="Speech AI",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def supported_languages(self) -> list[str]:
        return SUPPORTED_LANGUAGES

    @property
    def supported_formats(self) -> list[AudioFormats]:
        return [AudioFormats.WAV, AudioFormats.OGG]

    @property
    def supported_codecs(self) -> list[AudioCodecs]:
        return [AudioCodecs.PCM]

    @property
    def supported_bit_rates(self) -> list[AudioBitRates]:
        return [AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[AudioSampleRates]:
        return [
            AudioSampleRates.SAMPLERATE_8000,
            AudioSampleRates.SAMPLERATE_16000,
            AudioSampleRates.SAMPLERATE_44100,
            AudioSampleRates.SAMPLERATE_48000,
        ]

    @property
    def supported_channels(self) -> list[AudioChannels]:
        return [AudioChannels.CHANNEL_MONO]

    if SpeechAudioProcessing is not None:

        @property
        def audio_processing(self) -> SpeechAudioProcessing:
            """Let Soniox, not Home Assistant's VAD, decide when speech ends.

            Home Assistant's silence detector never hears silence while a TV
            is talking, so the command would run on until a timeout. Soniox's
            semantic endpointing ends the turn when the user's sentence ends.
            """
            return SpeechAudioProcessing(
                requires_external_vad=False,
                prefers_auto_gain_enabled=True,
                prefers_noise_reduction_enabled=True,
            )

    async def async_process_audio_stream(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> SpeechResult:
        """Return only the final transcript (Home Assistant before 2026.11)."""
        result = SpeechResult(None, SpeechResultState.ERROR)
        async with aclosing(self._transcribe(metadata, stream)) as updates:
            async for update in updates:
                if isinstance(update, SpeechResult):
                    result = update
        return result

    async def async_process_audio_stream_with_progress(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> AsyncGenerator[Any]:
        """Yield partial transcripts, then the final result (2026.11+)."""
        async with aclosing(self._transcribe(metadata, stream)) as updates:
            async for update in updates:
                if isinstance(update, SpeechResult):
                    yield update
                    return
                if PartialSpeechResult is not None:
                    yield PartialSpeechResult(text=update)

    async def _transcribe(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> AsyncGenerator[str | SpeechResult]:
        """Run one Soniox session; yield partial texts, then one SpeechResult."""
        options = self._entry.options
        api_key: str = self._entry.data[CONF_API_KEY]
        model: str = options.get(CONF_STT_MODEL, DEFAULT_STT_MODEL)
        lock_speaker = bool(
            options.get(CONF_STT_LOCK_SPEAKER, DEFAULT_STT_LOCK_SPEAKER)
        )
        max_duration = float(
            options.get(CONF_STT_MAX_DURATION, DEFAULT_STT_MAX_DURATION)
        )

        config = self._build_config(metadata, model, lock_speaker)
        agent_text = self._take_agent_text(model)
        if agent_text:
            config["enable_agent_text_input"] = True

        transcript = _Transcript(lock_speaker)
        session = async_get_clientsession(self.hass)
        try:
            async with session.ws_connect(
                STT_WEBSOCKET_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                # No heartbeat: the session's own deadlines bound it.
                timeout=aiohttp.ClientWSTimeout(ws_close=10),
                max_msg_size=0,
            ) as ws:
                await ws.send_json(config)
                if agent_text:
                    await self._send_agent_text(ws, agent_text)
                async for partial in self._run_session(
                    ws, stream, transcript, max_duration
                ):
                    yield partial
        except aiohttp.ClientError as err:
            _LOGGER.error("Soniox STT connection failed: %s", err)
            yield SpeechResult(None, SpeechResultState.ERROR)
            return
        except TimeoutError:
            _LOGGER.error("Soniox STT timed out")
            yield SpeechResult(None, SpeechResultState.ERROR)
            return
        except SonioxError as err:
            _LOGGER.error("Soniox STT error %s", err)
            yield SpeechResult(None, SpeechResultState.ERROR)
            return

        # An empty transcript is a success with no text, so the pipeline
        # reports "no text recognized" (which satellites stay quiet about)
        # rather than a stream failure.
        yield SpeechResult(transcript.final_text, SpeechResultState.SUCCESS)

    def _build_config(
        self, metadata: SpeechMetadata, model: str, lock_speaker: bool
    ) -> dict[str, Any]:
        """Build the Soniox start request (the key goes in the header)."""
        options = self._entry.options
        language = (metadata.language or "en").split("-", 1)[0].lower()
        config: dict[str, Any] = {
            "model": model,
            "audio_format": _AUDIO_FORMAT,
            "sample_rate": int(metadata.sample_rate),
            "num_channels": int(metadata.channel),
            "language_hints": [language],
            "enable_endpoint_detection": True,
            "max_endpoint_delay_ms": int(
                options.get(CONF_STT_ENDPOINT_DELAY_MS, DEFAULT_STT_ENDPOINT_DELAY_MS)
            ),
        }
        # Sent only when changed from Soniox's default, since older models
        # reject parameters they don't know.
        sensitivity = float(
            options.get(
                CONF_STT_ENDPOINT_SENSITIVITY, DEFAULT_STT_ENDPOINT_SENSITIVITY
            )
        )
        if sensitivity:
            config["endpoint_sensitivity"] = sensitivity
        latency_level = int(
            options.get(
                CONF_STT_ENDPOINT_LATENCY_LEVEL, DEFAULT_STT_ENDPOINT_LATENCY_LEVEL
            )
        )
        if latency_level:
            config["endpoint_latency_adjustment_level"] = latency_level
        if lock_speaker:
            config["enable_speaker_diarization"] = True
        if options.get(CONF_STT_ENTITY_CONTEXT, DEFAULT_STT_ENTITY_CONTEXT):
            # Context only improves accuracy; never fail a command over it.
            try:
                config["context"] = async_build_context(self.hass)
            except Exception:
                _LOGGER.exception("Soniox STT: could not build context")
        return config

    def _take_agent_text(self, model: str) -> str | None:
        """Return the part of the last reply the user heard, if relevant."""
        if not self._entry.options.get(CONF_STT_AGENT_TEXT, DEFAULT_STT_AGENT_TEXT):
            return None
        if model in LEGACY_STT_MODELS:
            # Enabling agent text input on a model without it ends the stream.
            _LOGGER.warning(
                "Soniox agent text input needs stt-rt-v6 or newer; %s is "
                "configured, so it is skipped",
                model,
            )
            return None
        runtime = self._entry.runtime_data
        reply, runtime.last_reply = runtime.last_reply, None
        if reply is None:
            return None
        text = played_text(reply, asyncio.get_running_loop().time())
        if text:
            _LOGGER.debug("Soniox STT agent text: %r", text)
        return text

    @staticmethod
    async def _send_agent_text(
        ws: aiohttp.ClientWebSocketResponse, text: str
    ) -> None:
        """Send one finished agent turn as agent_text frames."""
        pieces = [
            text[i : i + _AGENT_TEXT_PIECE]
            for i in range(0, len(text), _AGENT_TEXT_PIECE)
        ]
        for index, piece in enumerate(pieces):
            frame: dict[str, Any] = {"type": "agent_text", "text": piece}
            if index == len(pieces) - 1:
                frame["end_of_segment"] = True
            await ws.send_json(frame)

    async def _run_session(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        stream: AsyncIterable[bytes],
        transcript: _Transcript,
        max_duration: float,
    ) -> AsyncGenerator[str]:
        """Pump audio in and tokens out until the user's turn ends.

        The turn ends at the first endpoint (<end>) after some speech, when
        Home Assistant ends the audio stream, or — as a backstop — after
        max_duration seconds, or _NO_SPEECH_TIMEOUT without any speech, in
        which case Soniox is asked to finalize what it has.
        """
        loop = asyncio.get_running_loop()
        started = loop.time()
        deadline = started + max_duration
        no_speech_deadline = started + min(_NO_SPEECH_TIMEOUT, max_duration)
        finalize_deadline: float | None = None
        send_error: Exception | None = None

        async def send_audio() -> None:
            nonlocal send_error
            try:
                async for chunk in stream:
                    if chunk:
                        await ws.send_bytes(chunk)
                # Empty string signals end-of-audio to Soniox.
                await ws.send_str("")
            except Exception as err:  # noqa: BLE001 — surfaced below
                send_error = err

        send_task = asyncio.create_task(send_audio())
        last_partial = ""
        try:
            while True:
                now = loop.time()
                if finalize_deadline is None:
                    give_up_at = (
                        deadline
                        if transcript.heard_speech
                        else min(deadline, no_speech_deadline)
                    )
                    if now >= give_up_at:
                        _LOGGER.debug(
                            "Soniox STT: no endpoint after %.1f s, finalizing",
                            now - started,
                        )
                        await ws.send_json({"type": "finalize"})
                        finalize_deadline = now + _FINALIZE_TIMEOUT
                        continue
                    wait = give_up_at - now
                else:
                    if now >= finalize_deadline:
                        break
                    wait = finalize_deadline - now

                try:
                    # aiohttp treats a zero timeout as "wait forever".
                    msg = await ws.receive(timeout=max(wait, 0.01))
                except TimeoutError:
                    continue

                if msg.type == aiohttp.WSMsgType.TEXT:
                    payload = json.loads(msg.data)
                    if err_code := payload.get("error_code"):
                        raise SonioxError(
                            f"{err_code}: {payload.get('error_message')}"
                        )
                    endpoint, finalized = transcript.update(
                        payload.get("tokens", [])
                    )
                    if (partial := transcript.partial_text) != last_partial:
                        last_partial = partial
                        yield partial
                    if payload.get("finished"):
                        break
                    if endpoint and transcript.final_text:
                        _LOGGER.debug(
                            "Soniox STT: endpoint after %.1f s", loop.time() - started
                        )
                        break
                    if finalized and finalize_deadline is not None:
                        break
                elif msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                ):
                    break
        finally:
            send_task.cancel()
            with suppress(asyncio.CancelledError):
                await send_task

        if send_error is not None and not transcript.final_text:
            raise SonioxError(f"audio upload failed: {send_error}")

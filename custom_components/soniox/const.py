"""Constants for the Soniox integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "soniox"

# Config / options keys
CONF_API_KEY: Final = "api_key"
CONF_STT_MODEL: Final = "stt_model"
CONF_TTS_MODEL: Final = "tts_model"
CONF_TTS_VOICE: Final = "tts_voice"
CONF_TTS_LANGUAGE: Final = "tts_language"
CONF_TTS_AUDIO_FORMAT: Final = "tts_audio_format"
CONF_TTS_SAMPLE_RATE: Final = "tts_sample_rate"
CONF_STT_ENDPOINT_DELAY_MS: Final = "stt_endpoint_delay_ms"
CONF_STT_ENDPOINT_SENSITIVITY: Final = "stt_endpoint_sensitivity"
CONF_STT_ENDPOINT_LATENCY_LEVEL: Final = "stt_endpoint_latency_level"
CONF_STT_MAX_DURATION: Final = "stt_max_duration"
CONF_STT_LOCK_SPEAKER: Final = "stt_lock_speaker"
CONF_STT_ENTITY_CONTEXT: Final = "stt_entity_context"
CONF_STT_AGENT_TEXT: Final = "stt_agent_text"

# Soniox endpoints
STT_WEBSOCKET_URL: Final = "wss://stt-rt.soniox.com/transcribe-websocket"
TTS_REST_URL: Final = "https://tts-rt.soniox.com/tts"
TTS_WEBSOCKET_URL: Final = "wss://tts-rt.soniox.com/tts-websocket"
TTS_MODELS_URL: Final = "https://api.soniox.com/v1/tts-models"

# Defaults
DEFAULT_STT_MODEL: Final = "stt-rt-v6"
DEFAULT_TTS_MODEL: Final = "tts-rt-v2"

# Retired model ids that existing config entries may still carry. Soniox
# routes them to newer models server-side, but features such as agent text
# input are only enabled when the configured id is a model that supports it.
LEGACY_STT_MODELS: Final = ("stt-rt-v4", "stt-rt-v5")
LEGACY_TTS_MODELS: Final = ("tts-rt-v1", "tts-rt-v1-preview")

# Endpoint detection (https://docs.soniox.com/stt/rt/endpoint-detection).
# Defaults are Soniox's own, except the delay cap, which is tightened for
# short voice commands.
DEFAULT_STT_ENDPOINT_DELAY_MS: Final = 1500
DEFAULT_STT_ENDPOINT_SENSITIVITY: Final = 0.0
DEFAULT_STT_ENDPOINT_LATENCY_LEVEL: Final = 0

# Upper bound on one voice command, in seconds. Home Assistant no longer
# cuts the stream on silence for this engine (Soniox decides when the user
# has finished), so something has to stop a stream that never ends — for
# example a TV talking non-stop.
DEFAULT_STT_MAX_DURATION: Final = 15

DEFAULT_STT_LOCK_SPEAKER: Final = False
DEFAULT_STT_ENTITY_CONTEXT: Final = True
DEFAULT_STT_AGENT_TEXT: Final = False
DEFAULT_TTS_VOICE: Final = "Maya"
DEFAULT_TTS_LANGUAGE: Final = "en"
DEFAULT_TTS_AUDIO_FORMAT: Final = "mp3"
DEFAULT_TTS_SAMPLE_RATE: Final = 24000

# Built-in voice list (https://soniox.com/docs/tts/models — all voices speak all languages).
TTS_VOICES: Final = [
    "Maya", "Daniel", "Noah", "Nina", "Emma", "Jack", "Adrian", "Claire",
    "Grace", "Owen", "Mina", "Kenji", "Rafael", "Mateo", "Lucia", "Sofia",
    "Oliver", "Arthur", "Isla", "Victoria", "Cooper", "Mason", "Ruby",
    "Elise", "Arjun", "Rohan", "Priya", "Meera",
]

# Curated subset of the 60+ languages Soniox advertises. Used as the
# advertised supported_languages list for both STT and TTS — the Soniox
# models actually handle far more codes, but Home Assistant prefers a
# concrete list it can match assist-pipeline languages against.
SUPPORTED_LANGUAGES: Final = [
    "af", "ar", "az", "be", "bg", "bn", "bs", "ca", "cs", "cy", "da", "de",
    "el", "en", "es", "et", "eu", "fa", "fi", "fr", "gl", "gu", "he", "hi",
    "hr", "hu", "hy", "id", "is", "it", "ja", "kk", "kn", "ko", "lt", "lv",
    "mi", "mk", "ml", "mn", "mr", "ms", "ne", "nl", "no", "pa", "pl", "ps",
    "pt", "ro", "ru", "sk", "sl", "sq", "sr", "sv", "sw", "ta", "te", "th",
    "tl", "tr", "uk", "ur", "uz", "vi", "zh",
]

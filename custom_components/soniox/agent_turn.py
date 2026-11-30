"""Remember what the TTS entity last said, for Soniox agent text input.

Soniox stt-rt-v6 can be told what the voice assistant is saying, so the
assistant's own voice leaking back into the microphone is left out of the
transcript and the user's reply is understood in context.

Home Assistant gives a speech-to-text entity no link to the reply that came
before it, so the TTS entity records each reply here and the next STT session
picks it up if it starts soon enough after the reply. Playback happens on the
satellite, which we cannot observe: when the reply started playing and how
much of it was heard are estimates.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

# Speaking rate used to estimate playback when Soniox returned no timestamps.
_CHARS_PER_SECOND = 15.0

# How long after a reply finished playing it still counts as the reply the
# user is answering. Covers the satellite reopening the microphone for a
# follow-up question, plus the lag between synthesis and playback.
_MAX_GAP_SECONDS = 8.0

# Audio tags (tts-rt-v2), e.g. "[laughs]", are acted, not spoken.
_AUDIO_TAG = re.compile(r"\[[^\]]*\]")


@dataclass
class SpokenReply:
    """One reply synthesized by the TTS entity."""

    text: str
    """Text that was sent for synthesis."""

    started: float
    """Event-loop time when the first audio was handed to Home Assistant."""

    chars: list[str] = field(default_factory=list)
    """Spoken characters, from Soniox TTS timestamps."""

    char_end_times: list[float] = field(default_factory=list)
    """End time of each entry in chars, in seconds from the start of audio."""

    def add_timestamps(self, chars: list[str], end_times: list[float]) -> None:
        """Append one frame's character timestamps."""
        if len(chars) != len(end_times):
            return
        self.chars.extend(chars)
        self.char_end_times.extend(end_times)


def played_text(reply: SpokenReply, now: float) -> str | None:
    """Return the part of the reply the user has heard by `now`.

    Returns None if the reply is too old to be the one the user is answering,
    or nothing of it has been played yet.
    """
    elapsed = now - reply.started
    if elapsed < 0:
        return None

    if reply.char_end_times:
        total = reply.char_end_times[-1]
        if elapsed > total + _MAX_GAP_SECONDS:
            return None
        text = "".join(reply.chars[: bisect_right(reply.char_end_times, elapsed)])
    else:
        total = len(reply.text) / _CHARS_PER_SECOND
        if elapsed > total + _MAX_GAP_SECONDS:
            return None
        if elapsed >= total:
            text = reply.text
        else:
            text = reply.text[: int(elapsed * _CHARS_PER_SECOND)]

    text = _AUDIO_TAG.sub("", text)
    return text if text.strip() else None

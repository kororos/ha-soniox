# Soniox for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://hacs.xyz)
[![Validate](https://github.com/kororos/ha-soniox/actions/workflows/validate.yml/badge.svg)](https://github.com/kororos/ha-soniox/actions/workflows/validate.yml)
[![GitHub release (latest by date)](https://img.shields.io/github/v/release/kororos/ha-soniox)](https://github.com/kororos/ha-soniox/releases)
[![License: MIT](https://img.shields.io/github/license/kororos/ha-soniox)](https://github.com/kororos/ha-soniox/blob/main/LICENSE)

A custom Home Assistant integration that exposes [Soniox](https://soniox.com)
as both a **speech-to-text** and **text-to-speech** provider, ready to plug
into the Assist voice pipeline.

> **Disclaimer**: This is an unofficial project and is not affiliated with,
> endorsed by, or maintained by Soniox. The Soniox name and logo are used
> with permission for the purpose of this community integration.

- **STT** — real-time transcription via Soniox `stt-rt-v6` over WebSocket.
  Supports 60+ languages. Soniox's semantic endpointing decides when you've
  finished your command, and live partial transcripts are passed to Home
  Assistant as you speak.
- **TTS** — `tts-rt-v2` voices, both as a one-shot REST call and as a
  streaming WebSocket session (so LLM-generated text can start speaking before
  it's fully written).

## Installation

### Via the Marketplace (recommended)

[![Open your Home Assistant instance and show this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=kororos&repository=ha-soniox&category=integration)

1. Click the button above. Or open **Settings → Marketplace** (HACS on Home
   Assistant before 2026.11) and search for **Soniox**. Another integration
   with the same name is listed, so check that the repository is
   `kororos/ha-soniox`.
2. Install, then restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → Soniox**.
4. Paste an API key from [console.soniox.com](https://console.soniox.com).

### Manual

Copy `custom_components/soniox/` into your Home Assistant `config/custom_components/`
directory, restart, and follow steps 3–4 above.

## Configuration

Open the integration's **Configure** screen to set defaults:

| Option              | Default      | Notes                                                                |
| ------------------- | ------------ | -------------------------------------------------------------------- |
| STT model           | `stt-rt-v6`  | Soniox real-time STT model.                                          |
| Maximum wait after speech ends | `1500` ms | Upper bound on how long Soniox waits before ending your command (500–3000). |
| End-of-speech sensitivity | `0` | Higher ends commands sooner, lower waits longer (-1 to 1).            |
| End-of-speech latency level | `0` | Higher is faster but may split a sentence (0–3).                     |
| Maximum command length | `15` s    | Backstop when background speech never lets the command end.          |
| Use exposed entity and area names as context | on | Sends floor, area and exposed entity names so Soniox recognizes them. |
| Ignore other speakers | off        | Experimental. Keeps only the first voice after the wake word.        |
| Tell STT what the assistant just said | off | Experimental. See below.                                   |
| TTS model           | `tts-rt-v2`  | Soniox real-time TTS model.                                          |
| Default TTS voice   | `Maya`       | Any voice from the Soniox catalog (see below).                       |
| Default TTS language| `en`         | Two-letter ISO code.                                                 |
| TTS audio format    | `mp3`        | `mp3`, `wav`, or `pcm_s16le`.                                        |
| TTS sample rate     | `24000`      | Used only for raw/wav formats.                                       |

Per-service-call overrides:

- `voice` — any voice name (Maya, Adrian, Kenji, Sofia, …).
- `audio_output` — `mp3`, `wav`, or `pcm_s16le`.

## Use it in the Assist pipeline

**Settings → Voice assistants → Assistant → Add assistant**, then pick the
`Soniox` STT entity and the `Soniox` TTS entity.

> **Note**: To use the browser mic icon on your laptop, Home Assistant must be
> served over HTTPS (browsers block microphone access on plain HTTP from
> non-localhost origins). The Home Assistant mobile apps don't have this
> restriction.

## Background voices (TV, radio, other people)

Home Assistant normally ends a voice command when it hears silence, so a TV
playing in the background can keep the command open and get transcribed with
it. On Home Assistant 2026.5 and later this integration tells Home Assistant
that Soniox detects the end of speech itself: Soniox's semantic endpointing
ends the command when your sentence ends, and anything said after that is
dropped. **Maximum command length** stops a command that never ends.

If background voices still leak into commands:

- Raise **End-of-speech sensitivity** (for example `0.3`) or the latency level
  so commands end sooner. Soniox recommends level `2`, sensitivity `0.3` and a
  `1500` ms wait for low-latency voice agents.
- Try **Ignore other speakers**. Soniox labels each voice; the integration
  keeps the words of whoever speaks first after the wake word, normally the
  person next to the satellite. Soniox notes that speaker labels are less
  accurate when endpoint detection is on, so test it in your room.

On Home Assistant versions before 2026.5 the command still ends at Soniox's
endpoint, but Home Assistant's own silence detection also stays active.

### Tell STT what the assistant just said (experimental)

Soniox `stt-rt-v6` can be told what the voice assistant is saying. The
assistant's voice leaking back into the microphone (for example the tail of a
reply when the satellite reopens the microphone for a follow-up question) is
then left out of the transcript, and short answers like "the kitchen" are
understood in context.

When enabled, the TTS entity remembers its last reply and the next STT session
sends the part of it the user has heard. Home Assistant doesn't tell the
integration which satellite played a reply, so this works best with a single
voice satellite. It requires `stt-rt-v6` or newer and is skipped on older
models.

## Interrupting a reply

Interrupting the assistant is handled by the voice satellite, not the STT
engine: Home Assistant does not stream microphone audio to speech-to-text while
a reply is playing. On the Home Assistant Voice Preview Edition, say **"stop"**
or press the center button during a reply.

## Supported voices

`Maya`, `Daniel`, `Noah`, `Nina`, `Emma`, `Jack`, `Adrian`, `Claire`,
`Grace`, `Owen`, `Mina`, `Kenji`, `Rafael`, `Mateo`, `Lucia`, `Sofia`,
`Oliver`, `Arthur`, `Isla`, `Victoria`, `Cooper`, `Mason`, `Ruby`,
`Elise`, `Arjun`, `Rohan`, `Priya`, `Meera`. All voices speak all
supported languages.

## Issues

Please file bugs and feature requests at
[github.com/kororos/ha-soniox/issues](https://github.com/kororos/ha-soniox/issues).

## License

MIT — see [LICENSE](LICENSE).

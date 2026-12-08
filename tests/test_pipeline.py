"""End to end through Home Assistant's Assist pipeline."""

from __future__ import annotations

import asyncio

from homeassistant.components.assist_pipeline import (
    PipelineEventType,
    PipelineStage,
    async_pipeline_from_audio_stream,
)
from homeassistant.components.assist_pipeline.pipeline import (
    async_create_default_pipeline,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component

from .conftest import METADATA, AudioSource, setup_entry, tokens


async def test_pipeline_ends_at_soniox_endpoint(hass: HomeAssistant, fake_soniox):
    """The pipeline uses no VAD of its own and stops at Soniox's <end>."""
    await setup_entry(hass)
    assert await async_setup_component(hass, "assist_pipeline", {})
    pipeline = await async_create_default_pipeline(
        hass,
        stt_engine_id="stt.soniox_speech_to_text",
        tts_engine_id="tts.soniox_text_to_speech",
        pipeline_name="Soniox",
    )
    assert pipeline is not None

    fake_soniox.on_audio = lambda total: (
        [tokens(("Turn",), (" on",), (" the",), (" fan",)), tokens(("<end>",))]
        if 3200 * 10 <= total < 3200 * 11
        else [tokens((" and",), (" now",), (" the",), (" news",), final=False)]
    )
    events = []
    audio = AudioSource()  # a TV that never stops
    await asyncio.wait_for(
        async_pipeline_from_audio_stream(
            hass,
            context=Context(),
            event_callback=events.append,
            stt_metadata=METADATA,
            stt_stream=audio,
            pipeline_id=pipeline.id,
            start_stage=PipelineStage.STT,
            end_stage=PipelineStage.STT,
        ),
        timeout=10,
    )
    by_type = {e.type: e for e in events}
    assert PipelineEventType.ERROR not in by_type, by_type.get(PipelineEventType.ERROR)
    assert by_type[PipelineEventType.STT_START].data["audio_processing"][
        "requires_external_vad"
    ] is False
    assert by_type[PipelineEventType.STT_END].data["stt_output"]["text"] == "Turn on the fan"
    assert audio.sent < 25

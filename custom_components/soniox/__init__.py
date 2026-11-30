"""The Soniox integration — speech-to-text and text-to-speech via Soniox AI."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .agent_turn import SpokenReply
from .const import (
    CONF_STT_MODEL,
    CONF_TTS_MODEL,
    DEFAULT_STT_MODEL,
    DEFAULT_TTS_MODEL,
    LEGACY_STT_MODELS,
    LEGACY_TTS_MODELS,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.STT, Platform.TTS]


@dataclass
class SonioxRuntimeData:
    """State shared by the STT and TTS entities of one config entry."""

    last_reply: SpokenReply | None = None
    """The most recent reply the TTS entity synthesized."""


type SonioxConfigEntry = ConfigEntry[SonioxRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: SonioxConfigEntry) -> bool:
    """Set up Soniox from a config entry."""
    entry.runtime_data = SonioxRuntimeData()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SonioxConfigEntry) -> bool:
    """Unload a Soniox config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: SonioxConfigEntry) -> bool:
    """Move saved options off retired Soniox model ids."""
    if entry.version > 1:
        return False

    if entry.minor_version < 2:
        options = dict(entry.options)
        if options.get(CONF_STT_MODEL) in LEGACY_STT_MODELS:
            options[CONF_STT_MODEL] = DEFAULT_STT_MODEL
        if options.get(CONF_TTS_MODEL) in LEGACY_TTS_MODELS:
            options[CONF_TTS_MODEL] = DEFAULT_TTS_MODEL
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
        _LOGGER.debug("Migrated Soniox entry %s to version 1.2", entry.entry_id)

    return True


async def _async_update_listener(hass: HomeAssistant, entry: SonioxConfigEntry) -> None:
    """Reload when options change so STT/TTS pick up new defaults."""
    await hass.config_entries.async_reload(entry.entry_id)

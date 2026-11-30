"""Build Soniox recognition context from the user's Home Assistant setup."""

from __future__ import annotations

from typing import Any

from homeassistant.components.homeassistant.exposed_entities import (
    async_should_expose,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr

# Soniox allows about 10,000 characters of context; stay well inside it.
_MAX_TERMS_CHARS = 6000

_GENERAL: list[dict[str, str]] = [
    {"key": "domain", "value": "Smart home voice assistant"},
    {
        "key": "topic",
        "value": (
            "Short spoken commands and questions: controlling devices, "
            "asking about the home, timers, and general questions"
        ),
    },
]


@callback
def async_build_context(hass: HomeAssistant) -> dict[str, Any]:
    """Return a Soniox `context` object naming the user's areas and devices.

    Names of floors, areas and of entities exposed to Assist go in `terms`
    so Soniox recognizes and spells them the way the user named them.
    """
    terms: list[str] = []
    seen: set[str] = set()
    used_chars = 0

    def add(name: Any) -> bool:
        """Add a term; return False once the size budget is spent."""
        nonlocal used_chars
        if not isinstance(name, str):
            return True
        name = name.strip()
        if not name or name.casefold() in seen:
            return True
        if used_chars + len(name) > _MAX_TERMS_CHARS:
            return False
        seen.add(name.casefold())
        terms.append(name)
        used_chars += len(name)
        return True

    for floor in fr.async_get(hass).async_list_floors():
        add(floor.name)
    for area in ar.async_get(hass).async_list_areas():
        add(area.name)
        for alias in area.aliases:
            add(alias)

    ent_reg = er.async_get(hass)
    for state in hass.states.async_all():
        if not async_should_expose(hass, "conversation", state.entity_id):
            continue
        if not add(state.name):
            break
        if entry := ent_reg.async_get(state.entity_id):
            # Aliases may include a sentinel for the computed name on newer
            # Home Assistant versions; add() skips anything that isn't text.
            for alias in entry.aliases:
                add(alias)

    context: dict[str, Any] = {"general": _GENERAL}
    if terms:
        context["terms"] = terms
    return context

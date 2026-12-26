"""Information for error reports, without keys and addresses."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant

from .coordinator import RustyCastConfigEntry

# The detail of an alert can be a path or an address, and its key can contain it.
REDACT = {CONF_API_KEY, CONF_URL, "hls", "page", "detail", "key"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RustyCastConfigEntry
) -> dict[str, Any]:
    """Return the configuration and the state of a server."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.data, REDACT),
        "connected": coordinator.last_update_success,
        "data": async_redact_data(asdict(coordinator.data), REDACT),
    }

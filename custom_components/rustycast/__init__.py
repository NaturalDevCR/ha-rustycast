"""The RustyCast integration."""

from __future__ import annotations

from homeassistant.const import CONF_API_KEY, CONF_URL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import RustyCastClient
from .const import DOMAIN
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import sync_devices
from .issues import sync_issues
from .services import async_setup_services

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.MEDIA_PLAYER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RustyCastConfigEntry) -> bool:
    """Connect to a server."""
    client = RustyCastClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_API_KEY]
    )
    coordinator = RustyCastCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # Before the entities, which belong to these devices.
    sync_devices(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    sync_issues(hass, entry)
    coordinator.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RustyCastConfigEntry) -> bool:
    """Disconnect from a server."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

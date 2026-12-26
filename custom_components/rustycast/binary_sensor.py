"""Tells when a station should be heard, but is not."""

from __future__ import annotations

from typing import override

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import StationEntity, sync_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a sensor for each station."""
    coordinator = entry.runtime_data
    sync_entities(
        hass,
        entry,
        Platform.BINARY_SENSOR,
        async_add_entities,
        lambda: coordinator.data.stations,
        lambda station: ProblemSensor(coordinator, station),
    )


class ProblemSensor(StationEntity, BinarySensorEntity):
    """On if a station is silent and nobody wanted that."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: RustyCastCoordinator, station: int) -> None:
        """Create the sensor of a station."""
        super().__init__(coordinator, station, "problem")

    @property
    @override
    def is_on(self) -> bool:
        station = self.station
        wanted = station["enabled"] and not station["paused"] and not station["closed"]
        return wanted and station["state"] in ("idle", "stopped")

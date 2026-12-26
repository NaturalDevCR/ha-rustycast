"""Sensors of stations and servers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import Station, Upcoming
from .const import DOMAIN, MOOD_ALL
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import StationEntity, sync_entities

PARALLEL_UPDATES = 0
# Home Assistant does not accept longer states.
MAX_STATE = 255


def _next_track(track: Upcoming | None) -> str | None:
    if track is None:
        return None
    text = " - ".join(filter(None, (track["artist"], track["title"])))
    return text if len(text) <= MAX_STATE else f"{text[: MAX_STATE - 1]}…"


def _next_track_attributes(track: Upcoming | None) -> dict[str, Any]:
    if track is None:
        return {}
    return {
        "title": track["title"],
        "artist": track["artist"],
        "playlist": track["playlist"],
        "expected_at": dt_util.utc_from_timestamp(track["at"]),
    }


@dataclass(frozen=True, kw_only=True)
class StationSensorDescription(SensorEntityDescription):
    """How a sensor gets its value."""

    value: Callable[[Station, Upcoming | None], str | int | None]
    attributes: Callable[[Upcoming | None], dict[str, Any]] | None = None
    options_of: Callable[[Station], list[str]] | None = None
    exists: Callable[[Station], bool] = lambda _: True


SENSORS = {
    d.key: d
    for d in (
        StationSensorDescription(
            key="listeners",
            translation_key="listeners",
            state_class=SensorStateClass.MEASUREMENT,
            value=lambda station, _: station["listeners"],
        ),
        StationSensorDescription(
            key="mood",
            translation_key="mood",
            device_class=SensorDeviceClass.ENUM,
            value=lambda station, _: station["mood"] or MOOD_ALL,
            options_of=lambda station: [MOOD_ALL, *station["moods"]],
            exists=lambda station: bool(station["moods"]),
        ),
        StationSensorDescription(
            key="playlist",
            translation_key="playlist",
            value=lambda station, _: station["now"]["playlist"] or None if station["now"] else None,
        ),
        StationSensorDescription(
            key="next_track",
            translation_key="next_track",
            value=lambda _, track: _next_track(track),
            attributes=_next_track_attributes,
        ),
    )
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    coordinator = entry.runtime_data

    def wanted() -> list[tuple[int, str]]:
        # The server has the number 0, which no station has.
        return [(0, "alerts")] + [
            (station["id"], d.key)
            for station in coordinator.data.stations.values()
            for d in SENSORS.values()
            if d.exists(station)
        ]

    def create(key: tuple[int, str]) -> SensorEntity:
        station, sensor = key
        if not station:
            return AlertsSensor(coordinator)
        return StationSensor(coordinator, station, SENSORS[sensor])

    sync_entities(hass, entry, Platform.SENSOR, async_add_entities, wanted, create)


class StationSensor(StationEntity, SensorEntity):
    """Something about a station."""

    entity_description: StationSensorDescription

    def __init__(
        self,
        coordinator: RustyCastCoordinator,
        station: int,
        description: StationSensorDescription,
    ) -> None:
        """Create a sensor of a station."""
        super().__init__(coordinator, station, description.key)
        self.entity_description = description

    @property
    def _upcoming(self) -> Upcoming | None:
        return self.coordinator.data.upcoming.get(self.station_id)

    @property
    @override
    def native_value(self) -> str | int | None:
        return self.entity_description.value(self.station, self._upcoming)

    @property
    @override
    def options(self) -> list[str] | None:
        options = self.entity_description.options_of
        return options(self.station) if options else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attributes = self.entity_description.attributes
        return attributes(self._upcoming) if attributes else None


class AlertsSensor(CoordinatorEntity[RustyCastCoordinator], SensorEntity):
    """How many problems the server reports."""

    _attr_has_entity_name = True
    _attr_translation_key = "alerts"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"alerts"})

    def __init__(self, coordinator: RustyCastCoordinator) -> None:
        """Create the sensor of a server."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.server_id}_alerts"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.server_id)})

    @property
    @override
    def native_value(self) -> int:
        return len(self.coordinator.data.alerts)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        stations = self.coordinator.data.stations
        return {
            "alerts": [
                {
                    "kind": alert["kind"],
                    "station": station["name"]
                    if (station := stations.get(alert["station"] or 0))
                    else None,
                    "detail": alert["detail"],
                    "since": dt_util.utc_from_timestamp(alert["at"]).isoformat(),
                }
                for alert in self.coordinator.data.alerts
            ]
        }

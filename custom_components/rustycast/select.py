"""Choice of the mood of a station."""

from __future__ import annotations

from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MOOD_ALL
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import StationEntity, sync_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a choice for each station with moods."""
    coordinator = entry.runtime_data

    def wanted() -> list[int]:
        data = coordinator.data
        return [s["id"] for s in data.stations.values() if s["moods"] and data.can_control]

    sync_entities(
        hass,
        entry,
        Platform.SELECT,
        async_add_entities,
        wanted,
        lambda station: MoodSelect(coordinator, station),
    )


class MoodSelect(StationEntity, SelectEntity):
    """Decides which playlists a station uses."""

    _attr_translation_key = "mood"

    def __init__(self, coordinator: RustyCastCoordinator, station: int) -> None:
        """Create the choice for a station."""
        super().__init__(coordinator, station, "mood")

    @property
    @override
    def options(self) -> list[str]:
        return [MOOD_ALL, *self.station["moods"]]

    @property
    @override
    def current_option(self) -> str:
        return self.station["mood"] or MOOD_ALL

    @override
    async def async_select_option(self, option: str) -> None:
        async with self.coordinator.command() as client:
            await client.set_mood(self.station_id, None if option == MOOD_ALL else option)

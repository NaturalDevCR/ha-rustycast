"""One switch for each playlist."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Playlist
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import StationEntity, sync_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches."""
    coordinator = entry.runtime_data

    def wanted() -> list[tuple[int, int]]:
        data = coordinator.data
        if not data.can_control:
            return []
        return [(station, p["id"]) for station, list_ in data.playlists.items() for p in list_]

    sync_entities(
        hass,
        entry,
        Platform.SWITCH,
        async_add_entities,
        wanted,
        lambda key: PlaylistSwitch(coordinator, *key),
    )


class PlaylistSwitch(StationEntity, SwitchEntity):
    """Turns a playlist on or off until somebody changes it again."""

    _attr_translation_key = "playlist"

    def __init__(self, coordinator: RustyCastCoordinator, station: int, playlist: int) -> None:
        """Create the switch of a playlist."""
        super().__init__(coordinator, station, f"playlist_{playlist}")
        self.playlist_id = playlist
        self._show()

    def _show(self) -> Playlist | None:
        playlist = next((p for p in self.playlists if p["id"] == self.playlist_id), None)
        if playlist:
            self._attr_name = playlist["name"]
            self._attr_is_on = playlist["enabled"]
        return playlist

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        # A deleted playlist is about to disappear, together with this switch.
        if self._show():
            super()._handle_coordinator_update()

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        async with self.coordinator.command() as client:
            await client.set_playlist_enabled(self.station_id, self.playlist_id, enabled)

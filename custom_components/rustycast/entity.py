"""What all entities have in common."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Sequence
from typing import override

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Playlist, Preset, Station
from .const import DOMAIN, SOURCE_PROGRAM
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator


def station_identifier(coordinator: RustyCastCoordinator, station: int) -> str:
    """Return the identifier of the device of a station."""
    return f"{coordinator.server_id}_{station}"


@callback
def sync_devices(hass: HomeAssistant, entry: RustyCastConfigEntry) -> None:
    """Keep one device for the server and one for each station, with their current names."""
    coordinator = entry.runtime_data
    registry = dr.async_get(hass)
    before: dict[str, str] = {}

    @callback
    def update() -> None:
        data = coordinator.data
        now = {
            coordinator.server_id: f"{data.name} {data.version}",
            **{station_identifier(coordinator, s["id"]): s["name"] for s in data.stations.values()},
        }
        if now == before:
            return
        before.clear()
        before.update(now)
        server = registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, coordinator.server_id)},
            name=data.name,
            manufacturer="RustyCast",
            model="Server",
            sw_version=data.version,
            entry_type=dr.DeviceEntryType.SERVICE,
            configuration_url=coordinator.client.url,
        )
        for station in data.stations.values():
            registry.async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={(DOMAIN, station_identifier(coordinator, station["id"]))},
                name=station["name"],
                manufacturer="RustyCast",
                model="Station",
                entry_type=dr.DeviceEntryType.SERVICE,
                via_device_id=server.id,
                configuration_url=coordinator.client.url,
            )
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if not any((DOMAIN, identifier) in device.identifiers for identifier in now):
                registry.async_remove_device(device.id)

    update()
    entry.async_on_unload(coordinator.async_add_listener(update))


@callback
def sync_entities[K: Hashable](
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    platform: Platform,
    async_add_entities: AddConfigEntryEntitiesCallback,
    wanted: Callable[[], Iterable[K]],
    create: Callable[[K], Entity],
) -> None:
    """Add entities when something appears in RustyCast, and remove them when it is gone."""
    registry = er.async_get(hass)
    known: dict[K, str | None] = {}

    @callback
    def update() -> None:
        keys = dict.fromkeys(wanted())
        for key in [k for k in known if k not in keys]:
            unique_id = known.pop(key)
            if unique_id and (
                entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id)
            ):
                registry.async_remove(entity_id)
        new = {key: create(key) for key in keys if key not in known}
        known.update({key: entity.unique_id for key, entity in new.items()})
        if new:
            async_add_entities(new.values())

    update()
    # What disappeared while Home Assistant was not looking.
    for registered in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registered.domain == platform and registered.unique_id not in known.values():
            registry.async_remove(registered.entity_id)
    entry.async_on_unload(entry.runtime_data.async_add_listener(update))


class StationEntity(CoordinatorEntity[RustyCastCoordinator]):
    """An entity of a station."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: RustyCastCoordinator, station: int, key: str) -> None:
        """Connect the entity with its station."""
        super().__init__(coordinator)
        self.station_id = station
        identifier = station_identifier(coordinator, station)
        self._attr_unique_id = f"{identifier}_{key}"
        self._attr_device_info = dr.DeviceInfo(identifiers={(DOMAIN, identifier)})

    @property
    def station(self) -> Station:
        """Return the state of the station."""
        return self.coordinator.data.stations[self.station_id]

    @property
    def playlists(self) -> list[Playlist]:
        """Return the playlists of the station."""
        return self.coordinator.data.playlists.get(self.station_id, [])

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        # The entities of a deleted station are about to disappear.
        if self.station_id in self.coordinator.data.stations:
            super()._handle_coordinator_update()


def _unique(names: Sequence[tuple[int | str, str]], reserved: str = "") -> dict[int | str, str]:
    """Make names distinguishable, because Home Assistant only gives back the name."""
    count = Counter(name for _, name in names)
    return {
        key: name if count[name] == 1 and name != reserved else f"{name} ({key})"
        for key, name in names
    }


def playlist_names(playlists: Iterable[Playlist]) -> dict[int | str, str]:
    """Return the name to show for each playlist that can be played."""
    names = [(p["id"], p["name"]) for p in playlists if p["enabled"] and p["tracks"]]
    return _unique(names, SOURCE_PROGRAM)


def preset_names(presets: Iterable[Preset]) -> dict[int | str, str]:
    """Return the name to show for each preset. The built-in ones only have identifiers."""
    return _unique(
        [(p["id"], p["name"].capitalize() if p["builtin"] else p["name"]) for p in presets]
    )

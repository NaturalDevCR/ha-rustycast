"""Keeps the state of a server up to date with its live events."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
import random
from typing import Any

from awesomeversion import AwesomeVersion, AwesomeVersionException
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Alert,
    Playlist,
    Preset,
    RustyCastAuthError,
    RustyCastClient,
    RustyCastError,
    RustyCastRefused,
    Station,
    Upcoming,
)
from .const import DOMAIN, LOGGER, MIN_VERSION

type RustyCastConfigEntry = ConfigEntry[RustyCastCoordinator]

# A change in RustyCast often causes several events at once.
COALESCE = 0.3
FIRST_RETRY = 1.0
LAST_RETRY = 60.0


def is_supported(version: str) -> bool:
    """Tell whether a server has everything that this integration needs."""
    try:
        return AwesomeVersion(version) >= AwesomeVersion(MIN_VERSION)
    except AwesomeVersionException:
        return False


@dataclass(frozen=True, slots=True)
class RustyCastData:
    """Everything that is known about a server."""

    name: str
    version: str
    can_control: bool
    stations: dict[int, Station]
    alerts: list[Alert]
    presets: list[Preset]
    playlists: dict[int, list[Playlist]]
    upcoming: dict[int, Upcoming | None]
    # When the state of each station arrived, to know the position in the track.
    received: dict[int, datetime] = field(default_factory=dict)


class RustyCastCoordinator(DataUpdateCoordinator[RustyCastData]):
    """Loads the state once and then follows the events."""

    config_entry: RustyCastConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: RustyCastConfigEntry, client: RustyCastClient
    ) -> None:
        """Prepare, without connecting."""
        super().__init__(hass, LOGGER, config_entry=entry, name=DOMAIN)
        self.client = client
        # What has to be loaded again: a kind and a station, if it belongs to one.
        self._stale: set[tuple[str, int | None]] = set()
        self._wake = asyncio.Event()

    @property
    def server_id(self) -> str:
        """Return the permanent identifier of the server."""
        assert self.config_entry.unique_id
        return self.config_entry.unique_id

    async def _async_update_data(self) -> RustyCastData:
        """Load everything. Only used for the start; afterwards there are events."""
        client = self.client
        try:
            status = await client.status()
            if status["id"] != self.server_id:
                raise UpdateFailed(translation_domain=DOMAIN, translation_key="wrong_server")
            if not is_supported(status["version"]):
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="unsupported_version",
                    translation_placeholders={
                        "version": status["version"],
                        "minimum": MIN_VERSION,
                    },
                )
            stations, alerts, presets = await asyncio.gather(
                client.stations(), client.alerts(), client.presets()
            )
            playlists: dict[int, list[Playlist]] = {}
            upcoming: dict[int, Upcoming | None] = {}
            for station in stations:
                playlists[station["id"]] = await client.playlists(station["id"])
                upcoming[station["id"]] = await self._next_track(station["id"])
        except RustyCastAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except RustyCastError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        now = dt_util.utcnow()
        account = status.get("account")
        return RustyCastData(
            name=status["name"],
            version=status["version"],
            can_control=account is not None and account["role"] != "viewer",
            stations={s["id"]: s for s in stations},
            alerts=alerts,
            presets=presets,
            playlists=playlists,
            upcoming=upcoming,
            received={s["id"]: now for s in stations},
        )

    async def _next_track(self, station: int) -> Upcoming | None:
        return next(iter(await self.client.upcoming(station)), None)

    @callback
    def async_start(self) -> None:
        """Follow the events until the entry is unloaded."""
        for name, job in (("events", self._listen()), ("reload", self._reload())):
            self.config_entry.async_create_background_task(self.hass, job, f"{DOMAIN} {name}")

    async def _listen(self) -> None:
        delay = FIRST_RETRY
        while True:
            try:
                async with aclosing(self.client.events()) as events:
                    async for event in events:
                        delay = FIRST_RETRY
                        self._handle(event)
            except RustyCastAuthError as err:
                # Trying again would only make the server block this address.
                self.async_set_update_error(err)
                self.config_entry.async_start_reauth(self.hass)
                return
            except RustyCastError as err:
                self.async_set_update_error(err)
            except Exception as err:
                # Following the events must never end without anybody noticing.
                LOGGER.exception("Unexpected error in the events of RustyCast")
                self.async_set_update_error(err)
            await asyncio.sleep(delay * random.uniform(0.8, 1.2))
            delay = min(delay * 2, LAST_RETRY)

    @callback
    def _handle(self, event: dict[str, Any]) -> None:
        data = self.data
        match event.get("type"):
            case "hello":
                if event["server"] != self.server_id or not is_supported(event["version"]):
                    # Another server at this address, or an older version was restored.
                    self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
                    return
                now = dt_util.utcnow()
                stations: dict[int, Station] = {s["id"]: s for s in event["stations"]}
                self._mark("account", "presets")
                for station in stations:
                    self._mark("playlists", "upcoming", station=station)
                data = replace(
                    self._without(data.stations.keys() - stations.keys()),
                    name=event["name"],
                    version=event["version"],
                    stations=stations,
                    alerts=event["alerts"],
                    received=dict.fromkeys(stations, now),
                )
            case "station":
                station_id: int = event["station"]["id"]
                if station_id not in data.stations:
                    self._mark("playlists", "upcoming", station=station_id)
                data = replace(
                    data,
                    stations={**data.stations, station_id: event["station"]},
                    received={**data.received, station_id: dt_util.utcnow()},
                )
            case "station_removed":
                data = self._without({event["station"]})
            case "alerts":
                data = replace(data, alerts=event["alerts"])
            case "server":
                data = replace(data, name=event["name"])
            case "queue":
                self._mark("upcoming", station=event["station"])
                return
            case "playlists":
                self._mark("playlists", station=event["station"])
                return
            case "presets":
                self._mark("presets")
                return
            case _:
                return
        self.async_set_updated_data(data)

    def _without(self, stations: set[int]) -> RustyCastData:
        """Return the data without some stations."""

        def keep[T](values: dict[int, T]) -> dict[int, T]:
            return {k: v for k, v in values.items() if k not in stations}

        data = self.data
        return replace(
            data,
            stations=keep(data.stations),
            playlists=keep(data.playlists),
            upcoming=keep(data.upcoming),
            received=keep(data.received),
        )

    def _mark(self, *kinds: str, station: int | None = None) -> None:
        self._stale.update((kind, station) for kind in kinds)
        self._wake.set()

    async def _reload(self) -> None:
        """Load what the events only announce."""
        while True:
            await self._wake.wait()
            await asyncio.sleep(COALESCE)
            self._wake.clear()
            stale, self._stale = self._stale, set()
            for kind, station in sorted(stale, key=str):
                try:
                    await self._load(kind, station)
                except RustyCastRefused as err:
                    # For example a station that was deleted in the meantime.
                    LOGGER.debug("Loading %s of station %s: %s", kind, station, err)
                except RustyCastAuthError:
                    self.config_entry.async_start_reauth(self.hass)
                except RustyCastError as err:
                    # Try again with the next change. A new connection loads everything anyway.
                    self._stale.add((kind, station))
                    LOGGER.debug("Loading %s of station %s: %s", kind, station, err)
                except Exception:
                    LOGGER.exception("Unexpected error loading %s of RustyCast", kind)

    @asynccontextmanager
    async def command(self) -> AsyncIterator[RustyCastClient]:
        """Give access to the server, and explain to the user why something did not work."""
        try:
            yield self.client
        except RustyCastRefused as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refused",
                translation_placeholders={"error": str(err)},
            ) from err
        except RustyCastAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except RustyCastError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _load(self, kind: str, station: int | None) -> None:
        # `self.data` is read after waiting, because events may have changed it.
        if station is not None:
            if kind == "playlists":
                playlists = await self.client.playlists(station)
                if station in self.data.stations:
                    self._update(playlists={**self.data.playlists, station: playlists})
            else:
                upcoming = await self._next_track(station)
                if station in self.data.stations:
                    self._update(upcoming={**self.data.upcoming, station: upcoming})
        elif kind == "presets":
            self._update(presets=await self.client.presets())
        else:
            account = (await self.client.status()).get("account")
            self._update(can_control=account is not None and account["role"] != "viewer")

    @callback
    def _update(self, **changes: Any) -> None:
        """Change a part of the data without claiming that the server can be reached."""
        data = replace(self.data, **changes)
        if data != self.data:
            self.data = data
            self.async_update_listeners()

"""Offers the stations to all media players of Home Assistant."""

from __future__ import annotations

from typing import override

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .api import Station, Stream
from .const import DOMAIN
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator


async def async_get_media_source(hass: HomeAssistant) -> RustyCastMediaSource:
    """Return the source for all servers."""
    return RustyCastMediaSource(hass)


def _stream_name(stream: Stream) -> str:
    name = stream["format"].upper() if stream["format"] != "opus" else "Opus"
    return f"{name} {stream['bitrate']} kbit/s" if stream["bitrate"] else name


class RustyCastMediaSource(MediaSource):
    """Servers contain stations, and these contain formats.

    An identifier is `server`, `server/station` or `server/station/output`.
    """

    name = "RustyCast"

    def __init__(self, hass: HomeAssistant) -> None:
        """Remember where the servers are."""
        super().__init__(DOMAIN)
        self.hass = hass

    def _servers(self) -> dict[str, RustyCastCoordinator]:
        entries: list[RustyCastConfigEntry] = self.hass.config_entries.async_loaded_entries(DOMAIN)
        return {e.runtime_data.server_id: e.runtime_data for e in entries}

    def _find(self, server: str, station: str) -> tuple[RustyCastCoordinator, Station] | None:
        coordinator = self._servers().get(server)
        if coordinator is None or not station.isdecimal():
            return None
        found = coordinator.data.stations.get(int(station))
        return (coordinator, found) if found else None

    @override
    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        server, _, rest = (item.identifier or "").partition("/")
        station_id, _, output = rest.partition("/")
        if found := self._find(server, station_id):
            coordinator, station = found
            for stream in station["streams"]:
                # Without a format, the first one.
                if output in ("", stream["output"]):
                    url = coordinator.client.stream_url(station, stream)
                    return PlayMedia(url, stream["mime"])
        raise Unresolvable(translation_domain=DOMAIN, translation_key="unknown_station")

    @override
    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        servers = self._servers()
        # At the top level there is no identifier, despite its type.
        server, _, station_id = (item.identifier or "").partition("/")
        if station_id:
            if found := self._find(server, station_id):
                return self._station(*found, with_children=True)
        elif server in servers:
            return self._server(servers[server], with_children=True)
        elif not server and len(servers) == 1:
            # No need to choose.
            return self._folder(None, self.name, self._stations(*servers.values()))
        elif not server:
            children = [self._server(c, with_children=False) for c in servers.values()]
            return self._folder(None, self.name, children)
        raise BrowseError(translation_domain=DOMAIN, translation_key="unknown_station")

    def _server(self, coordinator: RustyCastCoordinator, with_children: bool) -> BrowseMediaSource:
        children = self._stations(coordinator) if with_children else None
        return self._folder(coordinator.server_id, coordinator.data.name, children)

    @staticmethod
    def _folder(
        identifier: str | None, title: str, children: list[BrowseMediaSource] | None
    ) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.CHANNELS,
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.CHANNEL,
        )

    def _stations(self, coordinator: RustyCastCoordinator) -> list[BrowseMediaSource]:
        return [
            self._station(coordinator, station, with_children=False)
            for station in coordinator.data.stations.values()
            if station["enabled"] and station["streams"]
        ]

    @staticmethod
    def _station(
        coordinator: RustyCastCoordinator, station: Station, with_children: bool
    ) -> BrowseMediaSource:
        identifier = f"{coordinator.server_id}/{station['id']}"
        streams = station["streams"]
        children = [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=f"{identifier}/{stream['output']}",
                media_class=MediaClass.MUSIC,
                media_content_type=stream["mime"],
                title=_stream_name(stream),
                can_play=True,
                can_expand=False,
            )
            for stream in streams
        ]
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=MediaClass.CHANNEL,
            media_content_type=streams[0]["mime"] if streams else MediaType.MUSIC,
            title=station["name"],
            can_play=bool(streams),
            can_expand=len(streams) > 1,
            children=children if with_children else None,
            children_media_class=MediaClass.MUSIC,
        )

"""One media player for each station."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, override

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import NowPlaying, RustyCastError
from .const import DOMAIN, LOGGER, SOURCE_PROGRAM
from .coordinator import RustyCastConfigEntry, RustyCastCoordinator
from .entity import StationEntity, playlist_names, preset_names, sync_entities

PARALLEL_UPDATES = 0

STATES = {
    "starting": MediaPlayerState.BUFFERING,
    "playing": MediaPlayerState.PLAYING,
    "idle": MediaPlayerState.IDLE,
    "paused": MediaPlayerState.PAUSED,
    "stopped": MediaPlayerState.OFF,
}
CONTROLS = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.SELECT_SOUND_MODE
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RustyCastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the media players."""
    coordinator = entry.runtime_data
    sync_entities(
        hass,
        entry,
        Platform.MEDIA_PLAYER,
        async_add_entities,
        lambda: coordinator.data.stations,
        lambda station: StationPlayer(coordinator, station),
    )


class StationPlayer(StationEntity, MediaPlayerEntity):
    """Shows and controls what all listeners of a station hear."""

    _attr_name = None
    _attr_translation_key = "station"
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_media_content_type = MediaType.MUSIC
    # Covers need the API key, which must not get into the browser.
    _attr_media_image_remotely_accessible = False

    def __init__(self, coordinator: RustyCastCoordinator, station: int) -> None:
        """Create the player of a station."""
        super().__init__(coordinator, station, "player")

    @property
    def _now(self) -> NowPlaying | None:
        return self.station["now"]

    @property
    @override
    def supported_features(self) -> MediaPlayerEntityFeature:
        if self.coordinator.data.can_control:
            return CONTROLS
        return MediaPlayerEntityFeature(0)

    @property
    @override
    def state(self) -> MediaPlayerState | None:
        return STATES.get(self.station["state"])

    @property
    @override
    def volume_level(self) -> float:
        return self.station["volume"]

    @property
    @override
    def media_title(self) -> str | None:
        return self._now["title"] if self._now else None

    @property
    @override
    def media_artist(self) -> str | None:
        return self._now["artist"] or None if self._now else None

    @property
    @override
    def media_album_name(self) -> str | None:
        return self._now["album"] or None if self._now else None

    @property
    @override
    def media_playlist(self) -> str | None:
        return self._now["playlist"] or None if self._now else None

    @property
    @override
    def media_duration(self) -> int | None:
        duration = self._now["duration"] if self._now else None
        return None if duration is None else round(duration)

    @property
    @override
    def media_position(self) -> int | None:
        return round(self._now["position"]) if self._now else None

    @property
    @override
    def media_position_updated_at(self) -> datetime | None:
        return self.coordinator.data.received.get(self.station_id) if self._now else None

    @property
    @override
    def media_image_url(self) -> str | None:
        artwork = self._now["artwork"] if self._now else None
        return self.coordinator.client.absolute(artwork) if artwork else None

    @override
    async def _async_fetch_image(self, url: str) -> tuple[bytes | None, str | None]:
        try:
            return await self.coordinator.client.image(url)
        except RustyCastError as err:
            LOGGER.debug("Loading a cover: %s", err)
            return None, None

    @property
    @override
    def source_list(self) -> list[str]:
        return [SOURCE_PROGRAM, *playlist_names(self.playlists).values()]

    @property
    @override
    def source(self) -> str:
        manual = self.station["manual"]
        if manual is None:
            return SOURCE_PROGRAM
        return playlist_names(self.playlists).get(manual["playlist"], manual["name"])

    @property
    @override
    def sound_mode_list(self) -> list[str]:
        return list(preset_names(self.coordinator.data.presets).values())

    @property
    @override
    def sound_mode(self) -> str | None:
        # The server gives the name, which for the built-in presets is the identifier.
        current = self.station["preset"]
        presets = self.coordinator.data.presets
        names = preset_names(presets)
        return next((names[p["id"]] for p in presets if p["name"] == current), current)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        station = self.station
        manual = station["manual"]
        until = manual["until"] if manual else None
        sound = station["playlist_sound"]
        return {
            "closed": station["closed"],
            "mood": station["mood"],
            "playlist_sound_mode": sound["preset"] if sound else None,
            "source_until": None if until is None else datetime.fromtimestamp(until).astimezone(),
        }

    @override
    async def async_media_play(self) -> None:
        async with self.coordinator.command() as client:
            await client.set_paused(self.station_id, False)

    @override
    async def async_media_pause(self) -> None:
        async with self.coordinator.command() as client:
            await client.set_paused(self.station_id, True)

    @override
    async def async_media_next_track(self) -> None:
        async with self.coordinator.command() as client:
            await client.skip(self.station_id)

    @override
    async def async_set_volume_level(self, volume: float) -> None:
        async with self.coordinator.command() as client:
            await client.set_volume(self.station_id, volume)

    @override
    async def async_select_source(self, source: str) -> None:
        if source == SOURCE_PROGRAM:
            async with self.coordinator.command() as client:
                await client.return_to_program(self.station_id)
        else:
            await self.async_play_playlist(source)

    @override
    async def async_select_sound_mode(self, sound_mode: str) -> None:
        names = preset_names(self.coordinator.data.presets)
        preset = next((key for key, name in names.items() if name == sound_mode), None)
        if preset is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_sound_mode",
                translation_placeholders={"name": sound_mode},
            )
        async with self.coordinator.command() as client:
            await client.set_preset(self.station_id, str(preset))

    async def async_play_playlist(
        self, playlist: str, duration: timedelta | None = None, now: bool = False
    ) -> None:
        """Play a playlist instead of the program."""
        names = playlist_names(self.playlists)
        found = next((k for k, name in names.items() if playlist in (name, str(k))), None)
        if found is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_playlist",
                translation_placeholders={"name": playlist, "station": self.station["name"]},
            )
        minutes = None if duration is None else max(1, round(duration.total_seconds() / 60))
        async with self.coordinator.command() as client:
            await client.play_playlist(self.station_id, int(found), minutes)
            await self._skip_if(now)

    async def async_set_mood(self, mood: str | None = None, now: bool = False) -> None:
        """Leave out the playlists of other moods, or use all."""
        async with self.coordinator.command() as client:
            await client.set_mood(self.station_id, mood or None)
            await self._skip_if(now)

    async def _skip_if(self, now: bool) -> None:
        if now and self.station["state"] == "playing":
            await self.coordinator.client.skip(self.station_id)

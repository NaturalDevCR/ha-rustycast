"""Client for the API of RustyCast. Knows nothing about Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from http import HTTPStatus
from typing import Any, NotRequired, TypedDict
from urllib.parse import quote, urlsplit

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=15)
# Notices within a minute that a server has vanished without a word.
HEARTBEAT = 25


class NowPlaying(TypedDict):
    """The track on air."""

    title: str
    artist: str
    album: str
    artwork: str | None
    position: float
    duration: float | None
    playlist: str
    jingle: bool


class ManualPlaylist(TypedDict):
    """A playlist that plays instead of the program."""

    playlist: int
    name: str
    until: int | None


class PlaylistSound(TypedDict):
    """The sound of a playlist with its own preset."""

    playlist: int
    name: str
    preset: str


class Stream(TypedDict):
    """An address where a station can be heard."""

    output: str
    format: str
    bitrate: int | None
    mime: str
    url: str


class Station(TypedDict):
    """State of a station."""

    id: int
    slug: str
    name: str
    enabled: bool
    state: str
    paused: bool
    closed: bool
    volume: float
    preset: str | None
    playlist_sound: PlaylistSound | None
    listeners: int
    now: NowPlaying | None
    manual: ManualPlaylist | None
    mood: str | None
    moods: list[str]
    streams: list[Stream]


class Playlist(TypedDict):
    """A playlist of a station."""

    id: int
    name: str
    enabled: bool
    tracks: int


class Preset(TypedDict):
    """A sound preset."""

    id: str
    name: str
    builtin: bool


class Alert(TypedDict):
    """A problem that RustyCast reports."""

    key: str
    kind: str
    station: int | None
    detail: str
    at: int


class Upcoming(TypedDict):
    """A track that is expected to play."""

    at: int
    title: str
    artist: str
    playlist: str


class Account(TypedDict):
    """Who the API key belongs to."""

    name: str
    role: str


class Status(TypedDict):
    """Information about the server."""

    id: str
    name: str
    version: str
    setup_needed: bool
    account: NotRequired[Account | None]


class RustyCastError(Exception):
    """The server cannot be reached or gives no usable answer."""


class RustyCastAuthError(RustyCastError):
    """The API key is not valid."""


class RustyCastRefused(RustyCastError):
    """The server understood the request and refuses it."""

    def __init__(self, status: int, code: str, message: str) -> None:
        """Keep the reason."""
        super().__init__(message)
        self.status = status
        self.code = code


def normalize_url(text: str) -> str:
    """Return the address of a server as it is stored, or raise ValueError."""
    text = text.strip()
    if "://" not in text:
        text = f"http://{text}"
    url = urlsplit(text)
    # Reading the port checks it.
    if url.scheme not in ("http", "https") or not url.hostname or url.port == 0:
        raise ValueError(text)
    if url.username or url.query or url.fragment:
        raise ValueError(text)
    return f"{url.scheme}://{url.netloc.lower()}{url.path.rstrip('/')}"


class RustyCastClient:
    """Talks to one server."""

    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str | None) -> None:
        """Remember where and how to connect."""
        self._session = session
        self.url = url
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def absolute(self, path: str) -> str:
        """Return the complete address of something on the server."""
        return f"{self.url}{path}"

    def stream_url(self, station: Station, stream: Stream) -> str:
        """Return where a station can be heard, under the address that is known to work.

        The server may give addresses for the internet, which do not always work at home.
        """
        query = urlsplit(stream["url"]).query
        url = self.absolute(f"/listen/{quote(station['slug'])}/{quote(stream['output'])}")
        return f"{url}?{query}" if query else url

    async def _request(self, method: str, path: str, json: Any = None) -> Any:
        url = f"{self.url}/api/v1{path}"
        try:
            async with self._session.request(
                method, url, json=json, headers=self._headers, timeout=TIMEOUT
            ) as response:
                if response.status >= HTTPStatus.BAD_REQUEST:
                    await self._raise_for(response)
                if response.status == HTTPStatus.NO_CONTENT:
                    return None
                return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise RustyCastError(str(err) or type(err).__name__) from err

    @staticmethod
    async def _raise_for(response: aiohttp.ClientResponse) -> None:
        if response.status == HTTPStatus.UNAUTHORIZED:
            raise RustyCastAuthError("the API key is not valid")
        try:
            body = await response.json()
            code, message = str(body["code"]), str(body["message"])
        except (aiohttp.ClientError, ValueError, KeyError, TypeError) as err:
            # Not from RustyCast, but perhaps from a proxy in front of it.
            raise RustyCastError(f"HTTP {response.status}") from err
        if response.status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise RustyCastError(message)
        raise RustyCastRefused(response.status, code, message)

    async def status(self) -> Status:
        """Return information about the server. Works without a valid key."""
        status: Status = await self._request("GET", "/status")
        if not isinstance(status, dict) or not {"id", "name", "version"} <= status.keys():
            raise RustyCastError("this is not a RustyCast server")
        return status

    async def stations(self) -> list[Station]:
        """Return all stations that the key may see."""
        return await self._request("GET", "/stations")

    async def alerts(self) -> list[Alert]:
        """Return current problems."""
        return await self._request("GET", "/alerts")

    async def presets(self) -> list[Preset]:
        """Return the sound presets."""
        return await self._request("GET", "/presets")

    async def playlists(self, station: int) -> list[Playlist]:
        """Return the playlists of a station."""
        return await self._request("GET", f"/stations/{station}/playlists")

    async def upcoming(self, station: int) -> list[Upcoming]:
        """Return what a station is going to play."""
        return await self._request("GET", f"/stations/{station}/queue")

    async def skip(self, station: int) -> None:
        """Go to the next track."""
        await self._request("POST", f"/stations/{station}/skip")

    async def set_paused(self, station: int, paused: bool) -> None:
        """Send silence, or continue."""
        await self._request("POST", f"/stations/{station}/{'pause' if paused else 'resume'}")

    async def set_volume(self, station: int, volume: float) -> None:
        """Set the volume, from 0 to 1."""
        await self._request("PUT", f"/stations/{station}/volume", {"volume": volume})

    async def play_playlist(self, station: int, playlist: int, minutes: int | None = None) -> None:
        """Play a playlist instead of the program."""
        body = {"playlist": playlist, "minutes": minutes}
        await self._request("PUT", f"/stations/{station}/manual", body)

    async def return_to_program(self, station: int) -> None:
        """Stop playing a playlist chosen by hand."""
        await self._request("DELETE", f"/stations/{station}/manual")

    async def set_mood(self, station: int, mood: str | None) -> None:
        """Leave out the playlists of other moods. None uses all."""
        if mood is None:
            await self._request("DELETE", f"/stations/{station}/mood")
        else:
            await self._request("PUT", f"/stations/{station}/mood", {"mood": mood})

    async def set_preset(self, station: int, preset: str) -> None:
        """Change the sound of a station."""
        await self._request("POST", f"/stations/{station}/dsp/preset", {"preset": preset})

    async def set_playlist_enabled(self, station: int, playlist: int, enabled: bool) -> None:
        """Turn a playlist on or off."""
        path = f"/stations/{station}/playlists/{playlist}/enabled"
        await self._request("PUT", path, {"enabled": enabled})

    async def image(self, url: str) -> tuple[bytes, str]:
        """Fetch a cover from an address made by `absolute`."""
        if not url.startswith(f"{self.url}/"):
            # The key is only for the server itself.
            raise RustyCastError("this image is somewhere else")
        try:
            async with self._session.get(url, headers=self._headers, timeout=TIMEOUT) as response:
                if response.status != HTTPStatus.OK:
                    raise RustyCastError(f"HTTP {response.status}")
                return await response.read(), response.content_type
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RustyCastError(str(err) or type(err).__name__) from err

    async def events(self) -> AsyncGenerator[dict[str, Any]]:
        """Yield live events until the connection ends. The first one is the complete state."""
        url = f"{self.url}/api/v1/events"
        try:
            async with self._session.ws_connect(
                url,
                headers=self._headers,
                heartbeat=HEARTBEAT,
                timeout=aiohttp.ClientWSTimeout(ws_close=5),
            ) as socket:
                async for message in socket:
                    if message.type is aiohttp.WSMsgType.TEXT:
                        event = message.json()
                        if isinstance(event, dict):
                            yield event
                    elif message.type is aiohttp.WSMsgType.ERROR:
                        break
        except aiohttp.WSServerHandshakeError as err:
            if err.status == HTTPStatus.UNAUTHORIZED:
                raise RustyCastAuthError("the API key is not valid") from err
            raise RustyCastError(f"HTTP {err.status}") from err
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise RustyCastError(str(err) or type(err).__name__) from err
        raise RustyCastError("the connection was closed")

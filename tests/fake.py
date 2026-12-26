"""A small server that behaves like RustyCast."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import re
from typing import Any

from aiohttp import WSCloseCode, web

SERVER_ID = "0123456789abcdef0123456789abcdef"
KEY = "rc_operator"


def station(id_: int = 1, name: str = "Garden", **changes: Any) -> dict[str, Any]:
    """Return a station that is playing."""
    slug = name.lower()
    return {
        "id": id_,
        "slug": slug,
        "name": name,
        "description": "",
        "enabled": True,
        "state": "playing",
        "paused": False,
        "closed": False,
        "volume": 0.8,
        "preset": "neutral",
        "playlist_sound": None,
        "listeners": 3,
        "now": {
            "history": 9,
            "track": 5,
            "title": "Morning Light",
            "artist": "Ana",
            "album": "First",
            "artwork": "/api/v1/tracks/5/artwork",
            "position": 12.4,
            "duration": 180.2,
            "started_at": 1_700_000_000,
            "playlist": "Day",
            "jingle": False,
        },
        "manual": None,
        "mood": None,
        "moods": ["Calm", "Party"],
        "streams": [
            {
                "output": "mp3",
                "format": "mp3",
                "bitrate": 192,
                "mime": "audio/mpeg",
                "url": f"https://radio.example.com/listen/{slug}/mp3?token=abc",
            },
            {
                "output": "flac",
                "format": "flac",
                "bitrate": None,
                "mime": "audio/flac",
                "url": f"/listen/{slug}/flac",
            },
        ],
        "hls": f"/hls/{slug}/live.m3u8?token=abc",
        "page": f"/p/{slug}?token=abc",
        **changes,
    }


def alert(kind: str, key: str, station_id: int | None = None, detail: str = "") -> dict[str, Any]:
    """Return a problem."""
    return {"key": key, "kind": kind, "station": station_id, "detail": detail, "at": 1_700_000_000}


class FakeServer:
    """The state of the server, and what was requested from it."""

    def __init__(self) -> None:
        """Start with one station."""
        self.id = SERVER_ID
        self.name = "Home radio"
        self.version = "0.4.0"
        self.role = "operator"
        self.key = KEY
        self.url = ""
        self.stations = {1: station()}
        self.alerts: list[dict[str, Any]] = []
        self.presets = [
            {"id": "neutral", "name": "neutral", "builtin": True},
            {"id": "7", "name": "Evening", "builtin": False},
        ]
        self.playlists = {
            1: [
                {"id": 3, "name": "Day", "enabled": True, "tracks": 20},
                {"id": 4, "name": "Night", "enabled": False, "tracks": 10},
                {"id": 5, "name": "Empty", "enabled": True, "tracks": 0},
            ]
        }
        self.upcoming: dict[int, list[dict[str, Any]]] = {
            1: [{"at": 1_700_000_200, "title": "Rain", "artist": "Leo", "playlist": "Day"}]
        }
        self.commands: list[tuple[str, str, Any]] = []
        self.fail: tuple[int, dict[str, str] | None] | None = None
        self.loads: list[str] = []
        self.connections = 0
        self._sockets: set[web.WebSocketResponse] = set()
        self._connected = asyncio.Event()
        self.app = web.Application()
        self.app.router.add_route("*", "/api/v1/{path:.*}", self._handle)

    def _allowed(self, request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {self.key}"

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        path = request.match_info["path"]
        if path == "status":
            account = {"name": "HA", "role": self.role} if self._allowed(request) else None
            return web.json_response(
                {
                    "id": self.id,
                    "name": self.name,
                    "version": self.version,
                    "setup_needed": False,
                    "account": account,
                }
            )
        if path == "events":
            self.connections += 1
        if not self._allowed(request):
            return web.json_response({"code": "unauthorized", "message": "sign in"}, status=401)
        if path == "events":
            return await self._events(request)
        if request.method != "GET":
            return await self._command(request, path)
        self.loads.append(path)
        if path == "stations":
            return web.json_response(list(self.stations.values()))
        if path in ("alerts", "presets"):
            return web.json_response(getattr(self, path))
        if match := re.fullmatch(r"stations/(\d+)/(playlists|queue)", path):
            values = self.playlists if match[2] == "playlists" else self.upcoming
            if int(match[1]) in self.stations:
                return web.json_response(values.get(int(match[1]), []))
        if path == "tracks/5/artwork":
            return web.Response(body=b"picture", content_type="image/webp")
        return web.json_response({"code": "not_found", "message": "not found"}, status=404)

    async def _command(self, request: web.Request, path: str) -> web.Response:
        body = await request.json() if request.can_read_body else None
        self.commands.append((request.method, path, body))
        if self.fail:
            status, error = self.fail
            return web.json_response(error, status=status) if error else web.Response(status=status)
        return web.Response(status=204)

    async def _events(self, request: web.Request) -> web.StreamResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        await socket.send_json(
            {
                "type": "hello",
                "server": self.id,
                "version": self.version,
                "name": self.name,
                "stations": list(self.stations.values()),
                "alerts": self.alerts,
            }
        )
        self._sockets.add(socket)
        self._connected.set()
        async for _ in socket:
            pass
        self._sockets.discard(socket)
        return socket

    async def connected(self) -> None:
        """Wait until somebody follows the events."""
        async with asyncio.timeout(5):
            await self._connected.wait()

    async def send(self, type_: str, **fields: Any) -> None:
        """Announce something."""
        await self.connected()
        for socket in set(self._sockets):
            await socket.send_json({"type": type_, **fields})

    async def change(self, id_: int = 1, **changes: Any) -> None:
        """Change a station and announce it."""
        self.stations[id_] = {**deepcopy(self.stations[id_]), **changes}
        await self.send("station", station=self.stations[id_])

    async def disconnect(self) -> None:
        """Close all connections."""
        self._connected.clear()
        sockets, self._sockets = self._sockets, set()
        for socket in sockets:
            await socket.close(code=WSCloseCode.GOING_AWAY)

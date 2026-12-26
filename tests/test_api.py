"""Tests of the client."""

from __future__ import annotations

from aiohttp import web
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest

from custom_components.rustycast.api import RustyCastClient, RustyCastError, normalize_url

from .fake import KEY, FakeServer, station


@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("192.168.1.20:8000", "http://192.168.1.20:8000"),
        (" http://Radio.local:8000/ ", "http://radio.local:8000"),
        ("https://example.com/radio/", "https://example.com/radio"),
        ("http://[fd00::1]:8000", "http://[fd00::1]:8000"),
    ],
)
def test_addresses_are_cleaned(text: str, url: str) -> None:
    assert normalize_url(text) == url


@pytest.mark.parametrize(
    "text",
    ["", "ftp://example.com", "http://", "http://a:99999", "http://u:p@a", "http://a/?b=c"],
)
def test_other_addresses_are_refused(text: str) -> None:
    with pytest.raises(ValueError):
        normalize_url(text)


def test_streams_use_the_configured_address() -> None:
    client = RustyCastClient(None, "http://10.0.0.2:8000", KEY)  # type: ignore[arg-type]
    garden = station()
    assert [client.stream_url(garden, s) for s in garden["streams"]] == [
        "http://10.0.0.2:8000/listen/garden/mp3?token=abc",
        "http://10.0.0.2:8000/listen/garden/flac",
    ]


async def test_the_key_stays_on_the_server(hass: HomeAssistant, server: FakeServer) -> None:
    client = RustyCastClient(async_get_clientsession(hass), server.url, KEY)
    url = client.absolute("/api/v1/tracks/5/artwork")
    assert await client.image(url) == (b"picture", "image/webp")
    with pytest.raises(RustyCastError):
        await client.image("http://127.0.0.1:1/cover")


async def test_something_else_is_not_rustycast(
    hass: HomeAssistant, socket_enabled: None, aiohttp_server
) -> None:
    async def status(_: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    app = web.Application()
    app.router.add_get("/api/v1/status", status)
    running = await aiohttp_server(app, host="127.0.0.1")
    client = RustyCastClient(
        async_get_clientsession(hass), f"http://127.0.0.1:{running.port}", None
    )
    with pytest.raises(RustyCastError, match="not a RustyCast"):
        await client.status()

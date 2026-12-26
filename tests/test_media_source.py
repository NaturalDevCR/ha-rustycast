"""Tests of the stations in the media browser."""

from __future__ import annotations

from homeassistant.components.media_player import BrowseError
from homeassistant.components.media_source import (
    Unresolvable,
    async_browse_media,
    async_resolve_media,
)
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake import SERVER_ID, FakeServer

ROOT = "media-source://rustycast"


@pytest.fixture(autouse=True)
async def media_source(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    assert await async_setup_component(hass, "media_source", {})
    await hass.async_block_till_done()


async def test_browse(hass: HomeAssistant) -> None:
    root = await async_browse_media(hass, ROOT)
    [garden] = root.children
    assert (garden.title, garden.can_play, garden.can_expand) == ("Garden", True, True)
    assert (await async_browse_media(hass, f"{ROOT}/{SERVER_ID}")).title == "Home radio"
    formats = await async_browse_media(hass, garden.media_content_id)
    assert [f.title for f in formats.children] == ["MP3 192 kbit/s", "FLAC"]


async def test_play(hass: HomeAssistant, server: FakeServer) -> None:
    media = await async_resolve_media(hass, f"{ROOT}/{SERVER_ID}/1", None)
    assert (media.url, media.mime_type) == (
        f"{server.url}/listen/garden/mp3?token=abc",
        "audio/mpeg",
    )
    media = await async_resolve_media(hass, f"{ROOT}/{SERVER_ID}/1/flac", None)
    assert (media.url, media.mime_type) == (f"{server.url}/listen/garden/flac", "audio/flac")


@pytest.mark.parametrize("path", ["other/1", f"{SERVER_ID}/2", f"{SERVER_ID}/x"])
async def test_unknown(hass: HomeAssistant, path: str) -> None:
    with pytest.raises(Unresolvable):
        await async_resolve_media(hass, f"{ROOT}/{path}", None)
    with pytest.raises(BrowseError):
        await async_browse_media(hass, f"{ROOT}/{path}")


async def test_unknown_format(hass: HomeAssistant) -> None:
    with pytest.raises(Unresolvable):
        await async_resolve_media(hass, f"{ROOT}/{SERVER_ID}/1/ogg", None)


async def test_without_a_connected_server(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    await hass.config_entries.async_unload(loaded.entry_id)
    assert (await async_browse_media(hass, ROOT)).children == []
    with pytest.raises(Unresolvable):
        await async_resolve_media(hass, f"{ROOT}/{SERVER_ID}/1", None)

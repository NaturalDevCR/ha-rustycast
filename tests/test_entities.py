"""Tests of what can be seen and controlled."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import probatio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import Eventually
from .fake import FakeServer

PLAYER = "media_player.garden"


async def call(hass: HomeAssistant, action: str, entity: str = PLAYER, **data: Any) -> None:
    domain, name = action.split(".")
    await hass.services.async_call(domain, name, {"entity_id": entity, **data}, blocking=True)


async def test_player(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    player = hass.states.get(PLAYER)
    assert player.state == "playing"
    expected = {
        "volume_level": 0.8,
        "media_title": "Morning Light",
        "media_artist": "Ana",
        "media_album_name": "First",
        "media_playlist": "Day",
        "media_position": 12,
        "media_duration": 180,
        "source": "program",
        "source_list": ["program", "Day"],
        "sound_mode": "Neutral",
        "sound_mode_list": ["Neutral", "Evening"],
        "closed": False,
        "mood": None,
    }
    assert {k: player.attributes[k] for k in expected} == expected
    assert player.attributes["media_position_updated_at"]


@pytest.mark.parametrize(
    ("changes", "state", "problem"),
    [
        ({"state": "starting"}, "buffering", "off"),
        ({"state": "idle"}, "idle", "on"),
        ({"state": "paused", "paused": True}, "paused", "off"),
        ({"state": "paused", "closed": True}, "paused", "off"),
        ({"state": "stopped"}, "off", "on"),
        ({"state": "stopped", "enabled": False}, "off", "off"),
    ],
)
async def test_states(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    eventually: Eventually,
    changes: dict[str, Any],
    state: str,
    problem: str,
) -> None:
    await server.change(now=None, **changes)
    await eventually(lambda: hass.states.get(PLAYER).state == state)
    assert hass.states.get(PLAYER).attributes["closed"] == changes.get("closed", False)
    assert "media_title" not in hass.states.get(PLAYER).attributes
    assert hass.states.get("binary_sensor.garden_problem").state == problem


@pytest.mark.parametrize(
    ("action", "data", "command"),
    [
        ("media_player.media_play", {}, ("POST", "resume", None)),
        ("media_player.media_pause", {}, ("POST", "pause", None)),
        ("media_player.media_next_track", {}, ("POST", "skip", None)),
        ("media_player.volume_set", {"volume_level": 0.5}, ("PUT", "volume", {"volume": 0.5})),
        (
            "media_player.select_source",
            {"source": "Day"},
            ("PUT", "manual", {"playlist": 3, "minutes": None}),
        ),
        ("media_player.select_source", {"source": "program"}, ("DELETE", "manual", None)),
        (
            "media_player.select_sound_mode",
            {"sound_mode": "Evening"},
            ("POST", "dsp/preset", {"preset": "7"}),
        ),
        (
            "rustycast.play_playlist",
            {"playlist": "Day", "duration": {"minutes": 90}},
            ("PUT", "manual", {"playlist": 3, "minutes": 90}),
        ),
        ("rustycast.set_mood", {"mood": "Calm"}, ("PUT", "mood", {"mood": "Calm"})),
        ("rustycast.set_mood", {}, ("DELETE", "mood", None)),
    ],
)
async def test_control(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    action: str,
    data: dict[str, Any],
    command: tuple[str, str, Any],
) -> None:
    await call(hass, action, **data)
    method, path, body = command
    assert server.commands == [(method, f"stations/1/{path}", body)]


async def test_changes_at_once(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    await call(hass, "rustycast.play_playlist", playlist="Day", now=True)
    await call(hass, "rustycast.set_mood", mood="Calm", now=True)
    paths = [path.removeprefix("stations/1/") for _, path, _ in server.commands]
    assert paths == ["manual", "skip", "mood", "skip"]
    # There is nothing to skip.
    await server.change(state="paused", paused=True, now=None)
    await eventually(lambda: hass.states.get(PLAYER).state == "paused")
    await call(hass, "rustycast.set_mood", now=True)
    assert server.commands[4:] == [("DELETE", "stations/1/mood", None)]


async def test_what_is_not_possible(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError, match="no playlist"):
        await call(hass, "rustycast.play_playlist", playlist="Night")
    with pytest.raises(ServiceValidationError, match="no sound preset"):
        await call(hass, "media_player.select_sound_mode", sound_mode="Other")
    with pytest.raises(probatio.Invalid):
        await call(hass, "rustycast.play_playlist", playlist="Day", duration={"seconds": 5})
    assert not server.commands

    server.fail = (422, {"code": "invalid", "message": "no playlist has this mood"})
    with pytest.raises(HomeAssistantError, match="refused this: no playlist has this mood"):
        await call(hass, "rustycast.set_mood", mood="Other")
    server.fail = (HTTPStatus.BAD_GATEWAY, None)
    with pytest.raises(HomeAssistantError, match="cannot be reached: HTTP 502"):
        await call(hass, "media_player.media_pause")
    server.key = "rc_new"
    with pytest.raises(HomeAssistantError, match="does not accept the API key"):
        await call(hass, "media_player.media_pause")
    await hass.async_block_till_done()
    assert hass.config_entries.flow.async_progress()[0]["context"]["source"] == "reauth"


async def test_a_playlist_with_a_time_and_a_sound(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    await server.change(
        manual={"playlist": 3, "name": "Day", "until": 1_800_000_000},
        playlist_sound={"playlist": 3, "name": "Day", "preset": "Evening"},
        preset=None,
    )
    await eventually(lambda: hass.states.get(PLAYER).attributes["source"] == "Day")
    attributes = hass.states.get(PLAYER).attributes
    assert attributes["source_until"].timestamp() == 1_800_000_000
    assert attributes["playlist_sound_mode"] == "Evening"
    assert "sound_mode" not in attributes


async def test_equal_names(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    server.playlists[1] = [
        {"id": i, "name": name, "enabled": True, "tracks": 1}
        for i, name in enumerate(("Day", "Day", "program"), start=3)
    ]
    await server.send("playlists", station=1)
    expected = ["program", "Day (3)", "Day (4)", "program (5)"]
    await eventually(lambda: hass.states.get(PLAYER).attributes["source_list"] == expected)
    await call(hass, "media_player.select_source", source="Day (4)")
    assert server.commands[0][2] == {"playlist": 4, "minutes": None}


async def test_moods(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    select = "select.garden_mood"
    assert hass.states.get(select).state == "all_moods"
    assert hass.states.get(select).attributes["options"] == ["all_moods", "Calm", "Party"]
    await call(hass, "select.select_option", select, option="Party")
    await call(hass, "select.select_option", select, option="all_moods")
    assert server.commands == [
        ("PUT", "stations/1/mood", {"mood": "Party"}),
        ("DELETE", "stations/1/mood", None),
    ]
    await server.change(mood="Party")
    await eventually(lambda: hass.states.get(select).state == "Party")
    assert hass.states.get("sensor.garden_active_mood").state == "Party"
    # Without moods there is nothing to choose.
    await server.change(mood=None, moods=[])
    await eventually(lambda: hass.states.get(select) is None)
    assert hass.states.get("sensor.garden_active_mood") is None
    await server.change(moods=["Calm"])
    await eventually(lambda: hass.states.get(select))


async def test_playlists(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    assert hass.states.get("switch.garden_day").state == "on"
    assert hass.states.get("switch.garden_night").state == "off"
    await call(hass, "switch.turn_on", "switch.garden_night")
    await call(hass, "switch.turn_off", "switch.garden_day")
    assert server.commands == [
        ("PUT", "stations/1/playlists/4/enabled", {"enabled": True}),
        ("PUT", "stations/1/playlists/3/enabled", {"enabled": False}),
    ]
    server.playlists[1] = [
        {"id": 3, "name": "Noon", "enabled": False, "tracks": 20},
        {"id": 9, "name": "New", "enabled": True, "tracks": 1},
    ]
    await server.send("playlists", station=1)
    await eventually(lambda: hass.states.get("switch.garden_new"))
    assert hass.states.get("switch.garden_night") is None
    day = hass.states.get("switch.garden_day")
    assert (day.state, day.attributes["friendly_name"]) == ("off", "Garden Noon")


async def test_sensors(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    assert hass.states.get("sensor.garden_listeners").state == "3"
    assert hass.states.get("sensor.garden_current_playlist").state == "Day"
    following = hass.states.get("sensor.garden_next_track")
    assert following.state == "Leo - Rain"
    assert following.attributes["expected_at"].timestamp() == 1_700_000_200
    server.upcoming[1] = [{"at": 1, "title": "x" * 300, "artist": "", "playlist": "Day"}]
    await server.send("queue", station=1)
    await eventually(lambda: len(hass.states.get("sensor.garden_next_track").state) == 255)


async def test_presets(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    server.presets.append({"id": "8", "name": "Soft", "builtin": False})
    await server.send("presets")
    await eventually(lambda: "Soft" in hass.states.get(PLAYER).attributes["sound_mode_list"])


async def test_a_viewer_only_sees(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, eventually: Eventually
) -> None:
    server.role = "viewer"
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    features = hass.states.get(PLAYER).attributes["supported_features"]
    assert features == MediaPlayerEntityFeature(0)
    assert not hass.states.async_entity_ids(("select", "switch"))
    assert hass.states.get("sensor.garden_active_mood")
    # The role was changed. The server says so with the next connection.
    server.role = "operator"
    await server.connected()
    await server.disconnect()
    await eventually(lambda: len(hass.states.async_entity_ids("switch")) == 3)
    assert hass.states.get(PLAYER).attributes["supported_features"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_cover_is_fetched_with_the_key(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, hass_client_no_auth: Any
) -> None:
    address = hass.states.get(PLAYER).attributes["entity_picture"]
    assert address.startswith("/api/media_player_proxy/")
    response = await (await hass_client_no_auth()).get(address)
    assert (response.status, await response.read()) == (HTTPStatus.OK, b"picture")

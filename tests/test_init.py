"""Tests of the connection and of what follows from its events."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rustycast.const import DOMAIN
from custom_components.rustycast.diagnostics import async_get_config_entry_diagnostics

from .conftest import Eventually
from .fake import KEY, SERVER_ID, FakeServer, alert, station

PLAYER = "media_player.garden"


def device(hass: HomeAssistant, entry: MockConfigEntry, identifier: str) -> Any:
    registry = dr.async_get(hass)
    return registry.async_get_device_by_identifier((DOMAIN, identifier), entry.entry_id)


def reauth_flows(hass: HomeAssistant) -> int:
    return sum(
        f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress()
    )


@pytest.mark.parametrize(
    ("changes", "state", "reauth"),
    [
        ({"key": "rc_new"}, ConfigEntryState.SETUP_ERROR, 1),
        ({"version": "0.3.0"}, ConfigEntryState.SETUP_RETRY, 0),
        ({"id": "another"}, ConfigEntryState.SETUP_RETRY, 0),
    ],
)
async def test_setup_that_does_not_work(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    changes: dict[str, str],
    state: ConfigEntryState,
    reauth: int,
) -> None:
    for name, value in changes.items():
        setattr(server, name, value)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is state
    assert reauth_flows(hass) == reauth


async def test_a_lost_connection_comes_back(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    states: list[str] = []
    hass.bus.async_listen("state_changed", lambda e: states.append(e.data["new_state"].state))
    server.stations[1]["volume"] = 0.3
    server.playlists[1][1]["enabled"] = True
    await server.disconnect()
    await eventually(lambda: hass.states.get(PLAYER).attributes.get("volume_level") == 0.3)
    assert STATE_UNAVAILABLE in states
    await eventually(lambda: hass.states.get("switch.garden_night").state == "on")


async def test_a_revoked_key_is_not_tried_again(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    server.key = "rc_new"
    await server.disconnect()
    await eventually(lambda: reauth_flows(hass) == 1)
    assert hass.states.get(PLAYER).state == STATE_UNAVAILABLE
    # One from the setup and one that was refused.
    assert server.connections == 2


async def test_stations_come_and_go(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    server.playlists[2] = [{"id": 8, "name": "Loud", "enabled": True, "tracks": 1}]
    server.stations[2] = station(2, "Terrace")
    await server.send("station", station=server.stations[2])
    await eventually(lambda: hass.states.get("switch.terrace_loud"))
    terrace = f"{SERVER_ID}_2"
    assert device(hass, loaded, terrace).via_device_id == device(hass, loaded, SERVER_ID).id

    await server.change(2, name="Roof")
    await eventually(lambda: device(hass, loaded, terrace).name == "Roof")

    del server.stations[2]
    await server.send("station_removed", station=2)
    await eventually(lambda: device(hass, loaded, terrace) is None)
    left = er.async_entries_for_config_entry(er.async_get(hass), loaded.entry_id)
    assert not [e.entity_id for e in left if f"{SERVER_ID}_2" in e.unique_id]
    assert hass.states.get(PLAYER).state == "playing"


async def test_what_disappeared_meanwhile_is_removed(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    assert hass.states.get("switch.garden_night")
    await hass.config_entries.async_unload(loaded.entry_id)
    del server.playlists[1][1]
    await hass.config_entries.async_setup(loaded.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get("switch.garden_night") is None
    assert er.async_get(hass).async_get("switch.garden_day")


async def test_events_are_only_loaded_when_needed(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    server.loads.clear()
    server.upcoming[1] = []
    for _ in range(5):
        await server.send("queue", station=1)
    await server.send("something_new")
    await eventually(lambda: hass.states.get("sensor.garden_next_track").state == "unknown")
    assert server.loads == ["stations/1/queue"]


async def test_the_name_of_the_server(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    await server.send("server", name="Office")
    await eventually(lambda: device(hass, loaded, SERVER_ID).name == "Office")


async def test_repairs(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    issues = ir.async_get(hass).issues
    server.alerts = [
        alert("disk_low", "disk", detail="/data"),
        alert("track_failed", "track-5", 1, "song.mp3"),
    ]
    await server.send("alerts", alerts=server.alerts)
    await eventually(lambda: (DOMAIN, f"{SERVER_ID}_disk") in issues)
    assert len(issues) == 1
    sensor = hass.states.get("sensor.home_radio_alerts")
    assert sensor.state == "2"
    assert sensor.attributes["alerts"][1]["station"] == "Garden"

    await server.send("alerts", alerts=[])
    await eventually(lambda: not issues)

    await server.send("alerts", alerts=server.alerts)
    await eventually(lambda: issues)
    await hass.config_entries.async_unload(loaded.entry_id)
    assert not issues


async def test_diagnostics_have_no_secrets(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, eventually: Eventually
) -> None:
    await server.send("alerts", alerts=[alert("undeclared_proxy", "proxy", detail="192.0.2.7")])
    await eventually(lambda: hass.states.get("sensor.home_radio_alerts").state == "1")
    text = str(await async_get_config_entry_diagnostics(hass, loaded))
    assert "Morning Light" in text
    for secret in (KEY, "127.0.0.1", "192.0.2.7", "token=abc", "radio.example.com"):
        assert secret not in text

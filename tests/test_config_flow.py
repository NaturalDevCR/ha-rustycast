"""Tests of the setup in the user interface."""

from __future__ import annotations

from ipaddress import ip_address
from typing import Any

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rustycast.const import DOMAIN

from .fake import KEY, SERVER_ID, FakeServer


def discovery(server: FakeServer, id_: str = SERVER_ID) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address("127.0.0.1"),
        ip_addresses=[ip_address("127.0.0.1")],
        port=int(server.url.rsplit(":", 1)[1]),
        hostname="rustycast-0123456789ab.local.",
        type="_rustycast._tcp.local.",
        name="Home radio 0123456789ab._rustycast._tcp.local.",
        properties={"id": id_, "version": "0.4.0", "api": "/api/v1"},
    )


async def start(hass: HomeAssistant, source: str, data: Any = None) -> Any:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": source}, data=data)


async def submit(hass: HomeAssistant, result: Any, **values: str) -> Any:
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    await hass.async_block_till_done()
    return result


async def test_by_hand(hass: HomeAssistant, server: FakeServer) -> None:
    result = await start(hass, SOURCE_USER)
    assert result["type"] is FlowResultType.FORM
    result = await submit(hass, result, url="http://", api_key=KEY)
    assert result["errors"] == {CONF_URL: "invalid_url"}
    result = await submit(hass, result, url="http://127.0.0.1:1", api_key=KEY)
    assert result["errors"] == {"base": "cannot_connect"}
    result = await submit(hass, result, url=server.url, api_key="rc_wrong")
    assert result["errors"] == {CONF_API_KEY: "invalid_auth"}
    server.version = "0.3.0"
    result = await submit(hass, result, url=server.url, api_key=KEY)
    assert result["errors"] == {"base": "unsupported_version"}
    server.version = "0.4.1"
    result = await submit(hass, result, url=f"{server.url}/", api_key=KEY)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home radio"
    assert result["data"] == {CONF_URL: server.url, CONF_API_KEY: KEY}
    assert result["result"].unique_id == SERVER_ID
    # The same server again.
    result = await submit(hass, await start(hass, SOURCE_USER), url=server.url, api_key=KEY)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")


async def test_discovered(hass: HomeAssistant, server: FakeServer) -> None:
    result = await start(hass, SOURCE_ZEROCONF, discovery(server))
    assert result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"]["name"] == "Home radio"
    result = await submit(hass, result, api_key="rc_wrong")
    assert result["errors"] == {CONF_API_KEY: "invalid_auth"}
    result = await submit(hass, result, api_key=KEY)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: server.url, CONF_API_KEY: KEY}


@pytest.mark.parametrize(
    ("changes", "id_", "reason"),
    [
        ({"version": "0.3.0"}, SERVER_ID, "unsupported_version"),
        ({}, "another", "wrong_server"),
        ({"url": "http://127.0.0.1:1"}, SERVER_ID, "cannot_connect"),
    ],
)
async def test_discovery_of_something_unusable(
    hass: HomeAssistant, server: FakeServer, changes: dict[str, str], id_: str, reason: str
) -> None:
    for name, value in changes.items():
        setattr(server, name, value)
    result = await start(hass, SOURCE_ZEROCONF, discovery(server, id_))
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, reason)


@pytest.mark.parametrize(
    ("old", "moves"),
    [
        ("http://192.0.2.1:8000", True),
        ("http://radio.example.com:8000", False),
        ("https://192.0.2.1", False),
    ],
)
async def test_a_server_that_moved(
    hass: HomeAssistant, server: FakeServer, old: str, moves: bool
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=SERVER_ID, data={CONF_URL: old, CONF_API_KEY: KEY}
    )
    entry.add_to_hass(hass)
    result = await start(hass, SOURCE_ZEROCONF, discovery(server))
    await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_URL] == (server.url if moves else old)


async def test_a_second_address_changes_nothing(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    info = discovery(server)
    info.port = 1
    assert (await start(hass, SOURCE_ZEROCONF, info))["reason"] == "already_configured"
    assert loaded.data[CONF_URL] == server.url


async def test_a_new_key(hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry) -> None:
    server.key = "rc_new"
    result = await loaded.start_reauth_flow(hass)
    result = await submit(hass, result, api_key="rc_wrong")
    assert result["errors"] == {CONF_API_KEY: "invalid_auth"}
    result = await submit(hass, result, api_key="rc_new")
    assert result["reason"] == "reauth_successful"
    assert loaded.data == {CONF_URL: server.url, CONF_API_KEY: "rc_new"}


async def test_another_address(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    result = await loaded.start_reconfigure_flow(hass)
    result = await submit(hass, result, url="http://")
    assert result["errors"] == {CONF_URL: "invalid_url"}
    server.key = "rc_new"
    result = await submit(hass, result, url=server.url)
    assert result["errors"] == {CONF_API_KEY: "invalid_auth"}
    result = await submit(hass, result, url=server.url, api_key="rc_new")
    assert result["reason"] == "reconfigure_successful"
    assert loaded.data[CONF_API_KEY] == "rc_new"

    server.id = "another"
    result = await submit(hass, await loaded.start_reconfigure_flow(hass), url=server.url)
    assert result["reason"] == "wrong_server"

"""Shared fixtures."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable, Generator
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rustycast.const import DOMAIN

from .fake import KEY, SERVER_ID, FakeServer

type Eventually = Callable[[Callable[[], Any]], Any]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading custom integrations in every test."""


@pytest.fixture(autouse=True)
def fast() -> Generator[None]:
    """Do not wait long."""
    with (
        patch("custom_components.rustycast.coordinator.COALESCE", 0.01),
        patch("custom_components.rustycast.coordinator.FIRST_RETRY", 0.02),
    ):
        yield


@pytest.fixture
async def server(
    hass: HomeAssistant, socket_enabled: None, aiohttp_server: Any
) -> AsyncGenerator[FakeServer]:
    """Run a server on this computer."""
    fake = FakeServer()
    running = await aiohttp_server(fake.app, host="127.0.0.1")
    fake.url = f"http://127.0.0.1:{running.port}"
    yield fake
    await fake.disconnect()


@pytest.fixture
def entry(server: FakeServer) -> MockConfigEntry:
    """Return a configuration that is not set up yet."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Home radio",
        unique_id=SERVER_ID,
        data={CONF_URL: server.url, CONF_API_KEY: KEY},
    )


@pytest.fixture
async def loaded(
    hass: HomeAssistant, entry: MockConfigEntry, server: FakeServer, eventually: Eventually
) -> AsyncGenerator[MockConfigEntry]:
    """Set up the integration, and unload it after the test."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # The first event makes everything load once more.
    await eventually(lambda: server.loads.count("stations/1/queue") == 2)
    yield entry
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


@pytest.fixture
def eventually(hass: HomeAssistant) -> Eventually:
    """Wait until something is true, because events arrive through a real connection."""

    async def wait(condition: Callable[[], Any]) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)
                await hass.async_block_till_done()

    return wait

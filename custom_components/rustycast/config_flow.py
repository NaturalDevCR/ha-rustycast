"""Setup of a server in the user interface."""

from __future__ import annotations

from collections.abc import Mapping
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntryState, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import probatio

from .api import RustyCastAuthError, RustyCastClient, RustyCastError, Status, normalize_url
from .const import DOMAIN, LOGGER, MIN_VERSION
from .coordinator import RustyCastConfigEntry, is_supported

URL = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
KEY = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
USER_SCHEMA = probatio.Schema(
    {probatio.Required(CONF_URL): URL, probatio.Required(CONF_API_KEY): KEY}
)
KEY_SCHEMA = probatio.Schema({probatio.Required(CONF_API_KEY): KEY})
RECONFIGURE_SCHEMA = probatio.Schema(
    {probatio.Required(CONF_URL): URL, probatio.Optional(CONF_API_KEY): KEY}
)


def _is_reachable(entry: RustyCastConfigEntry) -> bool:
    return entry.state is ConfigEntryState.LOADED and entry.runtime_data.last_update_success


class RustyCastConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds a server and changes its address or key."""

    VERSION = 1

    def __init__(self) -> None:
        """Prepare for a discovered server."""
        self._url = ""
        self._name = ""

    async def _check(self, url: str, api_key: str) -> tuple[Status | None, dict[str, str]]:
        """Return the server at an address, or what is wrong."""
        client = RustyCastClient(async_get_clientsession(self.hass), url, api_key)
        try:
            status = await client.status()
            if not is_supported(status["version"]):
                return None, {"base": "unsupported_version"}
            # The status can also be read without a valid key.
            await client.stations()
        except RustyCastAuthError:
            return None, {CONF_API_KEY: "invalid_auth"}
        except RustyCastError:
            return None, {"base": "cannot_connect"}
        except Exception:
            LOGGER.exception("Unexpected error while checking a RustyCast server")
            return None, {"base": "unknown"}
        return status, {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the address and the key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = normalize_url(user_input[CONF_URL])
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            else:
                status, errors = await self._check(url, user_input[CONF_API_KEY])
                if status:
                    return await self._create(status, url, user_input[CONF_API_KEY])
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
            description_placeholders={"minimum": MIN_VERSION},
        )

    async def _create(self, status: Status, url: str, api_key: str) -> ConfigFlowResult:
        await self.async_set_unique_id(status["id"], raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=status["name"], data={CONF_URL: url, CONF_API_KEY: api_key}
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Offer a server that announces itself."""
        server = discovery_info.properties.get("id")
        if not server or not discovery_info.port:
            return self.async_abort(reason="cannot_connect")
        address = discovery_info.ip_address
        host = f"[{address}]" if address.version == 6 else str(address)
        self._url = f"http://{host}:{discovery_info.port}"
        entry = await self.async_set_unique_id(server)
        if entry:
            if self._may_move(entry):
                self._abort_if_unique_id_configured(updates={CONF_URL: self._url})
            return self.async_abort(reason="already_configured")

        client = RustyCastClient(async_get_clientsession(self.hass), self._url, None)
        try:
            status = await client.status()
        except RustyCastError:
            return self.async_abort(reason="cannot_connect")
        if status["id"] != server:
            return self.async_abort(reason="wrong_server")
        if not is_supported(status["version"]):
            return self.async_abort(
                reason="unsupported_version", description_placeholders={"minimum": MIN_VERSION}
            )
        self._name = status["name"]
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    @staticmethod
    def _may_move(entry: RustyCastConfigEntry) -> bool:
        """Tell whether a new address can take the place of the configured one.

        Not if the old one still works, because a server may have several. And not if somebody
        chose a name or a secure connection.
        """
        url = urlsplit(entry.data[CONF_URL])
        try:
            ip_address(url.hostname or "")
        except ValueError:
            return False
        return url.scheme == "http" and not _is_reachable(entry)

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the key of a discovered server."""
        errors: dict[str, str] = {}
        if user_input is not None:
            status, errors = await self._check(self._url, user_input[CONF_API_KEY])
            if status:
                return await self._create(status, self._url, user_input[CONF_API_KEY])
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=KEY_SCHEMA,
            errors=errors,
            description_placeholders={
                "name": self._name,
                "url": self._url,
                "minimum": MIN_VERSION,
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start when the key is no longer valid."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            status, errors = await self._check(entry.data[CONF_URL], user_input[CONF_API_KEY])
            if status:
                await self.async_set_unique_id(status["id"])
                self._abort_if_unique_id_mismatch(reason="wrong_server")
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=KEY_SCHEMA,
            errors=errors,
            description_placeholders={"name": entry.title, "minimum": MIN_VERSION},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, and the key if there is a new one."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = normalize_url(user_input[CONF_URL])
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            else:
                api_key = user_input.get(CONF_API_KEY) or entry.data[CONF_API_KEY]
                status, errors = await self._check(url, api_key)
                if status:
                    await self.async_set_unique_id(status["id"])
                    self._abort_if_unique_id_mismatch(reason="wrong_server")
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_URL: url, CONF_API_KEY: api_key}
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, user_input or {CONF_URL: entry.data[CONF_URL]}
            ),
            errors=errors,
            description_placeholders={"name": entry.title, "minimum": MIN_VERSION},
        )

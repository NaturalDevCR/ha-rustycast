"""Actions that go beyond those of a media player."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_platform_entity_service
import probatio

from .const import DOMAIN

# The limits of RustyCast.
DURATION = probatio.All(
    cv.time_period, probatio.Range(min=timedelta(minutes=1), max=timedelta(days=7))
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        "play_playlist",
        entity_domain=MEDIA_PLAYER_DOMAIN,
        func="async_play_playlist",
        schema={
            probatio.Required("playlist"): cv.string,
            probatio.Optional("duration"): DURATION,
            probatio.Optional("now", default=False): cv.boolean,
        },
    )
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        "set_mood",
        entity_domain=MEDIA_PLAYER_DOMAIN,
        func="async_set_mood",
        schema={
            probatio.Optional("mood"): cv.string,
            probatio.Optional("now", default=False): cv.boolean,
        },
    )

"""Shows problems that somebody has to solve among the repairs of Home Assistant."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .coordinator import RustyCastConfigEntry

# Other alerts go away by themselves or are about a single track.
SEVERITY = {
    "media_unavailable": ir.IssueSeverity.ERROR,
    "disk_low": ir.IssueSeverity.ERROR,
    "backup_failed": ir.IssueSeverity.ERROR,
    "port_unavailable": ir.IssueSeverity.WARNING,
    "undeclared_proxy": ir.IssueSeverity.WARNING,
    "geoip_missing": ir.IssueSeverity.WARNING,
}


@callback
def sync_issues(hass: HomeAssistant, entry: RustyCastConfigEntry) -> None:
    """Follow the alerts of a server."""
    coordinator = entry.runtime_data
    shown: dict[str, str] = {}

    @callback
    def update() -> None:
        data = coordinator.data
        alerts = {
            f"{coordinator.server_id}_{alert['key']}": alert
            for alert in data.alerts
            if alert["kind"] in SEVERITY
        }
        for issue_id in [i for i in shown if i not in alerts]:
            del shown[issue_id]
            ir.async_delete_issue(hass, DOMAIN, issue_id)
        for issue_id, alert in alerts.items():
            if shown.get(issue_id) == alert["detail"]:
                continue
            shown[issue_id] = alert["detail"]
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=SEVERITY[alert["kind"]],
                translation_key=alert["kind"],
                translation_placeholders={
                    "server": data.name,
                    "detail": alert["detail"],
                    "url": coordinator.client.url,
                },
            )

    @callback
    def remove() -> None:
        for issue_id in shown:
            ir.async_delete_issue(hass, DOMAIN, issue_id)

    update()
    entry.async_on_unload(coordinator.async_add_listener(update))
    entry.async_on_unload(remove)

"""Expose each newly observed Native lock doorbell press."""

from collections import deque
from datetime import UTC, datetime
import time

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import callback

from .const import RING_MAX_AGE
from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK

ALERT_MAX_AGE = 300


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add a ring event entity for each lock."""
    async_add_entities(
        NativeDoorbell(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "lock"
    )
    async_add_entities(
        NativeSecurityAlert(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
    )


class NativeDoorbell(ApplianceEntity, EventEntity):
    """Report new ring IDs independently of other recent presses."""

    _attr_name = "Doorbell press"
    _attr_device_class = EventDeviceClass.DOORBELL
    _attr_event_types = ["ring"]

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_doorbell_press_{coordinator.device.id}")
        self._seen = deque(
            (event["id"] for event in coordinator.data["doorbell_events"]), maxlen=128,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.last_update_success:
            now = time.time()
            for ring in reversed(self.coordinator.data["doorbell_events"]):
                activity_id = ring["id"]
                if activity_id in self._seen:
                    continue
                self._seen.append(activity_id)
                if 0 <= now - ring["occurred_at"] <= RING_MAX_AGE:
                    self._trigger_event("ring", {
                        "activity_id": activity_id,
                        "occurred_at": datetime.fromtimestamp(ring["occurred_at"], UTC).isoformat(),
                    })
                    self.async_write_ha_state()
        super()._handle_coordinator_update()


class NativeSecurityAlert(ApplianceEntity, EventEntity):
    """Report each new intruder, lurker or other alert once."""

    _attr_name = "Security alert"
    _attr_icon = "mdi:shield-alert"
    _attr_event_types = ["alert"]

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_security_alert_{coordinator.device.id}")
        self._seen = deque((alert["id"] for alert in coordinator.data.get("alerts") or ()), maxlen=256)

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.last_update_success:
            now = time.time()
            for alert in reversed(self.coordinator.data.get("alerts") or []):
                if alert["id"] in self._seen:
                    continue
                self._seen.append(alert["id"])
                occurred_at = alert["occurred_at"]
                if occurred_at is not None and -60 <= now - occurred_at <= ALERT_MAX_AGE:
                    self._trigger_event("alert", {
                        "alert_id": alert["id"],
                        "title": alert["title"],
                        "severity": alert["severity"],
                        "occurred_at": datetime.fromtimestamp(occurred_at, UTC).isoformat(),
                    })
                    self.async_write_ha_state()
        super()._handle_coordinator_update()

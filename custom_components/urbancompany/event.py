"""Expose each newly observed Native lock doorbell press."""

from collections import deque
from datetime import UTC, datetime
import time

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import callback

from .const import RING_MAX_AGE
from .coordinator import ApplianceCoordinator, ApplianceEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add a ring event entity for each lock."""
    async_add_entities(
        NativeDoorbell(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "lock"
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

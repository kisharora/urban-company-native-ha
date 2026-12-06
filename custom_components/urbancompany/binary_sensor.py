"""Expose low battery and compatibility doorbell sensors."""

import time

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .const import RING_MAX_AGE
from .coordinator import ApplianceCoordinator, ApplianceEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add diagnostic sensors for each lock."""
    async_add_entities(
        entity
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "lock"
        for entity in (NativeRingSensor(coordinator), NativeBatterySensor(coordinator))
    )


class NativeBatterySensor(ApplianceEntity, BinarySensorEntity):
    """Report the low-battery warning from the lock screen."""

    _attr_name = "Battery low"
    _attr_device_class = BinarySensorDeviceClass.BATTERY

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_battery_low_{coordinator.device.id}")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data["battery_warning"]


class NativeRingSensor(ApplianceEntity, BinarySensorEntity):
    """Indicate that a ring occurred recently."""

    _attr_name = "Doorbell"
    _attr_icon = "mdi:doorbell-video"

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_doorbell_{coordinator.device.id}")

    @property
    def is_on(self) -> bool:
        events = self.coordinator.data["doorbell_events"]
        return bool(events and 0 <= time.time() - events[0]["occurred_at"] <= RING_MAX_AGE)

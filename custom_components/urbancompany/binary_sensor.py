"""Expose low battery and compatibility doorbell sensors."""

import time

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.helpers.entity import EntityCategory

from .const import RING_MAX_AGE
from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK

DIAGNOSTIC = EntityCategory.DIAGNOSTIC
GEN4_SENSORS = (
    BinarySensorEntityDescription(key="door_open", name="Door", device_class=BinarySensorDeviceClass.DOOR),
    BinarySensorEntityDescription(
        key="online", name="Online", device_class=BinarySensorDeviceClass.CONNECTIVITY, entity_category=DIAGNOSTIC,
    ),
    *(
        BinarySensorEntityDescription(key=key, name=name, icon=icon, entity_category=DIAGNOSTIC)
        for key, name, icon in (
            ("child_lock", "Child lock", "mdi:account-child"),
            ("high_security", "High security mode", "mdi:shield-lock"),
            ("do_not_disturb", "Do not disturb", "mdi:bell-sleep"),
            ("muted", "Lock muted", "mdi:volume-off"),
            ("lurker_alarm", "Lurker alarm", "mdi:account-alert"),
            ("personalised_greetings", "Personalised greetings", "mdi:hand-wave"),
            ("member_entry_notifications", "Member entry notifications", "mdi:bell-ring"),
            ("visitor_codes", "Visitor codes created", "mdi:form-textbox-password"),
            ("access_request", "Access request pending", "mdi:account-question"),
            ("home_doorbell", "Home doorbell connected", "mdi:doorbell"),
        )
    ),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add diagnostic sensors for each lock."""
    async_add_entities(
        entity
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "lock"
        for entity in (NativeRingSensor(coordinator), NativeBatterySensor(coordinator))
    )
    async_add_entities(
        NativeStatusSensor(coordinator, desc)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
        for desc in GEN4_SENSORS
    )


class NativeStatusSensor(ApplianceEntity, BinarySensorEntity):
    """Report one status or setting from a Lock Ultra."""

    def __init__(self, coordinator: ApplianceCoordinator, desc: BinarySensorEntityDescription) -> None:
        super().__init__(coordinator, f"uc_status_{coordinator.device.id}_{desc.key}")
        self.entity_description = desc

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.get(self.entity_description.key)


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

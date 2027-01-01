"""Expose Native lock and purifier measurements."""

from datetime import UTC, datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfVolume
from homeassistant.helpers.entity import EntityCategory

from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK

MEASURE = SensorStateClass.MEASUREMENT
DIAGNOSTIC = EntityCategory.DIAGNOSTIC

SENSORS = {
    "lock": (
        SensorEntityDescription(
            key="battery", name="Battery", device_class=SensorDeviceClass.BATTERY,
            native_unit_of_measurement=PERCENTAGE, state_class=MEASURE,
        ),
        SensorEntityDescription(key="last_unlocked_by", name="Last unlocked by", icon="mdi:account-key"),
        SensorEntityDescription(key="last_unlock_time", name="Last unlock time", icon="mdi:clock-outline"),
        SensorEntityDescription(
            key="last_unlock_method", name="Last unlock method",
            icon="mdi:key-wireless", entity_category=DIAGNOSTIC,
        ),
        SensorEntityDescription(
            key="members_count", name="Members registered",
            icon="mdi:account-group", entity_category=DIAGNOSTIC,
        ),
    ),
    "ro": (
        SensorEntityDescription(key="tap_tds", name="Tap TDS", native_unit_of_measurement="ppm", state_class=MEASURE),
        SensorEntityDescription(key="output_tds", name="Output TDS", native_unit_of_measurement="ppm", state_class=MEASURE),
        SensorEntityDescription(
            key="water_tank_percentage", name="Water tank level",
            native_unit_of_measurement=PERCENTAGE, state_class=MEASURE,
        ),
        SensorEntityDescription(
            key="water_tank_liters", name="Water tank volume",
            native_unit_of_measurement=UnitOfVolume.LITERS, state_class=MEASURE,
        ),
        SensorEntityDescription(
            key="daily_usage_liters", name="Daily water usage",
            native_unit_of_measurement=UnitOfVolume.LITERS,
            device_class=SensorDeviceClass.WATER, state_class=SensorStateClass.TOTAL_INCREASING,
        ),
        SensorEntityDescription(
            key="filter_life_percentage", name="Filter life percentage",
            native_unit_of_measurement=PERCENTAGE, state_class=MEASURE,
        ),
        SensorEntityDescription(
            key="filter_life_months", name="Filter life months",
            native_unit_of_measurement="months", state_class=MEASURE,
        ),
        SensorEntityDescription(
            key="filter_efficiency", name="Filter efficiency",
            native_unit_of_measurement=PERCENTAGE, state_class=MEASURE,
        ),
        SensorEntityDescription(
            key="flow_rate", name="Purification flow rate",
            native_unit_of_measurement="L/h", state_class=MEASURE,
        ),
        SensorEntityDescription(key="filter_health", name="Filter health"),
        SensorEntityDescription(key="water_used_last", name="Last dispensed time"),
        SensorEntityDescription(key="last_sterilized", name="Last sterilization"),
        SensorEntityDescription(key="last_cleaned", name="Last cleaning"),
    ),
}

GEN4_SENSORS = (
    SensorEntityDescription(key="wifi_network", name="Wi-Fi network", icon="mdi:wifi", entity_category=DIAGNOSTIC),
    SensorEntityDescription(
        key="wifi_signal", name="Wi-Fi strength", icon="mdi:wifi-strength-2", entity_category=DIAGNOSTIC,
    ),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add measurements for all discovered devices."""
    async_add_entities(
        NativeSensor(coordinator, desc)
        for coordinator in entry.runtime_data.values()
        for desc in SENSORS[coordinator.device.kind]
    )
    async_add_entities(
        entity
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
        for entity in (
            *(NativeSensor(coordinator, desc) for desc in GEN4_SENSORS),
            NativeActivitySensor(coordinator),
            NativeAlertSensor(coordinator),
            NativeMembersSensor(coordinator),
            NativeVisitorCodesSensor(coordinator),
        )
    )


class NativeSensor(ApplianceEntity, SensorEntity):
    """Publish a single reported measurement."""

    def __init__(self, coordinator: ApplianceCoordinator, desc: SensorEntityDescription) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_{desc.key}")
        self.entity_description = desc

    @property
    def native_value(self):
        return self.coordinator.data.get(self.entity_description.key)


def _public(event: dict) -> dict:
    """Describe an event without its private media URL."""
    occurred_at = event["occurred_at"]
    return {
        "title": event["title"],
        "detail": event["detail"],
        "day": event.get("day"),
        "occurred_at": datetime.fromtimestamp(occurred_at, UTC).isoformat() if occurred_at else None,
    }


class NativeActivitySensor(ApplianceEntity, SensorEntity):
    """Report the latest door activity and list the recent ones."""

    _attr_name = "Last activity"
    _attr_icon = "mdi:history"
    _unrecorded_attributes = frozenset({"activities"})

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_last_activity")

    @property
    def native_value(self) -> str | None:
        recent = self.coordinator.data["recent_activity"]
        return recent[0]["title"] if recent else None

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        recent = data["recent_activity"]
        return {
            "detail": recent[0]["detail"] if recent else None,
            "activities": [_public(event) for event in data.get("history") or recent],
        }


class NativeAlertSensor(ApplianceEntity, SensorEntity):
    """Report the latest security alert and list the recent ones."""

    _attr_name = "Last alert"
    _attr_icon = "mdi:shield-alert"
    _unrecorded_attributes = frozenset({"alerts"})

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_last_alert")

    @property
    def native_value(self) -> str | None:
        alerts = self.coordinator.data.get("alerts")
        return alerts[0]["title"] if alerts else None

    @property
    def extra_state_attributes(self) -> dict:
        alerts = self.coordinator.data.get("alerts") or []
        listed = [{**_public(alert), "severity": alert["severity"]} for alert in alerts]
        return {**({k: v for k, v in listed[0].items() if k != "title"} if listed else {}), "alerts": listed}


class NativeMembersSensor(ApplianceEntity, SensorEntity):
    """List members with their access and number of unlock credentials."""

    _attr_name = "Members"
    _attr_icon = "mdi:account-details"
    _attr_entity_category = DIAGNOSTIC
    _unrecorded_attributes = frozenset({"members"})

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_members")

    @property
    def native_value(self) -> str | None:
        members = self.coordinator.data.get("members")
        return ", ".join(member["name"] for member in members)[:255] if members else None

    @property
    def extra_state_attributes(self) -> dict:
        return {"members": self.coordinator.data.get("members") or []}


class NativeVisitorCodesSensor(ApplianceEntity, SensorEntity):
    """Count active visitor codes and describe them without revealing them."""

    _attr_name = "Active visitor codes"
    _attr_icon = "mdi:form-textbox-password"
    _unrecorded_attributes = frozenset({"visitor_codes"})

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_visitor_codes")

    @property
    def native_value(self) -> int | None:
        codes = self.coordinator.data.get("visitor_codes")
        return None if codes is None else len(codes)

    @property
    def extra_state_attributes(self) -> dict:
        return {"visitor_codes": self.coordinator.data.get("visitor_codes") or []}

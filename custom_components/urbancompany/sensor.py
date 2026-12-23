"""Expose Native lock and purifier measurements."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfVolume
from homeassistant.helpers.entity import EntityCategory

from .coordinator import ApplianceCoordinator, ApplianceEntity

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
            key="ro_membrane_percentage", name="RO membrane efficiency",
            native_unit_of_measurement=PERCENTAGE, state_class=MEASURE, entity_category=DIAGNOSTIC,
        ),
        SensorEntityDescription(key="consumption_weekly_avg", name="Weekly average consumption", icon="mdi:water"),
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


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add measurements for all discovered devices."""
    async_add_entities(
        NativeSensor(coordinator, desc)
        for coordinator in entry.runtime_data.values()
        for desc in SENSORS[coordinator.device.kind]
    )


class NativeSensor(ApplianceEntity, SensorEntity):
    """Publish a single reported measurement."""

    def __init__(self, coordinator: ApplianceCoordinator, desc: SensorEntityDescription) -> None:
        super().__init__(coordinator, f"uc_sensor_{coordinator.device.id}_{desc.key}")
        self.entity_description = desc

    @property
    def native_value(self):
        return self.coordinator.data.get(self.entity_description.key)

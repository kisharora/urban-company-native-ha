"""Control a Lock Ultra's volume."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.helpers.entity import EntityCategory

from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK, LOCK_VOLUMES


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add a volume slider for each Lock Ultra."""
    async_add_entities(
        NativeVolume(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
    )


class NativeVolume(ApplianceEntity, NumberEntity):
    """Set the nearest of the lock's levels: 0 (muted), 34, 67 or 100."""

    _attr_name = "Volume"
    _attr_icon = "mdi:volume-high"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"uc_number_{coordinator.device.id}_volume")

    @property
    def native_value(self) -> int | None:
        if self.coordinator.data.get("muted"):
            return 0
        level = str(self.coordinator.data.get("volume")).upper()
        return next((percent for percent, name in LOCK_VOLUMES.items() if name == level), None)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_command(self.coordinator.client.set_lock_volume, value)

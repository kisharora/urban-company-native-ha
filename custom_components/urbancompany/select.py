"""Expose the Native M2's glass and bottle volume presets."""

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError

from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native import UrbanCompanyError
from .urbancompany_native.client import BOTTLE_VOLUMES, GLASS_VOLUMES


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add one preset selector for each dispenser."""
    async_add_entities(
        NativePreset(coordinator, dispenser, volumes)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "ro"
        for dispenser, volumes in (("glass", GLASS_VOLUMES), ("bottle", BOTTLE_VOLUMES))
    )


class NativePreset(ApplianceEntity, SelectEntity):
    """Read and change a purifier preset."""

    def __init__(
        self, coordinator: ApplianceCoordinator, dispenser: str, volumes: tuple[int, ...],
    ) -> None:
        super().__init__(coordinator, f"uc_ro_{dispenser}_preset_{coordinator.device.id}")
        self._dispenser = dispenser
        self._attr_name = f"{dispenser.title()} dispense preset"
        self._attr_options = [f"{volume} mL" for volume in volumes]

    @property
    def current_option(self) -> str | None:
        value = self.coordinator.data.get(f"{self._dispenser}_preset_ml")
        return f"{value} mL" if value is not None else None

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            raise HomeAssistantError("Unsupported Urban Company dispensing volume")
        volume = int(option.split()[0])
        try:
            await self.hass.async_add_executor_job(
                self.coordinator.client.set_purifier_preset,
                self.coordinator.device, self._dispenser, volume,
            )
        except UrbanCompanyError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()

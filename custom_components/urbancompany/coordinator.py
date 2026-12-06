"""Poll each appliance independently."""

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .urbancompany_native import Appliance, UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError

_LOGGER = logging.getLogger(__name__)
MODELS = {"lock": "Native Lock Pro", "ro": "Native M2 Water Purifier"}


class ApplianceCoordinator(DataUpdateCoordinator[dict]):
    """Refresh one device's cloud data."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: UrbanCompanyClient,
        device: Appliance,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Urban Company {MODELS[device.kind]}",
            update_interval=timedelta(seconds=10 if device.kind == "lock" else 60),
        )
        self.client = client
        self.device = device

    async def _async_update_data(self) -> dict:
        read = self.client.lock_state if self.device.kind == "lock" else self.client.purifier_state
        try:
            return await self.hass.async_add_executor_job(read, self.device)
        except UrbanCompanyAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except UrbanCompanyError as err:
            raise UpdateFailed(str(err)) from err


class ApplianceEntity(CoordinatorEntity[ApplianceCoordinator]):
    """Common device identity for all appliance entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ApplianceCoordinator, unique_id: str) -> None:
        super().__init__(coordinator)
        device = coordinator.device
        self._attr_unique_id = unique_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.id)},
            name=device.name,
            manufacturer="Urban Company",
            model=MODELS[device.kind],
            model_id=device.model,
        )

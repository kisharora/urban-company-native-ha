"""Poll each appliance independently."""

from datetime import timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .urbancompany_native.client import GEN4_LOCK
from .urbancompany_native import Appliance, UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError

_LOGGER = logging.getLogger(__name__)
MODELS = {
    "SMART_LOCK_GEN3": "Native Lock Pro",
    "SMART_LOCK_GEN4_ULTRA": "Native Lock Ultra",
    "RO_NATIVE_M2_UC": "Native M2 Water Purifier",
}


ACTIVITY_INTERVAL = 30
SETTINGS_INTERVAL = 600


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
            name=f"Urban Company {MODELS[device.model]}",
            update_interval=timedelta(seconds=10 if device.kind == "lock" else 60),
        )
        self.client = client
        self.device = device
        self._extra: dict = {}
        self._due = {"activity": 0.0, "settings": 0.0}

    async def _async_update_data(self) -> dict:
        if self.device.model == GEN4_LOCK:
            read = self._read_gen4
        elif self.device.kind == "lock":
            read = self.client.lock_state
        else:
            read = self.client.purifier_state
        try:
            return await self.hass.async_add_executor_job(read, self.device)
        except UrbanCompanyAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except UrbanCompanyError as err:
            raise UpdateFailed(str(err)) from err

    async def async_command(self, command, *args):
        """Run a client command, then read the lock's settings back."""
        try:
            result = await self.hass.async_add_executor_job(command, self.device, *args)
        except (UrbanCompanyError, ValueError) as err:
            raise HomeAssistantError(str(err)) from err
        finally:
            self._due["settings"] = 0.0
            await self.async_refresh()
        return result

    @callback
    def async_apply_door_open(self) -> None:
        """Show a pushed door opening now and fetch its details."""
        if self.data is not None and not self.data.get("door_open"):
            self.async_set_updated_data({**self.data, "door_open": True})
        self._due["activity"] = 0.0
        self.hass.async_create_task(self.async_request_refresh())

    def _read_gen4(self, device: Appliance) -> dict:
        """Read the main screen every time and slower-changing screens less often."""
        state = self.client.lock_state(device)
        now = time.monotonic()
        for name, interval, read in (
            ("activity", ACTIVITY_INTERVAL, self._read_activity),
            ("settings", SETTINGS_INTERVAL, self.client.lock_settings),
        ):
            if now < self._due[name]:
                continue
            self._due[name] = now + interval
            try:
                self._extra.update(read(device))
            except UrbanCompanyAuthError:
                raise
            except UrbanCompanyError as err:
                _LOGGER.debug("Lock %s unavailable: %s", name, err)

        # The main screen lists only three activities, so keep rings from the full history.
        extra = dict(self._extra)
        rings = {event["id"]: event for event in extra.pop("rings", [])}
        rings.update({event["id"]: event for event in state["doorbell_events"]})
        state["doorbell_events"] = sorted(
            rings.values(), key=lambda event: (event["occurred_at"], event["id"]), reverse=True,
        )
        return {**state, **extra}

    def _read_activity(self, device: Appliance) -> dict:
        history = self.client.lock_history(device)
        return {
            "alerts": self.client.lock_alerts(device),
            "history": history,
            "rings": [
                event for event in history
                if event["is_ring"] and event["id"] and event["occurred_at"] is not None
            ],
        }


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
            model=MODELS[device.model],
            model_id=device.model,
        )

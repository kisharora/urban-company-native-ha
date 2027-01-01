"""Show a Lock Ultra's door and unlock it when the owner has allowed that."""

from homeassistant.components.lock import LockEntity
from homeassistant.exceptions import ServiceValidationError

from .access import async_check_pin, unlock_allowed
from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add a lock entity for each Lock Ultra."""
    async_add_entities(
        NativeLock(coordinator, entry)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
    )


class NativeLock(ApplianceEntity, LockEntity):
    """The door locks itself, so only unlocking can be requested."""

    _attr_name = None

    def __init__(self, coordinator: ApplianceCoordinator, entry) -> None:
        super().__init__(coordinator, f"uc_lock_{coordinator.device.id}")
        self._entry = entry
        if unlock_allowed(entry):
            self._attr_code_format = r"^\d{4,8}$"

    @property
    def is_locked(self) -> bool | None:
        is_open = self.coordinator.data.get("door_open")
        return None if is_open is None else not is_open

    async def async_lock(self, **kwargs) -> None:
        raise ServiceValidationError("This lock locks itself when the door closes")

    async def async_unlock(self, **kwargs) -> None:
        async_check_pin(self._entry, kwargs.get("code"))
        self._attr_is_unlocking = True
        self.async_write_ha_state()
        try:
            await self.coordinator.async_command(self.coordinator.client.unlock)
        finally:
            self._attr_is_unlocking = False
            self.async_write_ha_state()

"""Control a Lock Ultra's on/off settings."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.helpers.entity import EntityCategory

from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native import UrbanCompanyClient
from .urbancompany_native.client import GEN4_LOCK


@dataclass(frozen=True, kw_only=True)
class NativeSwitchDescription(SwitchEntityDescription):
    """Pair a reading with the client method that changes it."""

    command: Callable


def _always_on(data: dict) -> bool | None:
    schedules = data.get("dnd_schedules")
    if schedules is None:
        return None
    return any(schedule["always"] and schedule["enabled"] for schedule in schedules)


SWITCHES = tuple(
    NativeSwitchDescription(key=key, name=name, icon=icon, command=command, entity_category=EntityCategory.CONFIG)
    for key, name, icon, command in (
        ("child_lock", "Child lock", "mdi:account-child", UrbanCompanyClient.set_child_lock),
        ("high_security", "High security mode", "mdi:shield-lock", UrbanCompanyClient.set_high_security),
        ("do_not_disturb_always", "Do not disturb", "mdi:bell-sleep", UrbanCompanyClient.set_do_not_disturb),
        ("muted", "Mute", "mdi:volume-off", UrbanCompanyClient.set_lock_muted),
        ("lurker_alarm", "Lurker alarm", "mdi:account-alert", UrbanCompanyClient.set_lurker_alarm),
        ("personalised_greetings", "Personalised greetings", "mdi:hand-wave", UrbanCompanyClient.set_greetings),
        (
            "member_entry_notifications", "Member entry notifications", "mdi:bell-ring",
            UrbanCompanyClient.set_entry_notifications,
        ),
    )
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add the settings of each Lock Ultra."""
    async_add_entities(
        NativeSwitch(coordinator, desc)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
        for desc in SWITCHES
    )


class NativeSwitch(ApplianceEntity, SwitchEntity):
    """Read and change one lock setting."""

    entity_description: NativeSwitchDescription

    def __init__(self, coordinator: ApplianceCoordinator, desc: NativeSwitchDescription) -> None:
        super().__init__(coordinator, f"uc_switch_{coordinator.device.id}_{desc.key}")
        self.entity_description = desc

    @property
    def is_on(self) -> bool | None:
        if self.entity_description.key == "do_not_disturb_always":
            return _always_on(self.coordinator.data)
        return self.coordinator.data.get(self.entity_description.key)

    async def _async_set(self, enabled: bool) -> None:
        command = getattr(self.coordinator.client, self.entity_description.command.__name__)
        await self.coordinator.async_command(command, enabled)

    async def async_turn_on(self, **kwargs) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._async_set(False)

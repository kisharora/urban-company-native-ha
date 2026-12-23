"""Home Assistant integration for Urban Company Native devices."""

import asyncio

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er

from .const import CONF_AUTH_TOKEN, CONF_DEVICE_ID, DOMAIN, PLATFORMS
from .coordinator import ApplianceCoordinator
from .urbancompany_native import UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError

NativeConfigEntry = ConfigEntry[dict[str, ApplianceCoordinator]]
SERVICE_UNLOCK_DOOR = "unlock_door"
UNLOCK_DOOR_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("activity_id"): cv.string,
})


async def async_setup_entry(hass: HomeAssistant, entry: NativeConfigEntry) -> bool:
    """Discover devices and set up their Home Assistant platforms."""
    client = UrbanCompanyClient(entry.data.get(CONF_AUTH_TOKEN), entry.data.get(CONF_DEVICE_ID))
    try:
        appliances = await hass.async_add_executor_job(client.discover)
    except UrbanCompanyAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except UrbanCompanyError as err:
        raise ConfigEntryNotReady(str(err)) from err
    if not appliances:
        raise ConfigEntryNotReady("No supported Urban Company Native appliances found")

    entry.runtime_data = {
        device.id: ApplianceCoordinator(hass, entry, client, device)
        for device in appliances
    }
    await asyncio.gather(*(
        coordinator.async_config_entry_first_refresh()
        for coordinator in entry.runtime_data.values()
    ))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if not hass.services.has_service(DOMAIN, SERVICE_UNLOCK_DOOR):
        hass.services.async_register(
            DOMAIN, SERVICE_UNLOCK_DOOR, _async_unlock_door(hass), schema=UNLOCK_DOOR_SCHEMA,
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NativeConfigEntry) -> bool:
    """Unload the Home Assistant platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _async_unlock_door(hass: HomeAssistant):
    async def handler(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        entity_entry = er.async_get(hass).async_get(entity_id)
        device_entry = entity_entry and dr.async_get(hass).async_get(entity_entry.device_id)
        appliance_id = next(
            (value for domain, value in (device_entry.identifiers if device_entry else ()) if domain == DOMAIN),
            None,
        )
        coordinator = None
        if appliance_id:
            for config_entry in hass.config_entries.async_entries(DOMAIN):
                coordinator = (config_entry.runtime_data or {}).get(appliance_id)
                if coordinator:
                    break
        if coordinator is None:
            raise HomeAssistantError(f"{entity_id} is not an Urban Company device")
        await hass.async_add_executor_job(
            coordinator.client.unlock_door, coordinator.device, call.data["activity_id"],
        )
    return handler

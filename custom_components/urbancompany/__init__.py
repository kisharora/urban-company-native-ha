"""Home Assistant integration for Urban Company Native devices."""

import asyncio

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_AUTH_TOKEN, CONF_DEVICE_ID, DOMAIN, PLATFORMS
from .coordinator import ApplianceCoordinator
from .live import LiveUpdates
from .services import async_register_services
from .urbancompany_native import UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError
from .urbancompany_native.client import GEN4_LOCK

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

NativeConfigEntry = ConfigEntry[dict[str, ApplianceCoordinator]]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions that work across accounts."""
    async_register_services(hass)
    return True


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
    for coordinator in entry.runtime_data.values():
        if coordinator.device.model == GEN4_LOCK:
            live = LiveUpdates(hass, coordinator)
            await hass.async_add_executor_job(live.start)

            async def async_stop(live: LiveUpdates = live) -> None:
                await hass.async_add_executor_job(live.stop)

            entry.async_on_unload(async_stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NativeConfigEntry) -> bool:
    """Unload the Home Assistant platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

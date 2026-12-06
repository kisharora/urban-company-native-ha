"""Home Assistant integration for Urban Company Native devices."""

import asyncio

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .const import CONF_AUTH_TOKEN, CONF_DEVICE_ID, PLATFORMS
from .coordinator import ApplianceCoordinator
from .urbancompany_native import UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError

NativeConfigEntry = ConfigEntry[dict[str, ApplianceCoordinator]]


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
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NativeConfigEntry) -> bool:
    """Unload the Home Assistant platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

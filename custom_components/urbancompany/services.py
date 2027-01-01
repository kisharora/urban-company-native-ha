"""Create and delete visitor codes."""

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .access import async_check_pin
from .const import DOMAIN
from .urbancompany_native.client import GEN4_LOCK

TARGET = {vol.Required("device_id"): cv.string, vol.Required("pin"): cv.string}
CREATE = vol.Schema({
    **TARGET,
    vol.Required("name"): cv.string,
    vol.Required("date"): cv.date,
    vol.Required("start_time"): cv.time,
    vol.Required("end_time"): cv.time,
})
DELETE = vol.Schema({**TARGET, vol.Required("visitor_code_id"): cv.string})


@callback
def _authorized_coordinator(call: ServiceCall):
    """Find the chosen lock and check its PIN."""
    device = dr.async_get(call.hass).async_get(call.data["device_id"])
    appliance_ids = {value for domain, value in device.identifiers if domain == DOMAIN} if device else set()
    for entry in call.hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        for appliance_id, coordinator in entry.runtime_data.items():
            if appliance_id in appliance_ids and coordinator.device.model == GEN4_LOCK:
                async_check_pin(entry, call.data["pin"])
                return coordinator
    raise ServiceValidationError("Choose a Native Lock Ultra")


async def _async_create(call: ServiceCall) -> dict:
    coordinator = _authorized_coordinator(call)
    return await coordinator.async_command(
        coordinator.client.create_visitor_code, call.data["name"], call.data["date"].isoformat(),
        call.data["start_time"].strftime("%H:%M"), call.data["end_time"].strftime("%H:%M"),
    )


async def _async_delete(call: ServiceCall) -> None:
    coordinator = _authorized_coordinator(call)
    await coordinator.async_command(coordinator.client.delete_visitor_code, call.data["visitor_code_id"])


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the visitor code actions."""
    hass.services.async_register(
        DOMAIN, "create_visitor_code", _async_create, CREATE, supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, "delete_visitor_code", _async_delete, DELETE)

"""Sign in to Urban Company with a phone number and code, or a pasted token."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import CONF_AUTH_TOKEN, CONF_DEVICE_ID, CONF_PHONE, DOMAIN
from .urbancompany_native import UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError


class UrbanCompanyConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle initial sign-in and reauthentication."""

    VERSION = 1

    def __init__(self) -> None:
        self._client = UrbanCompanyClient()
        self._phone = ""
        self._reauth_entry: config_entries.ConfigEntry | None = None

    async def async_step_reauth(self, entry_data):
        """Start sign-in again after a rejected session."""
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_user()

    async def async_step_user(self, user_input=None):
        """Offer to sign in with a phone number or with an existing token."""
        return self.async_show_menu(step_id="user", menu_options=["phone", "token"])

    async def async_step_phone(self, user_input=None):
        """Request a one-time code."""
        errors = {}
        if user_input:
            self._phone = user_input[CONF_PHONE]
            try:
                await self.hass.async_add_executor_job(self._client.request_otp, self._phone)
            except ValueError:
                errors["base"] = "invalid_phone"
            except UrbanCompanyError:
                errors["base"] = "otp_failed"
            else:
                return await self.async_step_otp()

        return self.async_show_form(
            step_id="phone",
            data_schema=vol.Schema({
                vol.Required(CONF_PHONE): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEL),
                ),
            }),
            errors=errors,
        )

    async def async_step_otp(self, user_input=None):
        """Verify the code and the supported appliances on the account."""
        errors = {}
        if user_input:
            try:
                token = await self.hass.async_add_executor_job(
                    self._client.login_with_otp, self._phone, user_input["otp"],
                )
                appliances = await self.hass.async_add_executor_job(self._client.discover)
            except UrbanCompanyAuthError:
                errors["base"] = "invalid_otp"
            except UrbanCompanyError:
                errors["base"] = "cannot_connect"
            else:
                if not appliances:
                    return self.async_abort(reason="no_devices")
                return await self._finish_login(
                    token, self._client.device_id, appliances[0].account_id,
                )

        return self.async_show_form(
            step_id="otp",
            data_schema=vol.Schema({
                vol.Required("otp"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD),
                ),
            }),
            errors=errors,
        )

    async def async_step_token(self, user_input=None):
        """Verify a token copied from an already-signed-in account."""
        errors = {}
        if user_input:
            token = user_input[CONF_AUTH_TOKEN].strip()
            device_id = user_input.get(CONF_DEVICE_ID, "").strip() or None
            client = UrbanCompanyClient(auth_token=token, device_id=device_id)
            try:
                appliances = await self.hass.async_add_executor_job(client.discover)
            except UrbanCompanyAuthError:
                errors["base"] = "invalid_token"
            except UrbanCompanyError:
                errors["base"] = "cannot_connect"
            else:
                if not appliances:
                    return self.async_abort(reason="no_devices")
                return await self._finish_login(token, client.device_id, appliances[0].account_id)

        return self.async_show_form(
            step_id="token",
            data_schema=vol.Schema({
                vol.Required(CONF_AUTH_TOKEN): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD),
                ),
                vol.Optional(CONF_DEVICE_ID, default=""): selector.TextSelector(),
            }),
            errors=errors,
        )

    async def _finish_login(self, token: str, device_id: str, account_id: str):
        """Create or update the config entry once a working token is confirmed."""
        entry_data = {CONF_AUTH_TOKEN: token, CONF_DEVICE_ID: device_id}
        if self._reauth_entry is not None:
            if self._reauth_entry.unique_id is not None:
                await self.async_set_unique_id(account_id)
                self._abort_if_unique_id_mismatch()
            return self.async_update_reload_and_abort(
                self._reauth_entry, data_updates=entry_data,
            )
        await self.async_set_unique_id(account_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="Urban Company Native", data=entry_data)

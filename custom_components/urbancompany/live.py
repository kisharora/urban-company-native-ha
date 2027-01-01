"""Receive a Lock Ultra's door changes as they happen."""

import json
import logging
from uuid import uuid4

import paho.mqtt.client as mqtt

from homeassistant.core import HomeAssistant, callback

from .coordinator import ApplianceCoordinator
from .urbancompany_native import UrbanCompanyError

_LOGGER = logging.getLogger(__name__)


class LiveUpdates:
    """Hold one account-authenticated connection for one lock."""

    def __init__(self, hass: HomeAssistant, coordinator: ApplianceCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._client: mqtt.Client | None = None

    def start(self) -> None:
        """Connect in the background. Polling continues if this is unavailable."""
        api = self._coordinator.client
        try:
            details = api.live_updates(self._coordinator.device)
        except UrbanCompanyError as err:
            _LOGGER.debug("Live updates unavailable: %s", err)
            return
        if details is None:
            _LOGGER.debug("Live updates are not offered for this lock")
            return

        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"socket-client-{details['user_id']}-{uuid4().hex[:8]}",
            transport="websockets", protocol=mqtt.MQTTv5,
        )
        client.tls_set()
        client.ws_set_options(path=details["path"])
        client.username_pw_set(
            json.dumps({"id": details["user_id"], "role": details["role"]}, separators=(",", ":")),
            api.auth_token,
        )
        client.reconnect_delay_set(5, 300)

        def on_connect(connected, _userdata, _flags, reason, _properties) -> None:
            if reason.is_failure:
                _LOGGER.debug("Live updates refused: %s", reason)
                connected.disconnect()
            else:
                connected.subscribe(details["topic"], qos=1)

        client.on_connect = on_connect
        client.on_message = self._on_message
        client.connect_async(details["host"], details["port"], keepalive=60)
        client.loop_start()
        self._client = client

    def stop(self) -> None:
        """Close the connection."""
        if self._client is not None:
            self._client.disconnect()
            self._client.loop_stop()
            self._client = None

    def _on_message(self, _client, _userdata, message) -> None:
        try:
            payload = json.loads(message.payload)
        except ValueError:
            return
        if isinstance(payload, dict):
            self._hass.loop.call_soon_threadsafe(self._apply, payload)

    @callback
    def _apply(self, payload: dict) -> None:
        # A pushed battery level can differ from the app's own screen, so keep the polled one.
        if payload.get("doorStatus") == "OPEN":
            self._coordinator.async_apply_door_open()
        elif payload.get("doorStatus") or payload.get("reloadPage"):
            self._hass.async_create_task(self._coordinator.async_request_refresh())

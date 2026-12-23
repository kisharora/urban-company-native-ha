"""Account-scoped Urban Company Native cloud client."""

from dataclasses import dataclass, field
import logging
import re
from urllib.parse import urlsplit
from uuid import uuid4

import requests

from .parsing import (
    lock_history,
    lock_summary,
    purifier_diagnostics,
    purifier_filter_metrics,
    purifier_native_details,
    remote_unlock_params,
    texts,
)

_LOGGER = logging.getLogger(__name__)
API = "https://www.urbanclap.com/api"
SCREEN = "/v2/supply/appliances/getScreenDetails"
DETAILS_SCREEN = "/v2/growth/appliances/getDetailsScreen"
UNLOCK_DEVICE = "/v2/supply/iotfyWebhooks/unlockDevice"
MEDIA_HOST = "content.urbancompany.com"
GLASS_VOLUMES = (250, 300, 350, 400)
BOTTLE_VOLUMES = (500, 700, 750, 1000)
PRODUCT_TYPES = {"SMART_LOCK_GEN3": "lock", "RO_NATIVE_M2_UC": "ro", "RO_NATIVE_M2": "ro"}


class UrbanCompanyError(Exception):
    """The server did not return usable appliance data."""


class UrbanCompanyAuthError(UrbanCompanyError):
    """The account session was rejected."""


@dataclass(frozen=True)
class Appliance:
    """An appliance discovered on the signed-in account."""

    id: str
    model: str
    kind: str
    name: str
    account_id: str = field(repr=False)


def media_url(value: str | None) -> str | None:
    """Accept only HTTPS visitor media from the Urban Company CDN."""
    if not isinstance(value, str):
        return None

    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and parsed.netloc == MEDIA_HOST
            and parsed.path.startswith("/")
        ):
            return value
    except ValueError:
        pass
    return None


class UrbanCompanyClient:
    """Access appliances with the account's own authenticated session."""

    def __init__(self, auth_token: str | None = None, device_id: str | None = None):
        self.auth_token = auth_token
        self.device_id = device_id or uuid4().hex[:16]

    def _post(self, path: str, payload: dict) -> dict:
        headers = {
            "Accept": "application/json",
            "Accept-Language": "en-IN",
            "User-Agent": "urban-company-native-ha",
            "X-device-id": self.device_id,
            "x-brand-key": "urbanCompany",
        }
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"

        try:
            response = requests.post(
                API + path, json=payload, headers=headers, timeout=(5, 10),
                allow_redirects=False,
            )
        except requests.RequestException:
            raise UrbanCompanyError("Could not connect to Urban Company") from None

        if response.status_code in (401, 403):
            raise UrbanCompanyAuthError("Urban Company rejected the account session")
        if response.status_code != 200:
            raise UrbanCompanyError(f"Urban Company returned HTTP {response.status_code}")

        try:
            result = response.json()
        except ValueError:
            raise UrbanCompanyError("Urban Company did not return JSON") from None
        if not isinstance(result, dict) or result.get("error") or result.get("success") is False:
            raise UrbanCompanyError("Urban Company rejected the request")
        return result

    def _otp_payload(self, phone: str) -> dict:
        phone = re.sub(r"[ ()-]", "", phone)
        if not re.fullmatch(r"\+?[0-9]{10,15}", phone):
            raise ValueError("Enter the phone number registered with Urban Company")
        return {
            "phone": phone,
            "device_id": self.device_id,
            "version_name": "7.6.74",
            "version_code": "713",
            "device_os": "android",
            "version": 1,
        }

    def request_otp(self, phone: str) -> None:
        """Send a sign-in code to the account's registered phone."""
        self._post("/v2/growth/profile/generateOTP", self._otp_payload(phone))

    def login_with_otp(self, phone: str, otp: str) -> str:
        """Start an authenticated account session using its sign-in code."""
        payload = self._otp_payload(phone)
        payload["otp"] = otp.strip()
        if not re.fullmatch(r"[0-9]{4,8}", payload["otp"]):
            raise UrbanCompanyAuthError("Invalid sign-in code")
        try:
            result = self._post("/v2/growth/profile/loginOrSignup", payload)
        except UrbanCompanyAuthError:
            raise UrbanCompanyAuthError("Urban Company rejected the sign-in code") from None

        data = result.get("data") or {}
        token = data.get("token") or result.get("token") or (data.get("user") or {}).get("token")
        if not isinstance(token, str) or not token:
            raise UrbanCompanyAuthError("Urban Company did not accept the sign-in code")
        self.auth_token = token
        return token

    @staticmethod
    def _data_store(result: dict) -> dict:
        success = result.get("success")
        data = success.get("data") if isinstance(success, dict) else None
        store = data.get("dataStore") if isinstance(data, dict) else None
        if not isinstance(store, dict):
            raise UrbanCompanyError("Missing Urban Company screen data")
        return store

    def discover(self) -> list[Appliance]:
        """List supported appliances associated with the authenticated session."""
        if not self.auth_token:
            raise UrbanCompanyAuthError("Sign in before discovering appliances")

        data = self._data_store(self._post("/v2/growth/appliances/getHomeScreen", {}))
        items = data.get("deviceCardID", {}).get("items", [])
        appliances = {}
        for item in items:
            cards = item.get("data", {}).get("items", [])
            if not cards:
                continue
            card = cards[0].get("data", {})
            params = card.get("tapAction", {}).get("data", {}).get("params", {})
            appliance_id = params.get("applianceId")
            model = params.get("applianceType")
            kind = PRODUCT_TYPES.get(model)
            account_id = params.get("userId") or params.get("customerId")
            if not kind or not all(isinstance(value, str) and value for value in (appliance_id, account_id)):
                continue
            labels = list(texts(item.get("data", {})))
            name = labels[0].replace("\n", " ").strip() if labels else model
            appliances[appliance_id] = Appliance(appliance_id, model, kind, name or model, account_id)
        return list(appliances.values())

    def _screen(self, device: Appliance, name: str, flow: str, **fields) -> dict:
        return self._data_store(self._post(SCREEN, {
            "applianceId": device.id,
            "applianceType": device.model,
            "deviceType": "LOCK" if device.kind == "lock" else "RO",
            "flowType": flow,
            "screenName": name,
            "checkPermission": True,
            **fields,
        }))

    def lock_history(self, device: Appliance, *, doorbell_only: bool = False) -> list[dict]:
        """Return recent lock activity, optionally restricted to doorbell presses."""
        if device.kind != "lock":
            raise ValueError("Lock history requires a Native lock")
        data = self._screen(
            device, "unlock_logs_page", "alerts", unlockLogsEnumIndex=int(doorbell_only),
        )
        return lock_history(data)

    def lock_state(self, device: Appliance) -> dict:
        """Get current lock diagnostics, recent entry activity and doorbell events."""
        if device.kind != "lock":
            raise ValueError("Lock status requires a Native lock")
        data = self._screen(
            device, "device_details", "details",
            userId=device.account_id, customerId=device.account_id,
        )
        state = lock_summary(data, self.lock_history(device))
        state["doorbell_events"] = [
            {**event, "image": media_url(event["image"])}
            for event in self.lock_history(device, doorbell_only=True)
            if event["is_ring"] and event["id"] and event["occurred_at"] is not None
        ]
        state["doorbell_events"].sort(
            key=lambda event: (event["occurred_at"], event["id"]), reverse=True,
        )
        return state

    def visitor_clip_url(self, device: Appliance, activity_id: str) -> str | None:
        """Return a short-lived private video URL for an activity on this lock."""
        if device.kind != "lock":
            raise ValueError("Visitor clips require a Native lock")
        if not re.fullmatch(r"[0-9a-fA-F]{24}", activity_id):
            raise ValueError("Invalid lock activity identifier")
        data = self._screen(
            device, "activity_video_page", "alerts",
            userId=device.account_id, customerId=device.account_id, lockActivityId=activity_id,
        )
        config = data.get("helperDataStore", {}).get("didLoadActionParams", {})
        url = config.get("videoPollingConfigs", {}).get("videoUrl")
        if not url:
            items = data.get("fullScreenVideoWidget", {}).get("items", [])
            if items:
                url = (
                    items[0].get("data", {}).get("media", {}).get("props", {})
                    .get("src", {}).get("uri")
                )
        return media_url(url)

    def unlock_door(self, device: Appliance, activity_id: str) -> None:
        """Approve a pending doorbell remote-unlock request before its window expires."""
        if device.kind != "lock":
            raise ValueError("Remote unlock requires a Native lock")
        if not re.fullmatch(r"[0-9a-fA-F]{24}", activity_id):
            raise ValueError("Invalid lock activity identifier")
        data = self._screen(
            device, "remote_unlock_page", "alerts",
            userId=device.account_id, customerId=device.account_id, lockActivityId=activity_id,
        )
        params = remote_unlock_params(data)
        if params is None:
            raise UrbanCompanyError("Remote unlock request has expired or was already handled")
        result = self._post(UNLOCK_DEVICE, {
            **params,
            "city_key": "city_bangalore_v2",
            "device_id": self.device_id,
            "device_os": "android",
            "device_type": "android",
            "version": "1",
            "version_code": "737",
            "version_name": "7.6.98",
        })
        if not result.get("success", {}).get("data", {}).get("success"):
            raise UrbanCompanyError("Urban Company rejected the remote-unlock request")

    def purifier_state(self, device: Appliance) -> dict:
        """Get Native M2 telemetry, diagnostics and current dispensing presets."""
        if device.kind != "ro":
            raise ValueError("Purifier status requires a Native RO purifier")
        data = self._data_store(self._post(DETAILS_SCREEN, {"applianceId": device.id}))
        state = purifier_native_details(data)
        for read in (self._purifier_filters, self._purifier_diagnostics, self._purifier_presets):
            try:
                state.update(read(device))
            except UrbanCompanyAuthError:
                raise
            except UrbanCompanyError as err:
                _LOGGER.debug("Additional purifier data unavailable: %s", err)
        return state

    def _purifier_filters(self, device: Appliance) -> dict:
        return purifier_filter_metrics(self._screen(device, "filters", "details"))

    def _purifier_diagnostics(self, device: Appliance) -> dict:
        return purifier_diagnostics(self._screen(device, "diagnostics", "details"))

    def _purifier_presets(self, device: Appliance) -> dict:
        values = self._screen(device, "presets", "details").get("helperDataStore", {})
        result = {}
        for field, target, volumes in (
            ("glassQuantityIndex", "glass_preset_ml", GLASS_VOLUMES),
            ("bottleQuantityIndex", "bottle_preset_ml", BOTTLE_VOLUMES),
        ):
            index = values.get(field)
            if type(index) is int and 0 <= index < len(volumes):
                result[target] = volumes[index]
        return result

    def set_purifier_preset(self, device: Appliance, dispenser: str, volume_ml: int) -> None:
        """Set an app-supported preset without triggering water dispensing."""
        options = {"glass": (0, GLASS_VOLUMES), "bottle": (1, BOTTLE_VOLUMES)}
        if device.kind != "ro" or dispenser not in options:
            raise ValueError("Choose a purifier glass or bottle preset")
        index, volumes = options[dispenser]
        if volume_ml not in volumes:
            raise ValueError("Choose one of the supported dispensing volumes")
        self._post("/v2/supply/appliances/updateRoDispensingPreset", {
            "applianceId": device.id,
            "applianceType": device.model,
            "customerId": device.account_id,
            "userId": device.account_id,
            "dispenserTypeIndex": index,
            "quantityIndex": volumes.index(volume_ml),
        })

"""Account-scoped Urban Company Native cloud client."""

from dataclasses import dataclass, field
import logging
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import requests

from .parsing import (
    find_dicts,
    gen4_dnd_schedules,
    gen4_high_security_schedules,
    gen4_lock_alerts,
    gen4_lock_history,
    gen4_lock_members,
    gen4_lock_summary,
    gen4_lock_user,
    gen4_motion,
    gen4_notifications,
    gen4_unlock_methods,
    gen4_unlock_request,
    gen4_visitor_codes,
    gen4_volume,
    gen4_wifi,
    lock_history,
    lock_summary,
    purifier_details,
    purifier_diagnostics,
    texts,
)

_LOGGER = logging.getLogger(__name__)
API = "https://www.urbanclap.com/api"
SCREEN = "/v2/supply/appliances/getScreenDetails"
GEN4_LOCK = "SMART_LOCK_GEN4_ULTRA"
GEN4_SETTINGS = (
    ("settings", "wifi_details_bottomsheet", gen4_wifi),
    ("settings", "lock_volume_settings_page", gen4_volume),
    ("settings", "motion_detection_sensitivity_page", gen4_motion),
    ("settings", "notification_management_page", gen4_notifications),
    ("visitor_code", "visitor_code_list_page", gen4_visitor_codes),
    ("user_management", "dnd_schedule_list_page", gen4_dnd_schedules),
)
LOCK_API = "/v2/appliance-gateway/lock/"
LOCK_VOLUMES = {34: "LOW", 67: "MEDIUM", 100: "HIGH"}
MOTION_LEVELS = ("Low", "Medium", "High")
ALL_DAY = {"startTime": "00:00", "endTime": "23:59"}
WEEK = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
GEN4_LOCK_SCREEN = "/v2/appliance-gateway/presentation/lock/getScreen"
MEDIA_HOST = "content.urbancompany.com"
GLASS_VOLUMES = (250, 300, 350, 400)
BOTTLE_VOLUMES = (500, 700, 750, 1000)
PRODUCT_TYPES = {
    "SMART_LOCK_GEN3": "lock",
    GEN4_LOCK: "lock",
    "RO_NATIVE_M2_UC": "ro",
}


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
        self._lock_users: dict[str, str] = {}

    def _post(self, path: str, payload: dict) -> dict:
        headers = {
            "Accept": "application/json",
            "Accept-Language": "en-IN",
            "User-Agent": "okhttp/4.12.0",
            "X-device-id": self.device_id,
            "X-device-os": "android",
            "X-version-name": "7.6.98",
            "X-version-code": "737",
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
        if phone.startswith("+91") and len(phone) == 13:
            isd_code, phone_wo_isd, country_id = "+91", phone[3:], "IND"
        elif phone.startswith("+"):
            isd_code, phone_wo_isd, country_id = phone[:-10], phone[-10:], "IND"
        elif len(phone) == 12 and phone.startswith("91"):
            isd_code, phone_wo_isd, country_id = "+91", phone[2:], "IND"
        else:
            isd_code, phone_wo_isd, country_id = "+91", phone, "IND"
        return {
            "phone": {
                "isd_code": isd_code,
                "phone_wo_isd": phone_wo_isd,
            },
            "country_id": country_id,
            "device_id": self.device_id,
            "version_name": "7.6.98",
            "version_code": "737",
            "device_os": "android",
            "device_type": "mobile",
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
        if not data and isinstance(result.get("success"), dict):
            data = result["success"].get("data") or {}
        token = (
            data.get("token")
            or data.get("access_token")
            or result.get("token")
            or (data.get("user") or {}).get("token")
        )
        if not isinstance(token, str) or not token:
            _LOGGER.warning("Urban Company login response keys: %s / data keys: %s", list(result.keys()), list(data.keys()) if isinstance(data, dict) else type(data).__name__)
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
        # A notice replaces the whole screen, so its absent readings are not real.
        if "message_id" in store and set(store) <= {"header_id", "message_id"}:
            raise UrbanCompanyError("Urban Company showed a notice instead of appliance data")
        return store

    def discover(self) -> list[Appliance]:
        """List supported appliances associated with the authenticated session."""
        if not self.auth_token:
            raise UrbanCompanyAuthError("Sign in before discovering appliances")

        result = self._post("/v2/growth/appliances/getHomeScreen", {})
        data = self._data_store(result)
        # Some device cards omit the account ID; the screen's own event carries it.
        event = result["success"]["data"].get("event") or {}
        customer_id = (event.get("load") or {}).get("customer_id")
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
            account_id = params.get("userId") or params.get("customerId") or customer_id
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

    def _gen4_screen(self, device: Appliance, flow: str, name: str, **fields) -> dict:
        """Get a screen from the gateway that serves newer locks."""
        if device.model != GEN4_LOCK:
            raise ValueError("This reading requires a Native Lock Ultra")
        return self._data_store(self._post(GEN4_LOCK_SCREEN, {
            "applianceId": device.id,
            "applianceType": device.model,
            "flowType": flow,
            "screenName": name,
            **fields,
        }))

    def _gen4_details(self, device: Appliance) -> dict:
        data = self._gen4_screen(device, "device_details", "device_details")
        if user_id := gen4_lock_user(data):
            self._lock_users[device.id] = user_id
        return data

    def lock_alerts(self, device: Appliance) -> list[dict]:
        """Return a Lock Ultra's recent security alerts, newest first."""
        alerts = gen4_lock_alerts(
            self._gen4_screen(device, "alerts", "alert_history_page", deviceType="LOCK"),
        )
        return [{**alert, "image": media_url(alert["image"])} for alert in alerts]

    def lock_settings(self, device: Appliance) -> dict:
        """Return a Lock Ultra's settings and members, omitting unavailable screens."""
        result = {}
        for flow, name, parse in GEN4_SETTINGS:
            try:
                result.update(parse(self._gen4_screen(device, flow, name, deviceType="LOCK")))
            except UrbanCompanyAuthError:
                raise
            except UrbanCompanyError as err:
                _LOGGER.debug("Lock screen %s unavailable: %s", name, err)
        try:
            members = gen4_lock_members(
                self._gen4_screen(device, "user_management", "users_list_page"),
            )
        except UrbanCompanyAuthError:
            raise
        except UrbanCompanyError as err:
            _LOGGER.debug("Lock members unavailable: %s", err)
            return result
        for member in members:
            user_id = member.pop("id")
            try:
                member["unlock_methods"] = gen4_unlock_methods(self._gen4_screen(
                    device, "user_management", "unlock_methods_page", lockUserId=user_id,
                ))
            except UrbanCompanyAuthError:
                raise
            except UrbanCompanyError as err:
                _LOGGER.debug("Lock member access unavailable: %s", err)
        result["members"] = members
        return result

    def lock_history(self, device: Appliance, *, doorbell_only: bool = False) -> list[dict]:
        """Return recent lock activity, optionally restricted to doorbell presses."""
        if device.kind != "lock":
            raise ValueError("Lock history requires a Native lock")
        if device.model == GEN4_LOCK:
            if device.id not in self._lock_users:
                self._gen4_details(device)
            user_id = self._lock_users.get(device.id)
            if not user_id:
                raise UrbanCompanyError("Missing Urban Company lock member")
            history = [
                {**event, "image": media_url(event["image"])}
                for event in gen4_lock_history(self._gen4_screen(
                    device, "alerts", "unlock_history", deviceType="LOCK", lockUserId=user_id,
                ))
            ]
            return [event for event in history if event["is_ring"] or not doorbell_only]
        data = self._screen(
            device, "unlock_logs_page", "alerts", unlockLogsEnumIndex=int(doorbell_only),
        )
        return lock_history(data)

    def lock_state(self, device: Appliance) -> dict:
        """Get current lock diagnostics, recent entry activity and doorbell events."""
        if device.kind != "lock":
            raise ValueError("Lock status requires a Native lock")
        if device.model == GEN4_LOCK:
            data = self._gen4_details(device)
            history = gen4_lock_history(data)
            state = gen4_lock_summary(data, history)
            state["recent_activity"] = history
            rings = history
        else:
            data = self._screen(
                device, "device_details", "details",
                userId=device.account_id, customerId=device.account_id,
            )
            state = lock_summary(data, self.lock_history(device))
            rings = self.lock_history(device, doorbell_only=True)
        state["doorbell_events"] = [
            {**event, "image": media_url(event["image"])}
            for event in rings
            if event["is_ring"] and event["id"] and event["occurred_at"] is not None
        ]
        state["doorbell_events"].sort(
            key=lambda event: (event["occurred_at"], event["id"]), reverse=True,
        )
        return state

    def _command(self, device: Appliance, path: str, payload: dict) -> dict:
        """Send a Lock Ultra command and require the server to accept it."""
        if device.model != GEN4_LOCK:
            raise ValueError("This control requires a Native Lock Ultra")
        result = self._post(LOCK_API + path, {"applianceId": device.id, **payload})
        success = result.get("success")
        data = success.get("data") if isinstance(success, dict) else None
        if not isinstance(data, dict) or data.get("success") is False:
            raise UrbanCompanyError("The lock did not accept the change")
        return data

    def _confirm(self, device: Appliance, path: str, payload: dict) -> None:
        """Wait for the lock itself to report that a change was applied."""
        for attempt in range(15):
            if attempt:
                time.sleep(0.7)
            if self._command(device, path, payload).get("isCompleted") is True:
                return
        raise UrbanCompanyError("The lock did not confirm the change. Check that it is online")

    def set_lock_volume(self, device: Appliance, percent: float) -> None:
        """Set the nearest supported volume. Zero mutes the lock."""
        if not 0 <= percent <= 100:
            raise ValueError("Volume must be between 0 and 100")
        nearest = min((0, *LOCK_VOLUMES), key=lambda level: abs(level - percent))
        if nearest == 0:
            self.set_lock_muted(device, True)
        else:
            self._update_volume(device, LOCK_VOLUMES[nearest], False)

    def set_lock_muted(self, device: Appliance, muted: bool) -> None:
        """Mute or unmute the lock while keeping its volume level."""
        current = gen4_volume(
            self._gen4_screen(device, "settings", "lock_volume_settings_page", deviceType="LOCK"),
        )["volume"]
        if not current:
            raise UrbanCompanyError("The current lock volume is unavailable")
        self._update_volume(device, current.upper(), muted)

    def _update_volume(self, device: Appliance, level: str, muted: bool) -> None:
        self._command(device, "lockPreferences/updateLockVolume", {"volumeLevel": level, "muteActive": muted})
        self._confirm(device, "lockPreferences/getLockVolumeUpdateCompletionStatus", {
            "expectedVolumeLevel": level, "expectedMuteActive": muted,
        })

    def set_motion_sensitivity(self, device: Appliance, level: str) -> None:
        """Set the motion detection range to Low, Medium or High."""
        if level not in MOTION_LEVELS:
            raise ValueError("Choose Low, Medium or High")
        value = level.upper()
        self._command(device, "lockPreferences/updateMotionDetectionSensitivity", {"sensitivity": value})
        self._confirm(
            device, "lockPreferences/getMotionSensitivityUpdateCompletionStatus", {"expectedSensitivity": value},
        )

    def set_child_lock(self, device: Appliance, enabled: bool) -> None:
        """Turn the child lock on or off."""
        payload = {"childLockStatus": "ENABLED" if enabled else "DISABLED"}
        self._command(device, "lockPreferences/updatePreferencesByApplianceId", payload)
        self._confirm(device, "lockPreferences/getChildLockUpdateCompletionStatus", payload)

    def set_greetings(self, device: Appliance, enabled: bool) -> None:
        """Turn personalised greetings on or off."""
        self._command(device, "lockPreferences/updatePreferencesByApplianceId", {"greetingsEnabled": enabled})

    def set_high_security(self, device: Appliance, enabled: bool) -> None:
        """Turn high security mode on, with its saved hours, or off."""
        mode: dict = {"isActive": enabled}
        if enabled:
            mode["schedules"] = gen4_high_security_schedules(self._gen4_screen(
                device, "settings", "high_security_settings_page", deviceType="LOCK",
            )) or [ALL_DAY]
        self._command(device, "lockPreferences/updateHighSecurityPreference", {"highSecurityMode": mode})

    def _lock_user(self, device: Appliance) -> str:
        if device.id not in self._lock_users:
            self._gen4_details(device)
        if user_id := self._lock_users.get(device.id):
            return user_id
        raise UrbanCompanyError("Missing Urban Company lock member")

    def set_lurker_alarm(self, device: Appliance, enabled: bool) -> None:
        """Turn the alarm for people waiting outside on or off."""
        self._command(device, "userManagement/updateUserNotificationPreferences", {
            "lockUserId": self._lock_user(device), "lurkerEnabled": enabled,
        })

    def set_entry_notifications(self, device: Appliance, enabled: bool) -> None:
        """Turn entry notifications on or off for every other member."""
        own_id = self._lock_user(device)
        members = gen4_lock_members(self._gen4_screen(device, "user_management", "users_list_page"))
        others = [member["id"] for member in members if member["id"] != own_id]
        if not others:
            raise UrbanCompanyError("The lock has no other members")
        self._command(device, "userManagement/updateUserNotificationPreferences", {
            "subscribeUsers": [{"lockUserId": user_id, "isSubscribed": enabled} for user_id in others],
        })

    def set_do_not_disturb(self, device: Appliance, enabled: bool) -> None:
        """Add or remove an always-on schedule, leaving other schedules alone."""
        schedules = gen4_dnd_schedules(self._gen4_screen(
            device, "user_management", "dnd_schedule_list_page", deviceType="LOCK",
        ))["dnd_schedules"]
        always = [schedule for schedule in schedules if schedule["always"]]
        if enabled and any(schedule["enabled"] for schedule in always):
            return
        for schedule in always:
            self._command(device, "userManagement/deleteDndSchedule", {"scheduleId": schedule["id"]})
        if enabled:
            self._command(device, "userManagement/addDndSchedule", {"schedule": {"validDays": WEEK, **ALL_DAY}})

    def unlock(self, device: Appliance) -> None:
        """Unlock the door and wait for the lock to report success."""
        request = gen4_unlock_request(self._gen4_details(device))
        if request is None:
            raise UrbanCompanyError("The lock is not offering remote unlock")
        activity_id = self._command(device, "lockActivity/remoteUnlock", request).get("lockActivityId")
        if not activity_id:
            raise UrbanCompanyError("The lock did not accept the unlock request")
        for _ in range(12):
            status = self._command(
                device, "lockActivity/getRemoteUnlockStatus", {"lockActivityId": activity_id},
            ).get("status")
            if status == "SUCCESS":
                return
            if status in ("FAILURE", "EXPIRED", "REJECTED"):
                raise UrbanCompanyError("The lock could not be unlocked")
            time.sleep(1)
        raise UrbanCompanyError("The lock did not confirm the unlock request")

    def create_visitor_code(self, device: Appliance, name: str, day: str, start: str, end: str) -> dict:
        """Create a one-day code and return it. Dates are YYYY-MM-DD and times HH:MM.

        ``confirmed`` is false if the lock has not yet reported storing the code.
        """
        if not name.strip():
            raise ValueError("Enter a visitor name")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError("Use the date format YYYY-MM-DD")
        if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value) for value in (start, end)) or start >= end:
            raise ValueError("Use HH:MM times with the start before the end")
        form = self._gen4_screen(device, "visitor_code", "create_visitor_code_page", deviceType="LOCK")
        secret = form.get("helperDataStore", {}).get("inputValues", {}).get("password")
        code = next((
            re.sub(r"\D", "", label) for label in texts(form.get("password_card"))
            if re.fullmatch(r"[\d ]{4,12}", label.strip())
        ), None)
        if not secret or not code:
            raise UrbanCompanyError("Urban Company did not offer a visitor code")
        created = self._command(device, "visitorCode/create", {
            "password": secret, "userName": name.strip(), "accessDate": day,
            "schedule": {"startTime": start, "endTime": end},
        })
        code_id = created.get("visitorCodeId")
        if not code_id:
            raise UrbanCompanyError("Urban Company did not create the visitor code")
        try:
            self._confirm_visitor_code(device, code_id, "ADDITION")
            confirmed = True
        except UrbanCompanyAuthError:
            raise
        except UrbanCompanyError:
            confirmed = False
        return {"id": code_id, "code": code, "confirmed": confirmed}

    def _confirm_visitor_code(self, device: Appliance, code_id: str, action: str) -> None:
        self._confirm(
            device, "visitorCode/isActionCompleted", {"visitorCodeId": code_id, "actionType": action},
        )

    def delete_visitor_code(self, device: Appliance, code_id: str) -> None:
        """Delete a visitor code and wait for the lock to remove it."""
        # A deletion sent while the lock is still storing the code never completes.
        self._confirm_visitor_code(device, code_id, "ADDITION")
        self._command(device, "visitorCode/initiateDeletion", {"visitorCodeId": code_id})
        self._confirm_visitor_code(device, code_id, "DELETION")

    def live_updates(self, device: Appliance) -> dict | None:
        """Return this account's connection details for the lock's live topic."""
        config = self._post("/v2/growth/appConfig/getV2", {"device_id": self.device_id})
        details = next(find_dicts(config, "socket_connection_details"), {}).get("socket_connection_details")
        screen = self._post(GEN4_LOCK_SCREEN, {
            "applianceId": device.id, "applianceType": device.model,
            "flowType": "device_details", "screenName": "device_details",
        })
        topics = [
            item["topicId"] for item in find_dicts(screen, "topicId")
            if item["topicId"] == f"LOCK_STATE_CHANGED/{device.id}"
        ]
        if not isinstance(details, dict) or not topics:
            return None
        url = urlsplit(str(details.get("url")))
        host = url.hostname or ""
        if url.scheme != "wss" or not host.endswith(".urbancompany.com") or not details.get("userId"):
            return None
        return {
            "host": host, "port": url.port or 443, "path": url.path or "/mqtt",
            "user_id": details["userId"], "role": details.get("role") or "customer", "topic": topics[0],
        }

    def visitor_clip_url(self, device: Appliance, activity_id: str) -> str | None:
        """Return a short-lived private video URL for an activity on this lock."""
        if device.kind != "lock":
            raise ValueError("Visitor clips require a Native lock")
        if device.model == GEN4_LOCK:
            raise ValueError("Native Lock Ultra records visitor photos, not clips")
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

    def purifier_state(self, device: Appliance) -> dict:
        """Get Native M2 telemetry, diagnostics and current dispensing presets."""
        if device.kind != "ro":
            raise ValueError("Purifier status requires a Native RO purifier")
        data = self._screen(
            device, "device_details", "details", customerId=device.account_id,
            userId=device.account_id,
        )
        state = purifier_details(data)
        for read in (self._purifier_diagnostics, self._purifier_presets):
            try:
                state.update(read(device))
            except UrbanCompanyAuthError:
                raise
            except UrbanCompanyError as err:
                _LOGGER.debug("Additional purifier data unavailable: %s", err)
        return state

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

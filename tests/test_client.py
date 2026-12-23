"""Focused tests for the Native account and appliance contracts."""

import unittest
from unittest.mock import Mock, patch

from urbancompany_native import Appliance, UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError
from urbancompany_native.client import media_url
from urbancompany_native.parsing import lock_history, lock_summary, purifier_details, remote_unlock_params


def widget(text=None):
    return {"data": {"text": text} if text is not None else {}}


def activity(title, activity_id=None, image=None):
    return {"items": [{"data": {
        "adsTextStack": {"items": [widget(title), widget("7:40 PM • Today")]},
        "mediaContent": {"props": {"image": {"remoteSrcExternal": {"url": image}}}},
        "tapAction": {"data": {"params": {"lockActivityId": activity_id}}},
    }}]}


def store(data):
    return {"success": {"data": {"dataStore": data}}}


class ClientTests(unittest.TestCase):
    def test_discovery_scopes_devices_to_account_fields(self):
        cards = []
        for model, key in (("SMART_LOCK_GEN3", "userId"), ("RO_NATIVE_M2_UC", "customerId")):
            cards.append({"data": {"items": [{"data": {
                "tapAction": {"data": {"params": {
                    key: "test-account", "applianceId": f"{model}-test", "applianceType": model,
                }}},
                "text": model,
            }}]}})
        cards.append({"data": {"items": [{"data": {
            "tapAction": {"data": {"params": {
                "userId": "test-account", "applianceId": "other-test", "applianceType": "OTHER",
            }}},
        }}]}})
        client = UrbanCompanyClient("test-session")
        self.assertEqual(len(client.device_id), 16)
        with patch.object(client, "_post", return_value=store({"deviceCardID": {"items": cards}})):
            devices = client.discover()
        self.assertEqual([d.kind for d in devices], ["lock", "ro"])
        self.assertTrue(all(d.account_id == "test-account" for d in devices))

    def test_otp_request_and_login_do_not_use_a_shared_key(self):
        client = UrbanCompanyClient()
        reply = Mock(status_code=200)
        reply.json.side_effect = [{"success": True}, {"data": {"user": {"token": "test-session"}}}]
        with patch("urbancompany_native.client.requests.post", return_value=reply) as post:
            client.request_otp("+91 00000 00000")
            token = client.login_with_otp("+91 00000 00000", "012345")
        self.assertEqual(token, "test-session")
        for call in post.call_args_list:
            self.assertEqual(call.kwargs["json"]["device_id"], client.device_id)
            self.assertNotIn("X-client-key", call.kwargs["headers"])
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_rejected_session_errors_do_not_include_response_body(self):
        client = UrbanCompanyClient("test-session")
        response = Mock(status_code=401, text="do not repeat this response")
        with patch("urbancompany_native.client.requests.post", return_value=response):
            with self.assertRaisesRegex(UrbanCompanyAuthError, "^Urban Company rejected the account session$"):
                client.discover()

    def test_envelope_error_does_not_pass_as_success(self):
        client = UrbanCompanyClient("test-session")
        response = Mock(status_code=200)
        response.json.return_value = {"error": {"message": "private details"}}
        with patch("urbancompany_native.client.requests.post", return_value=response):
            with self.assertRaisesRegex(UrbanCompanyError, "^Urban Company rejected the request$"):
                client.discover()

    def test_media_is_restricted_to_the_signed_cdn(self):
        valid = "https://content.urbancompany.com/example.jpg?signature=test"
        self.assertEqual(media_url(valid), valid)
        for value in (
            "http://content.urbancompany.com/example.jpg",
            "https://content.urbancompany.com.example.invalid/example.jpg",
            "https://content.urbancompany.com@127.0.0.1/example.jpg",
        ):
            self.assertIsNone(media_url(value))

    def test_preset_rejects_an_unsupported_volume_before_contacting_cloud(self):
        client = UrbanCompanyClient("test-session")
        purifier = Appliance("test-ro", "RO_NATIVE_M2_UC", "ro", "Purifier", "test-account")
        with patch.object(client, "_post") as post:
            with self.assertRaises(ValueError):
                client.set_purifier_preset(purifier, "glass", 3500)
        post.assert_not_called()

    def test_unlock_door_rejects_non_lock_devices_and_malformed_ids(self):
        client = UrbanCompanyClient("test-session")
        lock = Appliance("test-lock", "SMART_LOCK_GEN3", "lock", "Lock", "test-account")
        purifier = Appliance("test-ro", "RO_NATIVE_M2_UC", "ro", "Purifier", "test-account")
        with patch.object(client, "_post") as post:
            with self.assertRaises(ValueError):
                client.unlock_door(purifier, "a" * 24)
            with self.assertRaises(ValueError):
                client.unlock_door(lock, "not-a-valid-activity-id")
        post.assert_not_called()

    def test_unlock_door_sends_the_live_buttons_params_and_app_identity(self):
        client = UrbanCompanyClient("test-session")
        lock = Appliance("test-lock", "SMART_LOCK_GEN3", "lock", "Lock", "test-account")
        activity_id = "a" * 24
        screen = store({"unlockActions": {"items": [{"data": {"ctas": [
            {"onButtonPress": {"data": {"unlockRequestParams": {"unlock": 0, "lockActivityId": activity_id}}}},
            {"onButtonPress": {"data": {"unlockRequestParams": {
                "unlock": 1, "lockActivityId": activity_id, "udid": "test-udid",
            }}}},
        ]}}]}})
        unlocked = {"success": {"data": {"success": True}}}
        with patch.object(client, "_post", side_effect=[screen, unlocked]) as post:
            client.unlock_door(lock, activity_id)
        sent = post.call_args_list[1].args[1]
        self.assertEqual(sent["udid"], "test-udid")
        self.assertEqual(sent["unlock"], 1)
        self.assertEqual(sent["device_id"], client.device_id)

    def test_unlock_door_raises_once_the_request_window_has_expired(self):
        client = UrbanCompanyClient("test-session")
        lock = Appliance("test-lock", "SMART_LOCK_GEN3", "lock", "Lock", "test-account")
        with patch.object(client, "_post", return_value=store({"unlockActions": {}})):
            with self.assertRaisesRegex(UrbanCompanyError, "expired"):
                client.unlock_door(lock, "a" * 24)


class ParsingTests(unittest.TestCase):
    def test_doorbells_use_activity_ids_and_keep_server_index_order(self):
        stamp = 1796570000
        first = f"{stamp:08x}{'0' * 15}1"
        second = f"{stamp + 7:08x}{'0' * 15}2"
        result = lock_history({
            "activity_1_0_2": activity("Door Bell Rung", first),
            "activity_divider_1_0_1": activity("Doorbell divider"),
            "activity_1_0_0": activity(
                "Doorbell Rung", second,
                f"https://content.urbancompany.com/camera_{(stamp + 7)*1000 + 240}_thumb.jpg",
            ),
        })
        self.assertEqual([row["id"] for row in result], [second, first])
        self.assertEqual([row["occurred_at"] for row in result], [stamp + 7.24, stamp])
        self.assertTrue(all(row["is_ring"] for row in result))

    def test_recorded_doorbell_unlock_precedes_an_older_fingerprint_entry(self):
        history = [
            {"title": "Door bell rung", "detail": "8:25 PM", "is_ring": True},
            {"title": "Door bell rung", "detail": "8:24 PM • Unlocked by Test Member", "is_ring": True},
            {"title": "Unlocked by Another Member", "detail": "Yesterday • Via Fingerprint", "is_ring": False},
        ]
        result = lock_summary({}, history)
        self.assertEqual(result["last_unlocked_by"], "Test Member")
        self.assertEqual(result["last_unlock_time"], "8:24 PM")
        self.assertEqual(result["last_unlock_method"], "Doorbell")

    def test_time_of_day_text_alone_has_no_absolute_event_time(self):
        result = lock_history({"activity_1_0_0": activity("Doorbell Rung")})
        self.assertIsNone(result[0]["id"])
        self.assertIsNone(result[0]["occurred_at"])

    def test_remote_unlock_params_prefers_the_unlock_button_and_handles_expiry(self):
        ignore_params = {"unlock": 0, "remoteUnlockActionType": "remote_unlock_rejected"}
        unlock_params = {"unlock": 1, "remoteUnlockActionType": "remote_unlock_accepted", "udid": "test-udid"}
        active = {"unlockActions": {"items": [{"data": {"ctas": [
            {"onButtonPress": {"data": {"unlockRequestParams": ignore_params}}},
            {"onButtonPress": {"data": {"unlockRequestParams": unlock_params}}},
        ]}}]}}
        self.assertEqual(remote_unlock_params(active), unlock_params)
        self.assertIsNone(remote_unlock_params({"unlockActions": {}}))

    def test_purifier_grid_preserves_label_positions_and_zero(self):
        def group(*items):
            return {"data": {"items": list(items)}}

        data = purifier_details({"applianceDetailsGrid": {"items": [
            {"items": [{}, group(widget(), widget("Healthy"), widget("12 months"))]},
            {"items": [{}, group(widget(), widget("4.5 ltr."), widget("Today"))]},
            {"items": [{}, {}, group(widget("0 L"), widget("Today"))]},
        ]}})
        self.assertEqual(data["filter_health"], "Healthy")
        self.assertEqual(data["filter_life_percentage"], 50)
        self.assertEqual(data["water_tank_liters"], 4.5)
        self.assertEqual(data["water_tank_percentage"], 56.2)
        self.assertEqual(data["daily_usage_liters"], 0)
        self.assertNotIn("output_tds", data)


if __name__ == "__main__":
    unittest.main()

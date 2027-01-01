"""Focused tests for the Native account and appliance contracts."""

import unittest
from unittest.mock import Mock, patch

from urbancompany_native import Appliance, UrbanCompanyAuthError, UrbanCompanyClient, UrbanCompanyError
from urbancompany_native.client import media_url
from urbancompany_native.parsing import lock_history, lock_summary, purifier_details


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
        for model, key in (
            ("SMART_LOCK_GEN3", "userId"),
            ("SMART_LOCK_GEN4_ULTRA", "userId"),
            ("RO_NATIVE_M2_UC", "customerId"),
        ):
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
        self.assertEqual([d.kind for d in devices], ["lock", "lock", "ro"])
        self.assertTrue(all(d.account_id == "test-account" for d in devices))

    def test_discovery_uses_the_screen_account_when_a_card_omits_it(self):
        home = store({"deviceCardID": {"items": [{"data": {"items": [{"data": {
            "tapAction": {"data": {"params": {
                "applianceId": "ultra-test", "applianceType": "SMART_LOCK_GEN4_ULTRA",
            }}},
        }}]}}]}})
        client = UrbanCompanyClient("test-session")
        with patch.object(client, "_post", return_value=home):
            self.assertEqual(client.discover(), [])
            home["success"]["data"]["event"] = {"load": {"customer_id": "test-account"}}
            devices = client.discover()
        self.assertEqual([(d.id, d.account_id) for d in devices], [("ultra-test", "test-account")])

    def test_notice_screen_is_an_error_instead_of_empty_readings(self):
        client = UrbanCompanyClient("test-session")
        notice = store({"header_id": {}, "message_id": {"textStackItems": [widget("Notice")]}})
        for model in ("SMART_LOCK_GEN3", "SMART_LOCK_GEN4_ULTRA"):
            lock = Appliance("lock-test", model, "lock", "Lock", "test-account")
            with self.subTest(model), patch.object(client, "_post", return_value=notice):
                with self.assertRaises(UrbanCompanyError):
                    client.lock_state(lock)

    def test_gen4_lock_reads_the_gateway_details_screen(self):
        def row(label, value, detail, **params):
            return {"textStack": {"items": [
                {"data": {"labelText": label, "valueText": value}}, widget(detail),
            ]}, "media": {
                "media": {"props": {"remoteSrcExternal": {"url": "https://content.urbancompany.com/a.jpg"}}},
                "tapAction": {"data": {"nextPageConfigs": {"initData": params}}},
            }}

        def tile(screen, **params):
            return {"tapAction": {"data": {"initData": {"screenName": screen, **params}}}}

        screen = store({
            "header": {"items": [{"data": {"textStack": {"items": [{"data": {"tags": [
                {"text": " Online "}, {"content": {"textValue": " 88%"}},
            ]}}]}}}]},
            "battery_alert_card": {"widgetState": "hidden"},
            "members_card": {"items": [
                tile("user_profile_page", lockUserId="a"), tile("user_profile_page", lockUserId="b"),
                tile("user_addition_page"),
            ]},
            "unlock_history_preview_card": {"items": [
                row("Fingerprint unlock", "8:25 PM", "by Test Member"),
                row(
                    "Lock bell rung", "8:20 PM", "Unlocked by Other Member", lockActivityId="ring-1",
                    triggeredAt="Sun Jun 15 2025 15:06:40 GMT+0000 (Coordinated Universal Time)",
                ),
            ]},
        })
        client = UrbanCompanyClient("test-session")
        lock = Appliance("lock-test", "SMART_LOCK_GEN4_ULTRA", "lock", "Lock", "test-account")
        with patch.object(client, "_post", return_value=screen) as post:
            state = client.lock_state(lock)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "/v2/appliance-gateway/presentation/lock/getScreen")
        self.assertEqual(state["battery"], 88)
        self.assertFalse(state["battery_warning"])
        self.assertEqual(state["members_count"], 2)
        self.assertEqual(state["last_unlocked_by"], "Test Member")
        self.assertEqual(state["last_unlock_method"], "Fingerprint")
        self.assertEqual(state["last_unlock_time"], "8:25 PM")
        self.assertEqual([e["id"] for e in state["doorbell_events"]], ["ring-1"])
        self.assertEqual(state["doorbell_events"][0]["occurred_at"], 1750000000)

    def test_gen4_status_settings_alerts_and_history(self):
        def item(*labels, **data):
            return {"data": {"textStack": {"items": [widget(label) for label in labels]}, **data}}

        def toggle(value):
            return {"props": {"toggleState": value}}

        alert_id = "65000000" + "0" * 16
        photo = {"remoteSrcExternal": {"url": "https://content.urbancompany.com/a.jpg"}}
        screens = {
            "device_details": {
                "header": widget(" Offline "),
                "appliance_details_card": {"items": [widget("Lock"), widget("Door is opened")]},
                "appliance_settings_card": {"items": [
                    {"items": [toggle(True), widget("Child lock")]},
                    {"items": [widget("On"), widget("High-security")]},
                    {"items": [widget("Off"), widget("Do not disturb")]},
                ]},
                "device_access_request_single_card": {"widgetState": "visible"},
                "setup_card": {"widgetState": "visible", "x": {"screenName": "doorbell_pairing_page"}},
                "link": {"screenName": "unlock_history", "lockUserId": "me"},
            },
            "unlock_history": {
                "timeline_section_a_header": widget("Yesterday"),
                "timeline_section_a_timeline": {"items": [{"textStack": {"items": [
                    {"data": {"labelText": "Face unlock", "valueText": "   9:00 AM"}},
                    {"data": {"textValue": "by { `Test Member` <textType:small-ul;colorToken:grey-60/> }"}},
                ]}}]},
            },
            "alert_history_page": {"alertHistoryCard_10": {"items": [
                item("CRITICAL", "Intruder Alert", "9:00 AM", media=photo, tap={"lockAlertId": alert_id}),
            ]}},
            "wifi_details_bottomsheet": {"bottomSheetCard": [
                widget("{ `Wi-Fi: ` <textType:body-reg/> }Home"),
                widget("{ `Network strength: ` <textType:body-reg/> }Medium"),
            ]},
            "lock_volume_settings_page": {
                "helperDataStore": {"apiRequestParams": {"volumeLevel": "HIGH", "muteActive": False}},
            },
            "motion_detection_sensitivity_page": {"sensitivityOptionsCard": {"items": [
                item("High sensitivity", rightItem={"props": {"isSelected": True}}),
                item("Medium", rightItem={"props": {"isSelected": False}}),
            ]}},
            "visitor_code_list_page": {"visitor_code_list_empty_state_card": {"widgetState": "visible"}},
            "users_list_page": {"usersListCard": {"items": [
                item("A", "App access", rightItem=widget("PERMANENT"), tap={"lockUserId": "a"}),
                item("B", rightItem=widget("PERMANENT"), tap={"lockUserId": "b"}),
            ]}},
        }

        def post(_path, payload):
            name = payload["screenName"]
            if name == "unlock_methods_page" and payload["lockUserId"] == "a":
                return store({"unlockMethodsCard": {"items": [item("Face", "2 added"), item("PIN")]}})
            if name not in screens:
                raise UrbanCompanyError("Unavailable")
            return store(screens[name])

        client = UrbanCompanyClient("test-session")
        lock = Appliance("lock-test", "SMART_LOCK_GEN4_ULTRA", "lock", "Lock", "test-account")
        with patch.object(client, "_post", side_effect=post):
            state = client.lock_state(lock)
            history = client.lock_history(lock)
            alerts = client.lock_alerts(lock)
            settings = client.lock_settings(lock)
        for key, expected in {
            "online": False, "door_open": True, "child_lock": True, "high_security": True,
            "do_not_disturb": False, "access_request": True, "home_doorbell": False,
        }.items():
            self.assertIs(state[key], expected, key)
        self.assertEqual((history[0]["day"], history[0]["detail"]), ("Yesterday", "9:00 AM • by Test Member"))
        self.assertEqual(
            (alerts[0]["title"], alerts[0]["severity"], alerts[0]["occurred_at"], alerts[0]["image"]),
            ("Intruder Alert", "critical", 0x65000000, "https://content.urbancompany.com/a.jpg"),
        )
        self.assertEqual(settings, {
            "wifi_network": "Home", "wifi_signal": "Medium", "volume": "High", "muted": False,
            "motion_sensitivity": "High", "visitor_codes": [],
            "members": [
                {"name": "A", "membership": "permanent", "app_access": True, "unlock_methods": {"face": 2, "pin": 0}},
                {"name": "B", "membership": "permanent", "app_access": False},
            ],
        })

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
            self.assertEqual(
                call.kwargs["json"]["phone"],
                {"isd_code": "+91", "phone_wo_isd": "0000000000"},
            )
            self.assertEqual(call.kwargs["json"]["country_id"], "IND")
            self.assertEqual(call.kwargs["json"]["device_type"], "mobile")
            self.assertEqual(call.kwargs["headers"]["X-device-os"], "android")
            self.assertEqual(call.kwargs["headers"]["X-version-name"], "7.6.98")
            self.assertEqual(call.kwargs["headers"]["X-version-code"], "737")
            self.assertNotIn("X-client-key", call.kwargs["headers"])
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_login_accepts_token_in_success_data_envelope(self):
        client = UrbanCompanyClient()
        reply = Mock(status_code=200)
        reply.json.return_value = {"success": {"data": {"access_token": "env-session"}}}
        with patch("urbancompany_native.client.requests.post", return_value=reply):
            token = client.login_with_otp("0000000000", "012345")
        self.assertEqual(token, "env-session")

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


class LockControlTests(unittest.TestCase):
    def setUp(self):
        self.client = UrbanCompanyClient("test-session")
        self.lock = Appliance("lock-test", "SMART_LOCK_GEN4_ULTRA", "lock", "Lock", "test-account")
        self.sent = []
        self.screens = {}
        self.replies = {}
        sleep = patch("urbancompany_native.client.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        post = patch.object(self.client, "_post", side_effect=self.post)
        post.start()
        self.addCleanup(post.stop)

    def post(self, path, payload):
        if path.endswith("/getScreen"):
            return store(self.screens[payload["screenName"]])
        name = path.rsplit("/", 1)[1]
        self.sent.append((name, payload))
        reply = {"isCompleted": True} if name.endswith("CompletionStatus") else {"success": True}
        return {"isError": False, "success": {"data": self.replies.get(name, reply)}}

    def test_volume_snaps_to_the_nearest_level(self):
        for percent, level in ((30, "LOW"), (60, "MEDIUM"), (90, "HIGH")):
            self.sent.clear()
            self.client.set_lock_volume(self.lock, percent)
            self.assertEqual(self.sent[0], (
                "updateLockVolume", {"applianceId": "lock-test", "volumeLevel": level, "muteActive": False},
            ))
        with self.assertRaises(ValueError):
            self.client.set_lock_volume(self.lock, 101)

    def test_an_unconfirmed_change_is_an_error(self):
        self.replies["getChildLockUpdateCompletionStatus"] = {"isCompleted": False}
        with self.assertRaises(UrbanCompanyError):
            self.client.set_child_lock(self.lock, True)

    def test_controls_reject_other_locks_before_contacting_cloud(self):
        pro = Appliance("lock-test", "SMART_LOCK_GEN3", "lock", "Lock", "test-account")
        with self.assertRaises(ValueError):
            self.client.set_child_lock(pro, True)
        self.assertEqual(self.sent, [])

    def test_do_not_disturb_keeps_other_schedules(self):
        def schedule(schedule_id, hours, days):
            return {"data": {"items": [widget(hours), widget(days)]}, "params": {"scheduleId": schedule_id}}

        self.screens["dnd_schedule_list_page"] = {"scheduleListCard": {"items": [
            schedule("all", "12:00 AM - 11:59 PM", "Every Mon, Tue, Wed, Thu, Fri, Sat & Sun"),
            schedule("night", "10:00 PM - 11:00 PM", "Every Mon"),
        ]}}
        self.client.set_do_not_disturb(self.lock, False)
        self.assertEqual(self.sent, [
            ("deleteDndSchedule", {"applianceId": "lock-test", "scheduleId": "all"}),
        ])

    def test_door_open_wording_changes_with_time(self):
        for text, expected in (
            ("Door is locked", False), ("Door is open", True), ("Door's been open for 7 minutes", True),
        ):
            self.screens["device_details"] = {"appliance_details_card": {"items": [widget(text)]}}
            self.assertIs(self.client.lock_state(self.lock)["door_open"], expected)

    def test_visitor_code_deletion_waits_for_the_lock(self):
        self.replies["isActionCompleted"] = {"isCompleted": True}
        self.client.delete_visitor_code(self.lock, "code")
        self.assertEqual(
            [(name, payload.get("actionType")) for name, payload in self.sent],
            [("isActionCompleted", "ADDITION"), ("initiateDeletion", None), ("isActionCompleted", "DELETION")],
        )
        self.sent.clear()
        self.replies["isActionCompleted"] = {"isCompleted": False}
        with self.assertRaises(UrbanCompanyError):
            self.client.delete_visitor_code(self.lock, "code")
        self.assertNotIn("initiateDeletion", [name for name, _ in self.sent])

    def test_unlock_waits_for_success_and_reports_refusal(self):
        request = {"applianceId": "lock-test", "unlock": 1, "lockUserId": "me", "isOnDemandUnlock": True}
        self.screens["device_details"] = {"unlock_button_card": {"items": [{"data": request}]}}
        self.replies["remoteUnlock"] = {"success": True, "lockActivityId": "activity"}
        self.replies["getRemoteUnlockStatus"] = {"status": "SUCCESS"}
        self.client.unlock(self.lock)
        self.assertEqual(self.sent[0], ("remoteUnlock", request))
        self.replies["getRemoteUnlockStatus"] = {"status": "REJECTED"}
        with self.assertRaises(UrbanCompanyError):
            self.client.unlock(self.lock)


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

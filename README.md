# Urban Company Native for Home Assistant

An independent Home Assistant integration and Python client for Urban Company's Native smart locks and water purifiers. Use your Urban Company account to discover your devices, build doorbell automations and monitor your purifier.

## Supported features

| Device | Home Assistant | Python client |
| --- | --- | --- |
| Native Lock Pro | Individual doorbell events, latest visitor photo, battery level and warning, latest recorded entry and member count | Lock diagnostics, recent activity, doorbell history and short-lived visitor clip URLs |
| Native Lock Ultra (experimental) | Everything listed for Native Lock Pro, plus door and online status, door activity, security alerts with photos, members and their unlock methods, Wi-Fi details, controls for each lock setting, visitor codes and optional PIN-protected unlocking | `lock_state`, `lock_history`, `lock_alerts` and `lock_settings`. This lock records photos, not clips |
| Native M2 Pro | TDS readings when reported, tank level and volume, filter life, water use, diagnostics and dispensing presets | Purifier measurements, diagnostics and dispensing presets |

## What runs on your Home Assistant host

Home Assistant and the Python client connect directly to Urban Company's cloud. After account sign-in, the Home Assistant host polls for doorbell events, visitor photos, lock history and purifier readings even when the household phones are off. It can send alerts to the Home Assistant Companion app recipients you choose.

| Workflow | Connection |
| --- | --- |
| Lock monitoring and purifier support | Native device ↔ Urban Company cloud ↔ Home Assistant host |
| Doorbell alerts | Home Assistant host → selected Companion app recipients |
| Visitor unlock today | A person confirms **Unlock** in the signed-in Urban Company app → Urban Company cloud → lock |

The Android notification shortcut opens the Urban Company app on the recipient's phone. Home Assistant receives the bell event independently. Each family member's ability to unlock comes from their access to the lock in Urban Company.

## Install with HACS

1. In HACS, open **Custom repositories** and add `https://github.com/kisharora/urban-company-native-ha` as an **Integration**.
2. Download **Urban Company Native** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and select **Urban Company Native**.
4. Enter the phone number registered with Urban Company and the code you receive. The integration discovers the supported devices on the signed-in account.

The integration targets Home Assistant 2026.8.3 and newer. This preview was tested with an existing account session on two Native Lock Pro locks and a Native M2 Pro purifier. The phone-code flow has automated coverage. A first-time sign-in against the live service is still pending.

## Doorbell automations

Import the [doorbell notification blueprint](https://github.com/kisharora/urban-company-native-ha/blob/main/blueprints/automation/doorbell_notification.yaml) in **Settings → Automations & scenes → Blueprints → Import blueprint**. Create an automation for each lock and select its **Doorbell press** event entity. Enter a phone's `notify.mobile_app_…` action (as shown in **Tools → Actions**) or a Home Assistant notify group. Optionally select the lock's **Visitor camera** to attach the latest visitor photo.

For Android recipients who have signed in to Urban Company, enable **Open Urban Company button for Android**. The button launches the app. Open the active visitor request in the Urban Company notification and confirm **Unlock** there while the request is still available. For iOS, leave the Android option off and use the Urban Company notification to open the visitor request. Create separate automations or notify groups for Android and iOS if needed.

For a custom automation, use a state trigger on the lock's **Doorbell press** event entity and check that its `event_type` is `ring`. Each newly observed press has its own `activity_id` and `occurred_at` attributes. The **Doorbell** binary sensor shows recent activity. The event entity is the trigger to use for repeated presses.

## Native Lock Ultra updates

Door status, battery and the latest activities refresh every 10 seconds, full history and security alerts every 30 seconds, and settings and members every 10 minutes. Use the **Security alert** event entity to automate on new alerts. Its `title` attribute holds the alert name. The **Last activity**, **Last alert** and **Members** sensors list details in their attributes, which include members' names.

A live connection to Urban Company, signed in with your own session, reports the door opening between refreshes. If it is unavailable, the integration keeps polling.

## Native Lock Ultra controls

| Control | Entity |
| --- | --- |
| Child lock, high security mode, mute, lurker alarm, personalised greetings, member entry notifications | Switches |
| Do not disturb | Switch. Turning it on adds an all-day, every-day schedule and turning it off removes that schedule. Schedules made in the app are left alone |
| Volume | Slider from 0 to 100. The lock has four levels, so the value moves to the nearest of 0 (muted), 34, 67 and 100 |
| Motion sensitivity | Low, Medium or High |
| Unlock | Lock entity, off until you allow it |
| Visitor codes | `urbancompany.create_visitor_code` and `urbancompany.delete_visitor_code` actions |

To unlock from Home Assistant or manage visitor codes, open the integration's **Configure** dialog, turn on **Allow unlocking** and set a PIN of 4 to 8 digits. Five wrong PINs block further attempts for five minutes. Anyone who can use your Home Assistant and knows the PIN can open the door. The door locks itself, so there is no lock command.

`create_visitor_code` returns the code. Its `confirmed` value is false if the lock has not yet reported storing it. Urban Company can accept a deletion that the lock does not finish. The delete action reports an error in that case, so check the **Active visitor codes** sensor or the app.

## Remote unlock and device IDs

Urban Company's **Doorbell Connect** gives the signed-in app a time-limited visitor request. In a Native Lock Pro test, the official app opened the latch. A separate unlock attempt from a legacy Home Assistant client received `user_not_authorized` about 1.5 seconds after a fresh ring. A passive capture showed a connection to the same Urban Company host at the app tap. HTTPS kept the request and its authorization encrypted.

Home Assistant creates and stores its own client ID at sign-in. Use that ID with the integration's account login. A phone's device ID identifies its app installation. Urban Company decides which operations a signed-in session can perform.

The goal for [direct Home Assistant unlock](https://github.com/kisharora/urban-company-native-ha/issues/1) is for the host to authorize one active visitor request through a supported Urban Company interface, with phones serving as optional alert recipients. **Unlock from Home Assistant** and **Advance Unlock** for a later ring both depend on that authorization. Urban Company documents remote unlock, visitor PINs and lock member management in the official app. [Native Lock Pro documentation](https://www.urbancompany.com/native/smart-locks/pro)

If the built-in lock bell works but a separate home bell never creates a visitor request in the Urban Company app, have the installer verify the Doorbell Connect module, its wiring and its setup. Home Assistant receives the events Urban Company records.

## Python API

Install from GitHub in a Python 3.11 or newer environment.

```sh
python -m pip install "urbancompany-native @ git+https://github.com/kisharora/urban-company-native-ha.git@v0.1.1"
```

```python
from getpass import getpass

from urbancompany_native import UrbanCompanyClient

client = UrbanCompanyClient()
phone = input("Urban Company phone number: ")
client.request_otp(phone)
client.login_with_otp(phone, getpass("Sign-in code: "))

for device in client.discover():
    if device.kind == "lock":
        status = client.lock_state(device)
        print(device.name, status.get("battery"), "percent battery")
    elif device.kind == "ro":
        status = client.purifier_state(device)
        print(device.name, status.get("water_tank_liters"), "litres in the tank")
```

Call `lock_history(device, doorbell_only=True)` to read doorbell activity and `visitor_clip_url(device, activity_id)` to retrieve a short-lived clip URL. Treat that URL as private. Use `set_purifier_preset(device, "glass", 300)` to change a saved dispensing volume.

## Report an issue

Include your device model, Home Assistant version and the feature you tested. Remove credentials, phone numbers, activity IDs and signed media URLs from logs before posting them.

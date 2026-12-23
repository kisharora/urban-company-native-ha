# Urban Company Native for Home Assistant

An independent Home Assistant integration and Python client for Urban Company's Native smart locks and water purifiers. Use your Urban Company account to discover your devices, build doorbell automations and monitor your purifier.

## Supported features

| Device | Home Assistant | Python client |
| --- | --- | --- |
| Native Lock Pro | Individual doorbell events, latest visitor photo, battery level and warning, latest recorded entry and member count, remote unlock of a pending doorbell request | Lock diagnostics, recent activity, doorbell history, short-lived visitor clip URLs and remote unlock |
| Native M2 (`RO_NATIVE_M2`) | TDS readings, filter life and water use | Purifier measurements |
| Native M2 Pro (`RO_NATIVE_M2_UC`) | TDS readings when reported, tank level and volume, filter life, water use, diagnostics and dispensing presets | Purifier measurements, diagnostics and dispensing presets |

## What runs on your Home Assistant host

Home Assistant and the Python client connect directly to Urban Company's cloud. After account sign-in, the Home Assistant host polls for doorbell events, visitor photos, lock history and purifier readings even when the household phones are off. It can send alerts to the Home Assistant Companion app recipients you choose.

| Workflow | Connection |
| --- | --- |
| Lock monitoring and purifier support | Native device ↔ Urban Company cloud ↔ Home Assistant host |
| Doorbell alerts | Home Assistant host → selected Companion app recipients |
| Remote unlock | Home Assistant host → Urban Company cloud → lock, using the signed-in integration's own session |
| Visitor unlock in the Urban Company app | A person confirms **Unlock** in the signed-in Urban Company app → Urban Company cloud → lock |

The Android notification shortcut opens the Urban Company app on the recipient's phone, and/or the notification's own **Unlock door** action approves the ring directly from Home Assistant (see [Remote unlock](#remote-unlock)). Home Assistant receives the bell event independently. Each family member's ability to unlock comes from their access to the lock in Urban Company.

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

## Remote unlock

A ring opens a short-lived (~30–45s) visitor request in Urban Company's cloud, approved through the `urbancompany.unlock_door` service:

```yaml
action: urbancompany.unlock_door
data:
  entity_id: event.front_door_native_lock_pro_doorbell_press
  activity_id: "{{ trigger.to_state.attributes.activity_id }}"
```

`entity_id` is any entity on the lock's device. `activity_id` comes from the **Doorbell press** event entity's `activity_id` attribute on the ring being approved. Calling it after the window expires raises an error.

A common pattern — a notification action button that approves the exact ring it was sent for:

```yaml
# notification action
actions:
  - action: "URBANCOMPANY_UNLOCK_{{ state_attr('event.front_door_native_lock_pro_doorbell_press', 'activity_id') }}"
    title: Unlock door

# automation handling the tap
triggers:
  - trigger: event
    event_type: mobile_app_notification_action
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.action.startswith('URBANCOMPANY_UNLOCK_') }}"
actions:
  - action: urbancompany.unlock_door
    data:
      entity_id: event.front_door_native_lock_pro_doorbell_press
      activity_id: "{{ trigger.event.data.action.replace('URBANCOMPANY_UNLOCK_', '') }}"
```

[Native Lock Pro documentation](https://www.urbancompany.com/native/smart-locks/pro)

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

Call `lock_history(device, doorbell_only=True)` to read doorbell activity and `visitor_clip_url(device, activity_id)` to retrieve a short-lived clip URL. Treat that URL as private. Use `unlock_door(device, activity_id)` to approve a pending doorbell request before its window expires (raises `UrbanCompanyError` if it already has). Use `set_purifier_preset(device, "glass", 300)` to change a saved dispensing volume.

## Report an issue

Include your device model, Home Assistant version and the feature you tested. Remove credentials, phone numbers, activity IDs and signed media URLs from logs before posting them.

# Urban Company Native for Home Assistant

An independent Home Assistant integration and Python client for Urban Company's Native smart locks and water purifiers. Use your Urban Company account to discover your devices, build doorbell automations and monitor your purifier.

## Supported features

| Device | Home Assistant | Python client |
| --- | --- | --- |
| Native Lock Pro | Individual doorbell events, latest visitor photo, battery level and warning, latest recorded entry and member count | Lock diagnostics, recent activity, doorbell history and short-lived visitor clip URLs |
| Native M2 Pro | TDS readings when reported, tank level and volume, filter life, water use, diagnostics and dispensing presets | Purifier measurements, diagnostics and dispensing presets |

This preview focuses on monitoring and doorbell alerts. Keep using the Urban Company app for remote unlock, visitor PINs and member management. The camera entity shows the latest recorded visitor photo. Home Assistant receives updates by polling the Urban Company cloud.

## Install with HACS

1. In HACS, open **Custom repositories** and add `https://github.com/kisharora/urban-company-native-ha` as an **Integration**.
2. Download **Urban Company Native** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and select **Urban Company Native**.
4. Enter the phone number registered with Urban Company and the code you receive. The integration discovers the supported devices on the signed-in account.

The integration targets Home Assistant 2026.8.3 and newer. This preview was tested with an existing account session on two Native Lock Pro locks and a Native M2 Pro purifier. The phone-code flow has automated coverage. A first-time sign-in against the live service is still pending.

## Doorbell automations

Use a state trigger on the lock's **Doorbell press** event entity and check that its `event_type` is `ring`. Every newly observed press has its own `activity_id` and `occurred_at` attributes. Attach the **Visitor camera** to a dashboard or companion app notification.

The **Doorbell** binary sensor is a recent-activity indicator. Use the event entity when you need a trigger for each press, including repeated presses during the same visit.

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

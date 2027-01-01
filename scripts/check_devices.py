"""Check which appliances on your account this client can read.

Read-only after sign-in: it never changes settings or operates a lock. The
session token stays in memory. Output omits names, IDs, times and media URLs.

    python scripts/check_devices.py [--shape layout.txt]
"""

import argparse
from getpass import getpass
import importlib.util
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

# Load the package by path: its parent folder has a select.py that would
# shadow the standard library module if that folder were on sys.path.
PACKAGE = Path(__file__).resolve().parents[1] / "custom_components/urbancompany/urbancompany_native"
spec = importlib.util.spec_from_file_location(
    "urbancompany_native", PACKAGE / "__init__.py", submodule_search_locations=[str(PACKAGE)],
)
native = importlib.util.module_from_spec(spec)
sys.modules["urbancompany_native"] = native
spec.loader.exec_module(native)

SCREEN_KEYS = {"applianceType", "flowType", "screenName", "screenKey", "route"}
SHOW_VALUE = {"battery", "battery_warning", "members_count"}
LOCK_FIELDS = (
    "battery", "battery_warning", "members_count", "last_unlocked_by",
    "last_unlock_time", "last_unlock_method", "doorbell_events",
)


class RecordingClient(native.UrbanCompanyClient):
    """Keep appliance responses in memory so their layout can be described."""

    def __init__(self):
        super().__init__()
        self.responses = []
        self.label = None
        self.notes = []

    def _post(self, path, payload):
        result = super()._post(path, payload)
        if "/appliances/" in path or path == native.client.GEN4_LOCK_SCREEN:
            self.responses.append((self.label or payload.get("screenName", "home"), result))
        return result


def find_values(node, key):
    """Yield every value stored under a key in a nested response."""
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key:
                yield value
            yield from find_values(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from find_values(value, key)


def shape(node, prefix=""):
    """Yield key paths and value types; only model and screen names show values."""
    if isinstance(node, dict):
        for name, value in node.items():
            if name in SCREEN_KEYS and isinstance(value, str):
                yield f"{prefix}.{name} = {value}"
            else:
                yield from shape(value, f"{prefix}.{name}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from shape(value, f"{prefix}[{index}]")
    else:
        yield f"{prefix}: {type(node).__name__}"


def describe(state, name):
    """Describe a reading without printing personal values."""
    value = state.get(name)
    if value is None:
        return "MISSING"
    if name in SHOW_VALUE:
        return str(value)
    return f"{len(value)} found" if isinstance(value, list) else "present"


def notices(body):
    """Yield the text of a full-screen notice, with long numbers hidden."""
    for message in find_values(body, "message_id"):
        for text in find_values(message, "text"):
            if isinstance(text, str):
                yield re.sub(r"\d{4,}", "####", text)


def mask(value, names=()):
    """Hide names and digits while keeping a value's format readable."""
    text = str(value)
    for name in sorted(filter(None, names), key=len, reverse=True):
        text = text.replace(name, "<name>")
    return re.sub(r"\d", "9", text)


def probe_gen4(client):
    """Describe recent activity and check whether the full history page opens."""
    details = client.responses[-1][1]
    params = next((p for p in find_values(details, "params")
                   if isinstance(p, dict) and p.get("screenName") == "unlock_history"), None)
    pages = [("preview", details)]
    if params:
        client.label = "gen4 unlock_history"
        try:
            pages.append(("full history", client._post(native.client.GEN4_LOCK_SCREEN, params)))
        except native.UrbanCompanyError as err:
            client.notes.append(f"full history: {err}")
        client.label = None
    members = next(find_values(details, "members_card"), {})
    names = {n for n in find_values(details, "userName") if isinstance(n, str)}
    names |= {t for t in native.parsing.texts(members) if not re.search(r"member|add|user", t, re.I)}
    for page, body in pages:
        names |= {n for n in find_values(body, "userName") if isinstance(n, str)}
        client.notes.extend(f"{page} notice: {text}" for text in notices(body))
        rows = native.parsing.gen4_lock_history(body)
        client.notes.append(f"{page}: {len(rows)} rows")
        for row in rows[:12]:
            host = urlsplit(row["image"]).netloc if row["image"] else None
            client.notes.append(
                f"  title={mask(row['title'], names)!r} detail={mask(row['detail'], names)!r} "
                f"ring={row['is_ring']} id={bool(row['id'])} time={row['occurred_at'] is not None} image_host={host}")
        for key in ("activityPerformed", "unlockRequestStatus", "triggeredAt", "lockTimeStamp"):
            values = sorted({mask(v, names) for v in find_values(body, key)})
            client.notes.append(f"  {key}: {values}")


def report(client):
    """Print discovery and lock readings; return whether everything was read."""
    devices = client.discover()
    codes = {code for _, body in client.responses for code in find_values(body, "applianceType") if isinstance(code, str)}
    print("\nModel codes on this account:", ", ".join(sorted(codes)) or "none")
    print("Supported devices found:", len(devices))

    ok = bool(devices)
    for number, device in enumerate(devices, 1):
        print(f"\nDevice {number}: {device.model} ({device.kind})")
        try:
            state = client.lock_state(device) if device.kind == "lock" else client.purifier_state(device)
        except native.UrbanCompanyError as err:
            print("  Could not read it:", err)
            for text in notices(client.responses[-1][1]):
                print("  Notice:", text)
            ok = False
            continue
        for name in LOCK_FIELDS if device.kind == "lock" else sorted(state):
            client.notes.append(f"{name}: {describe(state, name)}")
        if device.model == native.client.GEN4_LOCK:
            probe_gen4(client)
    return ok


def main():
    parser = argparse.ArgumentParser(description="Check which Urban Company appliances can be read")
    parser.add_argument("--shape", type=Path, help="write response key names and types, plus model codes, screen names and notices, to this file")
    args = parser.parse_args()

    client = RecordingClient()
    try:
        phone = input("Urban Company phone number: ").strip()
        client.request_otp(phone)
        client.login_with_otp(phone, getpass("Sign-in code (hidden): "))
        ok = report(client)
        print(*(f"  {note}" for note in client.notes), sep="\n")
    except (native.UrbanCompanyError, ValueError) as err:
        print("Failed:", err)
        ok = False

    if args.shape and client.responses:
        lines = [f"note: {note}" for note in client.notes]
        lines += [line for name, body in client.responses for line in (f"== {name}", *(f"notice: {text}" for text in notices(body)), *shape(body))]
        args.shape.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\nLayout written to", args.shape.resolve())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

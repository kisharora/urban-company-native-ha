"""Decode appliance screens returned by Urban Company."""

from datetime import datetime
import re


def texts(node):
    """Yield visible text from a screen's nested widgets in display order."""
    if isinstance(node, dict):
        if isinstance(node.get("text"), str):
            yield node["text"]
        for value in node.values():
            yield from texts(value)
    elif isinstance(node, list):
        for value in node:
            yield from texts(value)


def _screen_items(widget: dict) -> list:
    return widget.get("items", [])


def _first_widget_items(widget: dict) -> list:
    items = _screen_items(widget)
    return items[0].get("data", {}).get("items", []) if items else []


def _battery_warning(store: dict) -> bool:
    return any(
        store.get(name, {}).get("widgetState") == "visible"
        for name in ("low_battery_nudge", "lowBatteryNudge")
    )


def lock_history(store: dict) -> list[dict]:
    """Read activity in server display order with an unambiguous event time."""
    indexed = []
    for key, activity in store.items():
        match = re.fullmatch(r"activity_(?:\d+_)*(\d+)", key)
        if match:
            indexed.append((int(match[1]), activity))

    result = []
    for _, activity in sorted(indexed, key=lambda item: item[0]):
        for item in _screen_items(activity):
            data = item.get("data", {})
            labels = [text.strip() for text in texts(data.get("adsTextStack")) if text.strip()]
            if not labels:
                continue
            title = labels[0]
            detail = labels[1] if len(labels) > 1 else ""
            image = (
                data.get("mediaContent", {}).get("props", {}).get("image", {})
                .get("remoteSrcExternal", {}).get("url")
            )
            activity_id = data.get("tapAction", {}).get("data", {}).get("params", {}).get("lockActivityId")
            photo_time = re.search(r"_(\d{13})_", image if isinstance(image, str) else "")
            is_object_id = isinstance(activity_id, str) and re.fullmatch(r"[0-9a-fA-F]{24}", activity_id)
            event_time = int(activity_id[:8], 16) if is_object_id else None
            if photo_time and (event_time is None or abs(event_time - int(photo_time[1]) / 1000) < 5):
                event_time = int(photo_time[1]) / 1000
            result.append({
                "id": activity_id if is_object_id else None,
                "occurred_at": event_time,
                "title": title,
                "detail": detail,
                "image": image,
                "is_ring": bool(re.search(r"door\s*bell", title, re.IGNORECASE)),
            })
    return result


def lock_summary(store: dict, history: list[dict]) -> dict:
    """Read battery, member count and latest recorded entry."""
    result = {"battery_warning": _battery_warning(store)}
    tags = _screen_items(store.get("applianceDetailsCard", {}).get("textStack", {}))
    if len(tags) >= 3:
        values = tags[2].get("data", {}).get("tags", [])
        if values:
            match = re.search(r"\d{1,3}", values[0].get("text", ""))
            if match and 0 <= int(match[0]) <= 100:
                result["battery"] = int(match[0])

    for item in _screen_items(store.get("lock_list_card", {})):
        title = next(texts(item.get("data", {}).get("textStack")), "")
        if "member" in title.lower():
            count = re.search(r"\d+", title)
            if count:
                result["members_count"] = int(count[0])
            break

    for event in history:
        time_label, _, detail = event["detail"].partition("•")
        if event["is_ring"]:
            actor = re.match(r"unlocked by (.+)", detail.strip(), re.IGNORECASE)
            method = "Doorbell"
        else:
            actor = re.match(r"unlocked by (.+)", event["title"], re.IGNORECASE)
            method = re.sub(r"^\s*via\s+", "", detail, flags=re.IGNORECASE).strip()
        if actor:
            result["last_unlocked_by"] = actor[1].strip()
            result["last_unlock_time"] = time_label.strip() or None
            result["last_unlock_method"] = method or None
            break
    return result


def find_dicts(node, key):
    """Yield nested dictionaries containing a key, outermost first."""
    if isinstance(node, dict):
        if key in node:
            yield node
        for value in node.values():
            yield from find_dicts(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from find_dicts(value, key)


def _timestamp(value) -> float | None:
    """Read an epoch, ISO or JavaScript date string that states its zone."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d{10}|\d{13}", text):
        return int(text) / (1000 if len(text) == 13 else 1)
    try:
        if " GMT" in text:
            parsed = datetime.strptime(text.partition(" (")[0], "%a %b %d %Y %H:%M:%S GMT%z")
        else:
            parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.timestamp() if parsed.tzinfo else None


def _plain(node) -> list[str]:
    """Return visible labels with the newer screens' inline styling removed."""
    found = []
    if isinstance(node, dict):
        for key in ("text", "textValue"):
            if isinstance(node.get(key), str):
                label = re.sub(r"\{\s*`([^`]*)`\s*<[^>]*>\s*\}", r"\1", node[key])
                found.append(" ".join(label.split()))
        for value in node.values():
            found += _plain(value)
    elif isinstance(node, list):
        for value in node:
            found += _plain(value)
    return [label for label in found if label]


def _visible(store: dict, name: str) -> bool:
    return store.get(name, {}).get("widgetState") == "visible"


def _rows(card) -> list[tuple[list[str], dict]]:
    """Return each card row's labels with the row itself."""
    items = _screen_items(card) if isinstance(card, dict) else []
    return [
        (_plain(item.get("data", {}).get("textStack")), item)
        for item in items if isinstance(item, dict) and isinstance(item.get("data"), dict)
    ]


def _toggle(node, key: str = "toggleState") -> bool | None:
    value = next(find_dicts(node, key), {}).get(key)
    return value if isinstance(value, bool) else None


def _object_time(value) -> int | None:
    """Read the creation time in a 24-digit server identifier."""
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{24}", value):
        return int(value[:8], 16)
    return None


def gen4_lock_user(store: dict) -> str | None:
    """Return the signed-in member ID that the history screen requires."""
    return next((
        params["lockUserId"] for params in find_dicts(store, "lockUserId")
        if params.get("screenName") == "unlock_history"
    ), None)


def gen4_lock_alerts(store: dict) -> list[dict]:
    """Read security alerts, newest first."""
    result = []
    for key, card in store.items():
        if not key.startswith("alertHistoryCard"):
            continue
        for item in _screen_items(card):
            alert_id = next(find_dicts(item, "lockAlertId"), {}).get("lockAlertId")
            labels = _plain(next(find_dicts(item, "textStack"), {}).get("textStack"))
            if not alert_id or len(labels) < 2:
                continue
            source = next(find_dicts(item, "remoteSrcExternal"), {}).get("remoteSrcExternal") or {}
            severity, title = labels[:2] if len(labels) > 2 else (None, labels[0])
            result.append({
                "id": alert_id,
                "occurred_at": _object_time(alert_id),
                "title": title,
                "severity": severity.lower() if severity else None,
                "detail": labels[-1],
                "image": source.get("url"),
            })
    return sorted(result, key=lambda alert: alert["occurred_at"] or 0, reverse=True)


def gen4_lock_members(store: dict) -> list[dict]:
    """Read member names, membership and app access."""
    result = []
    for labels, item in _rows(store.get("usersListCard", {})):
        user_id = next(find_dicts(item, "lockUserId"), {}).get("lockUserId")
        if user_id and labels:
            tags = _plain(item["data"].get("rightItem"))
            result.append({
                "id": user_id,
                "name": labels[0],
                "membership": tags[0].lower() if tags else None,
                "app_access": "App access" in labels[1:],
            })
    return result


def gen4_unlock_methods(store: dict) -> dict:
    """Read how many credentials of each type a member has."""
    result = {}
    for labels, _ in _rows(store.get("unlockMethodsCard", {})):
        if labels:
            count = re.match(r"(\d+) added", labels[1]) if len(labels) > 1 else None
            result[labels[0].lower()] = int(count[1]) if count else 0
    return result


def gen4_wifi(store: dict) -> dict:
    """Read the network name and the reported signal strength."""
    result = {}
    for label in _plain(store.get("bottomSheetCard")):
        for prefix, key in (("Wi-Fi:", "wifi_network"), ("Network strength:", "wifi_signal")):
            if label.startswith(prefix):
                result[key] = label[len(prefix):].strip() or None
    return result


def gen4_volume(store: dict) -> dict:
    """Read the saved volume level and mute state."""
    saved = store.get("helperDataStore", {}).get("apiRequestParams", {})
    level, muted = saved.get("volumeLevel"), saved.get("muteActive")
    return {
        "volume": level.capitalize() if isinstance(level, str) else None,
        "muted": muted if isinstance(muted, bool) else None,
    }


def gen4_motion(store: dict) -> dict:
    """Read the selected motion detection range."""
    for labels, item in _rows(store.get("sensitivityOptionsCard", {})):
        if labels and _toggle(item["data"].get("rightItem"), "isSelected"):
            return {"motion_sensitivity": labels[0].removesuffix(" sensitivity")}
    return {}


def gen4_notifications(store: dict) -> dict:
    """Read which optional notifications are enabled."""
    fields = {
        "lurker alarm": "lurker_alarm",
        "personalised greetings": "personalised_greetings",
        "member entry notifications": "member_entry_notifications",
    }
    result = {}
    for labels, item in _rows(store.get("notificationManagementOptionsCard", {})):
        if labels and (key := fields.get(labels[0].lower())):
            result[key] = _toggle(item["data"].get("rightItem"))
    return result


def gen4_visitor_codes(store: dict) -> dict:
    """List active visitor codes without the codes themselves."""
    codes = []
    for labels, item in _rows(store.get("active_visitor_code_list_card", {})):
        code_id = next(find_dicts(item, "visitorCodeId"), {}).get("visitorCodeId")
        if code_id and labels:
            codes.append({"id": code_id, "name": labels[0], "validity": ", ".join(labels[1:])})
    return {"visitor_codes": codes}


def gen4_dnd_schedules(store: dict) -> dict:
    """List do-not-disturb schedules and mark those that cover the whole week."""
    schedules = []
    for item in _screen_items(store.get("scheduleListCard", {})):
        schedule_id = next(find_dicts(item, "scheduleId"), {}).get("scheduleId")
        labels = _plain(item)
        if not schedule_id or len(labels) < 2:
            continue
        days = all(day in labels[1] for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
        schedules.append({
            "id": schedule_id,
            "time": labels[0],
            "days": labels[1],
            "enabled": _toggle(item) is not False,
            "always": days and labels[0] == "12:00 AM - 11:59 PM",
        })
    return {"dnd_schedules": schedules}


def gen4_high_security_schedules(store: dict) -> list[dict] | None:
    """Return the monitoring hours that enabling high security would use."""
    for params in find_dicts(store.get("highSecuritySettingsCard"), "schedules"):
        if isinstance(params["schedules"], list) and params["schedules"]:
            return params["schedules"]
    return None


def gen4_unlock_request(store: dict) -> dict | None:
    """Return the on-demand unlock request offered by the details screen."""
    for action in find_dicts(store.get("unlock_button_card"), "isOnDemandUnlock"):
        request = {key: action.get(key) for key in ("applianceId", "unlock", "lockUserId", "isOnDemandUnlock")}
        if all(value is not None for value in request.values()):
            return request
    return None


def gen4_lock_history(store: dict) -> list[dict]:
    """Read activity rows from a fourth-generation lock's screen."""
    result = []
    for name, section in store.items():
        day = None
        if name.endswith("_timeline"):
            header = store.get(name.removesuffix("_timeline") + "_header")
            day = next(iter(_plain(header)), None)
        result += [{**event, "day": day} for event in _gen4_activity_rows(section)]
    return result


def _gen4_activity_rows(section) -> list[dict]:
    result = []
    for row in find_dicts(section, "textStack"):
        stack = _screen_items(row["textStack"]) if isinstance(row["textStack"], dict) else []
        heading = stack[0].get("data", {}) if stack else {}
        if "labelText" not in heading:
            continue
        title = str(heading["labelText"] or "").strip()
        time_label = str(heading.get("valueText") or "").strip()
        actor = next(iter(_plain(stack[1:])), "")
        params = next(find_dicts(row, "lockActivityId"), {})
        activity_id = params.get("lockActivityId")
        occurred_at = (
            _timestamp(params.get("triggeredAt")) or _timestamp(params.get("lockTimeStamp"))
            or _object_time(activity_id)
        )
        source = next(find_dicts(row.get("media"), "remoteSrcExternal"), {}).get("remoteSrcExternal") or {}
        result.append({
            "id": activity_id if isinstance(activity_id, str) and activity_id else None,
            "occurred_at": occurred_at,
            "title": title,
            "detail": " • ".join(filter(None, (time_label, actor))),
            "image": source.get("url"),
            "is_ring": bool(re.search(r"\bbell\b|doorbell", title, re.IGNORECASE)),
        })
    return result


def gen4_lock_summary(store: dict, history: list[dict]) -> dict:
    """Read a fourth-generation lock's battery, members and latest entry."""
    result = {
        "battery_warning": store.get("battery_alert_card", {}).get("widgetState") == "visible",
    }
    for event in history:
        time_label, _, detail = event["detail"].partition("•")
        actor = re.match(r"(?:unlocked )?by (.+)", detail.strip(), re.IGNORECASE)
        method = re.fullmatch(r"(.+?) unlock", event["title"], re.IGNORECASE)
        if actor and (event["is_ring"] or method):
            result["last_unlocked_by"] = actor[1].strip()
            result["last_unlock_time"] = time_label.strip() or None
            result["last_unlock_method"] = "Doorbell" if event["is_ring"] else method[1]
            break
    for holder in find_dicts(store.get("header"), "textValue"):
        match = re.fullmatch(r"\s*(\d{1,3})\s*%\s*", str(holder["textValue"]))
        if match and int(match[1]) <= 100:
            result["battery"] = int(match[1])
            break
    members = {
        params["lockUserId"] for params in find_dicts(store.get("members_card"), "lockUserId")
        if params.get("screenName") == "user_profile_page"
    }
    if members:
        result["members_count"] = len(members)

    header = _plain(store.get("header"))
    if "Online" in header or "Offline" in header:
        result["online"] = "Online" in header
    status = " ".join(_plain(store.get("appliance_details_card"))).lower()
    if "door is locked" in status:
        result["door_open"] = False
    elif re.search(r"\bdoor(?: is|['’]s been) open(?:ed)?\b", status):
        result["door_open"] = True

    for item in _screen_items(store.get("appliance_settings_card", {})):
        labels = _plain(item)
        if "Child lock" in labels:
            result["child_lock"] = _toggle(item)
        for label, key in (("High-security", "high_security"), ("Do not disturb", "do_not_disturb")):
            if label in labels and labels[0] != label:
                result[key] = labels[0].lower() != "off"
    result["access_request"] = any(
        _visible(store, f"device_access_request_{kind}_card") for kind in ("single", "carousel")
    )
    result["home_doorbell"] = not (_visible(store, "setup_card") and any(
        params.get("screenName") == "doorbell_pairing_page"
        for params in find_dicts(store["setup_card"], "screenName")
    ))
    return result


def _number(text: str) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", text)
    return float(match[0]) if match else None


def _grid_text(items: list, index: int) -> list[str]:
    if index >= len(items):
        return []
    section = _screen_items(items[index])
    target = 2 if index == 2 else 1
    if len(section) <= target:
        return []
    return [item.get("data", {}).get("text", "") for item in section[target].get("data", {}).get("items", [])]


def purifier_details(store: dict) -> dict:
    """Return reported Native M2 measurements without filling absent readings."""
    result = {}
    primary = _first_widget_items(store.get("applianceDetailsCard", {}))
    if len(primary) >= 2:
        data = primary[1].get("data", {})
        for overlay, key in (("overlayTextLeft", "tap_tds"), ("overlayTextRight", "output_tds")):
            value = next(texts(data.get(overlay, {}).get("text")), "").strip()
            if value.isdecimal():
                result[key] = int(value)

    grid = _screen_items(store.get("applianceDetailsGrid", {}))
    filters = _grid_text(grid, 0)
    if len(filters) >= 3:
        result["filter_health"] = filters[1]
        months = _number(filters[2])
        if months is not None:
            result["filter_life_months"] = months
            result["filter_life_percentage"] = round(min(100, months / 24 * 100), 1)

    tank = _grid_text(grid, 1)
    if len(tank) >= 3:
        volume = _number(tank[1])
        if volume is not None:
            result["water_tank_liters"] = volume
            result["water_tank_percentage"] = round(min(100, volume / 8 * 100), 1)
        result["water_used_last"] = tank[2]

    usage = _grid_text(grid, 2)
    if usage:
        result["daily_usage_liters"] = _number(usage[0])
    return result


def purifier_diagnostics(store: dict) -> dict:
    """Return the diagnostic values displayed by the purifier screen."""
    result = {}
    fields = {
        "filter efficiency": ("filter_efficiency", _number),
        "flow rate": ("flow_rate", _number),
        "last sterilized": ("last_sterilized", str.strip),
        "last cleaned": ("last_cleaned", str.strip),
    }
    for text in texts(store):
        label, sep, value = text.partition(":")
        if sep and (field := fields.get(label.strip().lower())):
            key, parse = field
            result[key] = parse(value)
    return result

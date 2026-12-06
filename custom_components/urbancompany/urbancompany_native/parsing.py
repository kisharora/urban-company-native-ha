"""Decode appliance screens returned by Urban Company."""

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

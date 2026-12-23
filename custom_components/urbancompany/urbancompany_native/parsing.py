"""Decode appliance screens returned by Urban Company."""

import re
from datetime import datetime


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


def remote_unlock_params(store: dict) -> dict | None:
    """Read the live "Unlock door" button's request payload, if the request is still pending."""
    for item in _screen_items(store.get("unlockActions", {})):
        for cta in item.get("data", {}).get("ctas", []):
            params = cta.get("onButtonPress", {}).get("data", {}).get("unlockRequestParams", {})
            if params.get("unlock") == 1:
                return params
    return None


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


def purifier_native_details(store: dict) -> dict:
    """Decode the Native M2 details screen returned by getDetailsScreen.

    This RO model is not reachable through the supply/getScreenDetails
    screen flow used for locks (it returns HTTP 500 for the device_details
    screenName); Urban Company instead serves its headline numbers through
    the growth/getDetailsScreen endpoint with a single flat payload.
    """
    result = {}

    for text in texts(store):
        match = re.search(r"tap water tds is (\d+)\s*ppm", text, re.IGNORECASE)
        if match:
            result["tap_tds"] = int(match[1])
            break

    output_tds = store.get("bigMetricHeader", {}).get("metricData", {}).get("metricKeyText", {}).get("textValue")
    if isinstance(output_tds, str) and output_tds.isdecimal():
        result["output_tds"] = int(output_tds)

    week_items = _screen_items(store.get("weekSelector", {}))
    if week_items:
        stack_items = _screen_items(week_items[0].get("data", {}).get("textStack", {}))
        if len(stack_items) >= 2:
            avg_text = stack_items[1].get("data", {}).get("text")
            if avg_text:
                result["consumption_weekly_avg"] = avg_text

    chart_items = _screen_items(store.get("waterConsumptionChart", {}))
    if len(chart_items) >= 2:
        days = chart_items[1].get("data", {}).get("chartItems", [])
        today_index = datetime.now().isoweekday() - 1
        if 0 <= today_index < len(days):
            usage = days[today_index].get("yValue", {}).get("waterConsumption")
            if isinstance(usage, (int, float)):
                result["daily_usage_liters"] = usage

    return result


def _metric_card_label(card: dict) -> str:
    for item in _screen_items(card):
        if item.get("type") == "heading":
            stack = _screen_items(item.get("data", {}).get("adsTextStack", {}))
            if stack:
                return stack[0].get("data", {}).get("text", "")
    return ""


def _metric_card_value(card: dict) -> str:
    for item in _screen_items(card):
        if item.get("type") == "textStack":
            for sub in _screen_items(item.get("data", {})):
                if sub.get("type") == "heading":
                    return sub.get("data", {}).get("text", "")
    return ""


def purifier_filter_metrics(store: dict) -> dict:
    """Return membrane efficiency and remaining filter life from the filters screen.

    Reached via a second getScreenDetails call with screenName "filters" -
    unlike "device_details", this screenName works for the RO_NATIVE_M2 model.
    """
    result = {}
    for card in _screen_items(store.get("m2FilterMetricsGrid", {})):
        label = _metric_card_label(card).strip().lower()
        number = _number(_metric_card_value(card))
        if number is None:
            continue
        if label == "membrane":
            result["ro_membrane_percentage"] = number
        elif label == "filter life":
            result["filter_life_months"] = number
            result["filter_life_percentage"] = round(min(100, number / 24 * 100), 1)
    return result

    return result

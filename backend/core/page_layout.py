"""The seven firmware pages, and each device's ordered swipe selection."""

ALL = ("agent", "clock", "calendar", "weather", "market", "todo", "timer")
DEFAULT = ("clock", "weather", "calendar")


def validated_order(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= len(ALL)
            or any(page not in ALL for page in value) or len(set(value)) != len(value)):
        raise ValueError("Choose 1–7 different display pages.")
    return list(value)


def restore(pages, saved):
    if not isinstance(saved, dict) or "display_order" not in saved:
        # Pre-layout firmware always swiped through all seven pages. Its old
        # rotation field had a different default and did not drive touch input.
        order = list(ALL)
    else:
        try:
            order = validated_order(saved["display_order"])
        except ValueError:
            order = list(DEFAULT)
    pages["display_order"] = order
    if pages.get("current") not in order:
        pages["current"] = order[0]


def updated(pages, patch):
    if not isinstance(patch, dict) or set(patch) - set(pages):
        raise ValueError("Invalid page settings.")
    result = {**pages, **patch}
    if "display_order" in patch:
        result["display_order"] = validated_order(patch["display_order"])
    if result["current"] not in result["display_order"]:
        if "current" in patch:
            raise ValueError("This page is not in the device's display list.")
        result["current"] = result["display_order"][0]
    if "rotation" in patch:
        validated_order(patch["rotation"])
    if "auto_rotate" in patch and type(patch["auto_rotate"]) is not bool:
        raise ValueError("Set auto-rotation to on or off.")
    if "interval_sec" in patch and (type(patch["interval_sec"]) is not int or patch["interval_sec"] < 1):
        raise ValueError("Enter a positive whole number for the rotation interval.")
    return result

"""Device-local reminder schedules and their wire representation."""
import math
import re
import secrets
from datetime import datetime, timedelta, timezone

MAX_ALARMS = 16
MAX_RUNNING = 8
GRACE_SECONDS = 120
DEFAULT_QUIET = {"enabled": False, "start": "22:00", "end": "07:00", "meeting_until": 0,
                 "allow_severe": True, "hide_labels": True}


def clock_time(value):
    return isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) is not None


def utc_offset(value):
    if isinstance(value, bool) or re.fullmatch(r"-?[0-9]{1,5}", str(value)) is None:
        raise ValueError("Invalid time zone offset.")
    seconds = int(value)
    if not -12 * 3600 <= seconds <= 14 * 3600:
        raise ValueError("The time zone offset must be between UTC−12 and UTC+14.")
    return seconds


def quiet_update(previous, fields, now):
    if not isinstance(fields, dict) or not fields or set(fields) - DEFAULT_QUIET.keys():
        raise ValueError("Some Do Not Disturb settings are invalid or missing.")
    result = {**DEFAULT_QUIET, **previous, **fields}
    for key in ("enabled", "allow_severe", "hide_labels"):
        if type(result[key]) is not bool:
            raise ValueError("Set Do Not Disturb to on or off.")
    if not clock_time(result["start"]) or not clock_time(result["end"]):
        raise ValueError("Enter a time in HH:MM format.")
    if result["enabled"] and result["start"] == result["end"]:
        raise ValueError("Choose different start and end times.")
    if "meeting_until" in fields:
        until = fields["meeting_until"]
        if type(until) is not int or (until != 0 and not now < until <= now + 86400):
            raise ValueError("Set the end time within the next 24 hours, or enter 0 to end meeting mode.")
    return result


def quiet_now(state, now):
    q = state["quiet"]
    if q["meeting_until"] > now:
        return True
    if not q["enabled"]:
        return False
    minute = ((int(now) + state["location"].get("utc_offset", 0)) // 60) % 1440
    hhmm = "%02d:%02d" % divmod(minute, 60)
    start, end = q["start"], q["end"]
    return start <= hhmm < end if start <= end else hhmm >= start or hhmm < end


def muted(state, now, severity="", preview=False):
    exception = severity in ("Severe", "Extreme") and state["quiet"]["allow_severe"]
    return not preview and not exception and quiet_now(state, now)


def new_id(rows):
    used = {row.get("id") for row in rows}
    while True:
        ident = secrets.randbelow(0x7fffffff) + 1
        if ident not in used:
            return ident


def repair_ids(rows):
    # Older builds assigned milliseconds modulo 100000. Two valid schedules
    # could therefore share an ID. Make their offline deduplication keys distinct.
    reserved = {row.get("id") for row in rows}
    seen = set()
    replacement = 1
    for row in rows:
        key = row.get("id")
        if key is None or key in seen:
            while replacement in reserved:
                replacement += 1
            key = row["id"] = replacement
            reserved.add(key)
        seen.add(key)


def new_alarm(fields, rows):
    hhmm = fields.get("time", "07:00")
    days = fields.get("days", [])
    if (not clock_time(hhmm) or not isinstance(days, list) or
            any(type(day) is not int or not 0 <= day <= 6 for day in days)):
        raise ValueError("Choose a valid time and days for the alarm.")
    enabled = fields.get("enabled", True)
    if type(enabled) is not bool or not isinstance(fields.get("label", ""), str):
        raise ValueError("Invalid alarm settings.")
    return {"id": new_id(rows), "time": hhmm, "days": sorted(set(days)), "enabled": enabled,
            "label": fields.get("label", "")}


def deadline(timer):
    if timer.get("running") and timer.get("started_at") is not None:
        return math.ceil(timer["started_at"] + timer.get("remain_sec", 0))
    return 0


def fits_device(state):
    return (sum(bool(a.get("enabled")) for a in state["alarms"]) <= MAX_ALARMS and
            sum(bool(t.get("running")) for t in state["timers"]) <= MAX_RUNNING)


def screen_label(label):
    return str(label or "").encode("utf-8")[:48].decode("utf-8", errors="ignore")


def alarm_rows(state):
    if not state["device"].get("local_reminders"):
        return []
    return [{**{k: a[k] for k in ("id", "time", "days", "enabled", "legacy_fired_date") if k in a},
             "label": screen_label(a.get("label"))} for a in state["alarms"] if a.get("enabled")]


def timer_rows(state, now):
    # Legacy timer screens read the last row. Preserve their selection even
    # when historical users have more simultaneous deadlines than the ESP can hold.
    timers = state["timers"] if state["device"].get("local_reminders") else state["timers"][-1:]
    out = []
    for i, timer in enumerate(timers):
        due = deadline(timer)
        completed = timer.get("completed_deadline", 0)
        recent = completed and 0 <= now - completed < GRACE_SECONDS
        if not due and not recent and i != len(timers) - 1:
            continue
        row = dict(timer)
        row["label"] = screen_label(timer.get("label"))
        row.pop("completed_deadline", None)
        if due:
            row["deadline"] = due
        elif recent:
            row["completed_deadline"] = completed
        out.append(row)
    return out


def next_item(state, now):
    candidates = []
    def offer(kind, row, due):
        if due > now:
            candidates.append({"kind": kind, "id": row.get("id", 0), "label": row.get("label", ""), "due": due})

    for timer in state["timers"]:
        offer("timer", timer, deadline(timer))
    focus = state["device"].get("focus", {})
    if focus.get("state") == "running" and now - focus.get("reported_at", 0) < 120:
        offer("focus", {"label": "专注"}, focus.get("due", 0))
    zone = timezone(timedelta(seconds=state["location"].get("utc_offset", 0)))
    today = datetime.fromtimestamp(now, zone).replace(second=0, microsecond=0)
    for alarm in state["alarms"]:
        if not alarm.get("enabled") or not clock_time(alarm.get("time")):
            continue
        hour, minute = map(int, alarm["time"].split(":"))
        first = today.replace(hour=hour, minute=minute)
        for offset in range(8):
            date = first + timedelta(days=offset)
            if date.timestamp() <= now or (alarm.get("days") and date.weekday() not in alarm["days"]):
                continue
            offer("alarm", alarm, int(date.timestamp()))
            break
    return min(candidates, key=lambda item: item["due"], default=None)

"""Per-device OTA attempts; callers hold the store lock and persist transitions."""
import re
from urllib.parse import urlsplit

QUEUE_SECONDS = 300
INSTALL_SECONDS = 35 * 60
OFFER_SECONDS = 8 * 60
RETRY_DELAYS = (30, 60, 90, 120)
MAX_OFFERS = 1 + len(RETRY_DELAYS)
RECEIPT_GRACE = 120
PROBE_INTERVAL = 30
PROBE_MAX_GAP = 120
SENT = "服务器已发送更新，尚未收到设备确认"
ACCEPTED = "设备已接收更新，等待新版固件上线"
ACTIVE = ("queued", "installing")
BOOT_RECEIPT_VERSION = (0, 4, 6)
OTA_PARTITIONS = ("app0", "app1")
FAILURES = {3: "设备无法校验更新清单", 4: "设备的更新分区或可用空间不足",
            5: "写入固件或计算摘要失败", 6: "下载中断或超时", 7: "下载的固件摘要不符",
            8: "设备无法保存启动记录或启用新分区", 9: "更新被重启打断或新版本未启动"}


def version(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(?:tfx1-|v)?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})", value or "")
    return tuple(map(int, match.groups())) if match else None


def needs_validated_boot(attempt):
    return (version(attempt.get("target")) or ()) >= BOOT_RECEIPT_VERSION


def unverified_success(attempt):
    return (attempt.get("status") == "succeeded" and needs_validated_boot(attempt)
            and attempt.get("validated_partition") not in OTA_PARTITIONS)


def trusted_origin(origin):
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname) and not (
        parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment)


def remove_command(state, ident):
    state["cmd"][:] = [item for item in state["cmd"] if item["id"] != ident]


def finish(state, status, message, now):
    attempt = state["_firmware_update"]
    remove_command(state, attempt["id"])
    attempt.update(status=status, message=message, updated_at=now)
    if status == "succeeded":
        attempt.pop("unconfirmed", None)
        attempt.pop("timed_out", None)
        attempt["progress"] = 100
    return True


def reconcile(state, now, release, reported="", capable=None):
    attempt = state.get("_firmware_update")
    if not attempt:
        return False
    changed = False
    if unverified_success(attempt):
        # An earlier server could settle this version from a heartbeat alone.
        attempt.update(status="installing", target_seen=True, progress=None, updated_at=now)
        changed = True
    target_report = bool(reported) and version(reported) == version(attempt["target"])
    late_boot = attempt["status"] == "failed" and (attempt.get("timed_out") or attempt.get("unconfirmed")) and attempt["offers"]
    if target_report and (late_boot or attempt["status"] == "installing") and not needs_validated_boot(attempt):
        return finish(state, "succeeded", "设备已运行更新后的版本", now)
    if attempt["status"] not in ACTIVE:
        return changed
    if now >= attempt["deadline"]:
        attempt["timed_out"] = True
        return finish(state, "failed", "设备未在时限内确认更新，可在设备在线后重试", now)
    if target_report and attempt["status"] == "installing":
        if not attempt.get("target_seen"):
            remove_command(state, attempt["id"])
            attempt.update(target_seen=True, updated_at=now)
            changed = True
        return changed
    if capable is False:
        return finish(state, "failed", "设备当前未报告安全更新能力", now)
    if reported and version(reported) != version(attempt["source"]):
        return finish(state, "failed", "设备报告的版本已变化，请重新检查更新", now)
    if release.get("sha256") != attempt["digest"] or release.get("version") != attempt["target"]:
        if attempt["status"] == "queued":
            return finish(state, "failed", "已发布的固件发生变化，请重新检查更新", now)
        if any(q["id"] == attempt["id"] for q in state["cmd"]):
            remove_command(state, attempt["id"])
            return True
    return changed


def status(state, release, origin, now):
    device = state["device"]
    current = device.get("fw", "")
    latest = release.get("version", "") if release.get("ok") else ""
    attempt = state.get("_firmware_update") or {}
    live = device.get("last_seen", 0) > now-120
    running, target = version(current), version(latest)
    eligible = bool(target and running and target > running and device.get("ack_commands") and
                    live and trusted_origin(origin))
    phase = "installing" if unverified_success(attempt) else attempt.get("status")
    if phase in ACTIVE or (phase == "failed" and attempt["target"] == latest and
                           (current == attempt["source"] or (needs_validated_boot(attempt) and running == target))) or (
            phase == "succeeded" and attempt["target"] == latest and running == target):
        key, message = phase, attempt["message"]
    elif not latest or not trusted_origin(origin):
        key, message = "idle", "暂无经过校验的已发布固件"
    elif not live:
        key, message = "offline", "设备离线，连接后可检查更新"
    elif not device.get("ack_commands") or not running or not target:
        key, message = "unsupported", "设备尚未报告安全更新能力或有效版本"
    elif target <= running:
        key, message = "up_to_date", "设备已是当前发布版本或更高版本"
    else:
        key, message = "available", "有新版本可更新"
    confirmed = bool(attempt.get("acknowledged") or attempt.get("progress") is not None or attempt.get("error_code") or key == "succeeded")
    if key == "installing" and (attempt.get("target_seen") or unverified_success(attempt)):
        message = "设备已报告目标版本，等待启动自检和运行分区确认"
    elif key == "installing" and attempt.get("progress") is None:
        message = ACCEPTED if confirmed else SENT
    relevant = key in (*ACTIVE, "failed", "succeeded")
    return {"current": current, "latest": latest, "status": key, "message": message,
            "can_update": eligible and key in ("available", "failed"),
            "target": attempt["target"] if relevant else "",
            "delivery_confirmed": relevant and confirmed,
            "progress": attempt.get("progress") if relevant else None,
            "error_code": attempt.get("error_code") if key == "failed" else None,
            "updated_at": attempt.get("updated_at", 0) if relevant else 0}


def start(state, release, ident, now):
    previous = state.get("_firmware_update") or {}
    source = state["device"]["fw"]
    state["_firmware_update"] = {"id": ident, "source": source, "target": release["version"],
                                 "digest": release["sha256"], "status": "queued", "offers": 0, "offer_limit": MAX_OFFERS,
                                 "deadline": now+QUEUE_SECONDS, "updated_at": now,
                                 "message": "更新已排队，正在等待设备领取", "progress": None,
                                 "legacy_failure_safe": (previous.get("source") != source or
                                                         (not previous.get("offers") and previous.get("legacy_failure_safe", True)))}


def command(release, origin):
    return "OTA:%s%s#%d#%s#%s" % (origin, release["url"], release["size"],
                                  release["sha256"], release["version"])


def acknowledge(state, ident, now):
    attempt = state.get("_firmware_update") or {}
    late = attempt.get("status") == "failed" and attempt.get("unconfirmed") and now < attempt["deadline"]
    if (attempt.get("status") != "installing" and not late) or ident != attempt["id"] or attempt.get("acknowledged"):
        return False
    remove_command(state, ident)
    attempt.pop("unconfirmed", None)
    attempt.update(acknowledged=True, status="installing", updated_at=now)
    if now < attempt["deadline"]:
        attempt["deadline"] = attempt["started_at"] + INSTALL_SECONDS
    return True


def recover_old_delivery(state, now, release, origin, reported, capable):
    attempt = state.get("_firmware_update") or {}
    if (attempt.get("status") != "installing" or "offer_limit" in attempt or not capable
            or version(reported) != (0, 4, 1) or version(attempt["source"]) != version(reported)
            or attempt.get("target_seen") or attempt.get("acknowledged") or attempt.get("progress") is not None
            or now >= attempt["deadline"] or not release.get("ok") or not trusted_origin(origin)
            or release["version"] != attempt["target"] or release["sha256"] != attempt["digest"]
            or version(release["version"]) <= version(reported)):
        return False
    if any(item["id"] == attempt["id"] for item in state["cmd"]):
        attempt.update(offer_limit=MAX_OFFERS, deadline=attempt["started_at"] + INSTALL_SECONDS)
        return True
    if not 1 <= attempt["offers"] < 3:
        return False
    # Previous releases dropped an unacknowledged OTA command after 20s.
    # Restore this exact UUID once, behind any existing work. Persist the limit
    # alongside the requeued command, including if the backend restarts again.
    state["cmd"].append({"id": attempt["id"], "command": command(release, origin)})
    deadline = attempt["started_at"] + INSTALL_SECONDS
    attempt.update(offer_limit=attempt["offers"] + 1, deadline=deadline, offer_until=min(now + OFFER_SECONDS, deadline))
    return True


def observe_legacy_sync(state, now, reported, capable, revision):
    """These releases suspend sync while flashing. Spaced source polls after the grace
    period distinguish a missed offer from an OTA that is still running offline."""
    attempt = state.get("_firmware_update") or {}
    running = version(reported)
    if (attempt.get("status") != "installing" or not capable
            or running not in {(0, 4, 1), (0, 4, 2), (0, 4, 3), (0, 4, 4)}
            or version(attempt["source"]) != running or not attempt["offers"]
            or attempt.get("target_seen") or attempt.get("acknowledged") or attempt.get("progress") is not None):
        return False
    exhausted = (attempt["offers"] >= attempt.get("offer_limit", MAX_OFFERS) or
                 now >= attempt.get("offer_until", attempt["started_at"] + OFFER_SECONDS))
    if not exhausted or now - attempt["last_offer"] < RECEIPT_GRACE or revision is None:
        return False
    if str(revision) != str(state["rev"]):
        return attempt.pop("legacy_idle_since", None) is not None
    first = attempt.get("legacy_idle_since")
    if first is None or not 0 <= now-first <= PROBE_MAX_GAP:
        attempt["legacy_idle_since"] = now
        return True
    if now-first < PROBE_INTERVAL:
        return False
    attempt["unconfirmed"] = True
    return finish(state, "failed", "设备持续以旧版本同步，未确认接收更新。可手动重试", now)


def ready(attempt, now):
    count = attempt["offers"]
    return not count or now >= attempt["last_offer"] + RETRY_DELAYS[min(count, len(RETRY_DELAYS)) - 1]


def deliverable(state, item, now):
    attempt = state.get("_firmware_update") or {}
    if attempt.get("id") != item["id"] or attempt.get("status") not in ACTIVE or now >= attempt["deadline"]:
        return False
    if attempt.get("target_seen") or attempt.get("acknowledged") or attempt.get("progress") is not None:
        return False
    return (not attempt["offers"] or
            (attempt["offers"] < attempt.get("offer_limit", MAX_OFFERS) and
             now < attempt.get("offer_until", attempt["started_at"] + OFFER_SECONDS)))


def offer(state, now):
    attempt = state["_firmware_update"]
    if not attempt["offers"]:
        attempt.update(status="installing", started_at=now, deadline=now+INSTALL_SECONDS,
                       message=SENT, updated_at=now)
    attempt.pop("legacy_idle_since", None)
    attempt["offers"] += 1
    attempt["last_offer"] = now


def event(state, data, now):
    attempt = state.get("_firmware_update") or {}
    kind, ident = data.get("type"), data.get("cmd_id")
    target = attempt.get("target")
    reported = data.get("fw")
    slot = data.get("partition")
    tagged = bool(ident) and ident == attempt.get("id") and data.get("target_version") == target
    rollback = (kind == "ota_fail_9" and tagged and needs_validated_boot(attempt)
                and version(reported) == version(attempt.get("source")))
    if rollback and attempt.get("validated_partition") in OTA_PARTITIONS:
        if slot not in OTA_PARTITIONS or slot == attempt["validated_partition"]:
            return False
    pending = attempt.get("status") == "installing" or unverified_success(attempt)
    late = attempt.get("status") == "failed" and attempt.get("offers") and (
        attempt.get("unconfirmed") or (attempt.get("timed_out") and (kind == "ota_ok" or rollback)))
    if not (pending or late or (rollback and attempt.get("status") == "succeeded")):
        return False
    if ident is not None and ident != attempt["id"]:
        return False
    if data.get("target_version") and data["target_version"] != target:
        return False
    if kind == "ota_ok" and version(reported) == version(target):
        if needs_validated_boot(attempt):
            code = data.get("code", 0)
            if (not tagged or reported != target or data.get("boot_validated") is not True or
                    type(code) is not int or code != 0 or slot not in OTA_PARTITIONS or
                    slot == attempt.get("source_partition")):
                return False
            attempt["validated_partition"] = slot
        state["device"].update(fw=reported, last_seen=now)
        return finish(state, "succeeded", "设备重启并确认已运行新版本", now)
    if version(reported) != version(attempt["source"]):
        return False
    failure = re.fullmatch(r"ota_fail_([0-9]{1,2})", kind or "")
    if failure:
        if not ident and not attempt["legacy_failure_safe"]:
            return False  # An untagged retry from an earlier attempt is ambiguous.
        code = int(failure[1])
        if code == 9 and needs_validated_boot(attempt) and (version(reported) or ()) >= (0, 4, 2) and not tagged:
            return False
        attempt.pop("unconfirmed", None)
        attempt.pop("timed_out", None)
        attempt.pop("validated_partition", None)
        attempt["error_code"] = code
        state["device"].update(fw=reported, last_seen=now)
        return finish(state, "failed", FAILURES.get(code, "设备报告更新失败"), now)
    if ident and kind in ("ota_start", "ota_progress") and now < attempt["deadline"]:
        value = 0 if kind == "ota_start" else data.get("progress")
        old = attempt.get("progress")
        if type(value) is int and 0 <= value <= 100 and (old is None or value > old):
            remove_command(state, attempt["id"])
            if tagged and slot in OTA_PARTITIONS:
                attempt.setdefault("source_partition", slot)
            attempt.pop("unconfirmed", None)
            attempt.update(status="installing", progress=value, updated_at=now, message="设备正在下载和校验固件")
            if now < attempt["deadline"]:
                attempt["deadline"] = attempt["started_at"] + INSTALL_SECONDS
            return True
    return False

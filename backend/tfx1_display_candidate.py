"""Opt-in TF-X1 status projection for offline rehearsal with the v0.4.16 backend.

The application does not import this module. The preview adds a read-only
summary to an already authorized control response. It never polls a device.
"""
from collections import deque
from itertools import count
import math
import time
from urllib.parse import urlsplit


FRESH_SECONDS = 120  # Same horizon as the v0.4.16 admin/state online indicator.


def _counter(value):
    # Query values arrive as strings. Do not echo untrusted diagnostics.
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 10:
        return int(value)
    return None


def display_status(state, report, *, pages, bound_at, started_at, now):
    """Compare the saved target, device input revision and last render separately."""
    device = state["device"]
    target = state["pages"]["current"]
    result = {"target_page": target if target in pages else None,
              "reported_page": None, "rendered_page": None,
              "sync": "unknown", "screen": "unknown"}
    if not state["device_online"]:
        return dict(result, sync="offline", screen="offline")
    if not report or not bound_at or started_at is None:
        return result
    # A clock tick shared with binding cannot prove which owner was active.
    if not math.isfinite(started_at) or not 0 < started_at <= now:
        return result
    sampled = min(started_at, device["last_seen"])
    if int(sampled) <= bound_at:
        return result
    age = now - sampled
    if age >= FRESH_SECONDS:
        return dict(result, screen="stale")

    # rev_srv is the reply being offered. Only a subsequent rev_in can
    # establish that the client reports the revision, regardless of ACK.
    reported = _counter(report.get("rev_in"))
    if reported is not None and reported <= report["rev_srv"] <= state["rev"]:
        result["sync"] = "current" if reported == state["rev"] else "pending"
    if device.get("page_layout") is not True:
        return result
    page = report.get("page")
    if page in pages:
        result["reported_page"] = page

    diag = report["diag"]
    frames, elapsed = _counter(diag.get("rc")), _counter(diag.get("ra"))
    rendered = diag.get("rp")
    if not frames or elapsed is None or rendered not in (*pages, "pairing", "weather_alert"):
        return result
    if age + elapsed / 1000 >= FRESH_SECONDS:
        return dict(result, screen="stale")
    result["rendered_page"] = rendered
    if rendered in ("pairing", "weather_alert"):
        result["screen"] = rendered
    elif (target == page == "market" and rendered == "clock"
          and state.get("market_clock_active") is True):
        result["screen"] = "market_clock"
    elif result["target_page"] and result["reported_page"]:
        result["screen"] = "matches" if rendered == page == target else "different"
    return result


def preview_handler(server):
    """Build the test handler explicitly. Reuse main's auth, routing and device selection."""
    # Main logs completion order. Track input order separately so an older
    # wait cannot overwrite a newer sync. All callbacks run under store.LOCK.
    arrivals = deque(maxlen=server.SYNC_LOG.maxlen)
    sequence = count()

    def newest(mac):
        # Index only live log entries. Keep neither diagnostics nor credentials
        # in the timing ring. Eviction and restart discard the evidence.
        index = dict(arrivals)
        records = (row for row in server.SYNC_LOG
                   if id(row) in index and index[id(row)][2] == mac)
        row = max(records, key=lambda item: index[id(item)][0], default=None)
        return (row, index[id(row)][1]) if row is not None else (None, None)

    class DisplayHandler(server.Handler):
        def _device_touch(self, qs):
            self._arrival = (next(sequence), time.time(), server.store.current()["device"]["mac"])
            return super()._device_touch(qs)

        def _device_snapshot(self, qs, *, force_full=False):
            payload = super()._device_snapshot(qs, force_full=force_full)
            arrivals.append((id(server.SYNC_LOG[-1]), self._arrival))
            return payload

        def _json(self, obj, code=200, cookies=None, allow=None):
            if (self.command == "GET" and code == 200 and not server.app_db.DEMO
                    and urlsplit(self.path).path.rstrip("/") == "/api/v1/admin/state"):
                # Main calls _json under store.LOCK here. Work only with the
                # already selected MAC and the latest row, never another device.
                mac = obj["device"]["mac"]
                row = server.app_db.one("SELECT model,bound_at FROM devices WHERE mac=?", (mac,))
                if row and row["model"] == "TF-X1":
                    latest, started = newest(mac)
                    status = display_status(obj, latest, pages=server.page_layout.ALL,
                                            bound_at=row["bound_at"], started_at=started, now=time.time())
                    obj = dict(obj, display_status=status)
            return super()._json(obj, code, cookies, allow)

    return DisplayHandler

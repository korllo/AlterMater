# -*- coding: utf-8 -*-
"""进程内限流：登录爆破、注册灌水、改密试探。

单进程够用（本站是单实例 http.server）。多实例部署时把 store 换成 Redis。
"""

import threading
import time

_LOCK = threading.Lock()
_HITS = {}          # key -> [ts, ts, ...]
_BLOCKED = {}       # key -> until_ts
_EXPIRES = {}
_next_sweep = 0


def _prune(lst, now, window):
    return [t for t in lst if now - t < window]


def hit(key, limit, window, lockout):
    """记一次尝试。

    返回 (allowed, retry_after_seconds)。达到上限后进入 lockout 静默期。
    """
    global _next_sweep
    now = time.monotonic()
    with _LOCK:
        if now >= _next_sweep:
            for expired in [k for k, end in _EXPIRES.items() if end <= now]:
                _HITS.pop(expired, None)
                _BLOCKED.pop(expired, None)
                _EXPIRES.pop(expired)
            _next_sweep = now + 60
        until = _BLOCKED.get(key)
        if until and until > now:
            return False, int(until - now) + 1
        if until and until <= now:
            _BLOCKED.pop(key, None)
            _HITS.pop(key, None)

        _EXPIRES[key] = now + window
        lst = _prune(_HITS.get(key) or [], now, window)
        lst.append(now)
        _HITS[key] = lst
        if len(lst) > limit:
            _EXPIRES[key] = _BLOCKED[key] = now + lockout
            _HITS.pop(key, None)
            return False, lockout
        return True, 0


def refund(key):
    """A successful login should not clear earlier failures from a shared IP."""
    with _LOCK:
        if _HITS.get(key):
            _HITS[key].pop()


def reset(key):
    with _LOCK:
        _EXPIRES.pop(key, None)
        _HITS.pop(key, None)
        _BLOCKED.pop(key, None)


def stats():
    with _LOCK:
        now = time.monotonic()
        return {
            "tracked": len(_HITS),
            "blocked": sum(1 for v in _BLOCKED.values() if v > now),
        }

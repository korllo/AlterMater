"""Loopback-only HTTP harness for the isolated runtime, not a production router.

The header names here are a candidate contract, not an approved firmware change.
No enrollment/owner endpoints, global STATE, app_db, environment database selection,
background workers, or implicit MAC selection are used. See the candidate docs.
"""
import ipaddress
import json
import math
import re
import socket
import sqlite3
import ssl
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from core.device_runtime import AccessDenied, PayloadTooLarge, WaitCancelled


MAX_BODY_BYTES = 4096
MAX_RESPONSE_BYTES = 4096  # Wire limit, not proof of ArduinoJson heap capacity.
ROUTES = {"sync": "GET", "wait": "GET", "market": "GET",
          "event": "POST", "heartbeat": "POST"}
LEGACY_QUERY = frozenset({"mac", "fw", "page", "heap", "rc", "rp", "rd", "sd", "ra", "rssi"})


class _HTTPError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("non-finite JSON number")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IsolatedDeviceCandidate"
    sys_version = ""

    def setup(self):
        super().setup()
        self._read_expired = threading.Event()
        # Socket timeouts alone are inactivity limits: a byte-dripping client
        # could otherwise occupy a worker indefinitely before authentication.
        self._read_deadline = threading.Timer(self.server.read_timeout, self._expire_read)
        self._read_deadline.daemon = True
        self._read_deadline.start()

    def _expire_read(self):
        self._read_expired.set()
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self):
        self._read_deadline.cancel()
        super().finish()

    def log_message(self, format, *args):
        # BaseHTTPRequestHandler otherwise logs raw URLs, including query secrets.
        pass

    def send_error(self, code, message=None, explain=None):
        self._reply(code, {"ok": False, "error": "bad request"})

    def _reply(self, status, payload):
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                             sort_keys=True).encode("utf-8")
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="device-candidate"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)

    def _identity(self):
        auth = self.headers.get_all("Authorization", [])
        ids = self.headers.get_all("X-Device-ID", [])
        if len(auth) != 1 or len(ids) != 1:
            raise AccessDenied()
        match = re.fullmatch(r"(?i:Bearer) ([A-Za-z0-9_-]{43})", auth[0])
        if not match or not re.fullmatch(r"[1-9][0-9]{0,18}", ids[0]):
            raise AccessDenied()
        identity = int(ids[0]), match[1]
        self.server.runtime.authenticate(*identity)
        return identity

    def _body(self):
        if self.headers.get_all("Transfer-Encoding"):
            raise _HTTPError(400, "invalid request")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1 or (lengths and not re.fullmatch(r"[0-9]{1,10}", lengths[0])):
            raise _HTTPError(400, "invalid request")
        length = int(lengths[0]) if lengths else 0
        if length > MAX_BODY_BYTES:
            raise _HTTPError(413, "request too large")
        if self.command == "GET":
            if length:
                raise _HTTPError(400, "invalid request")
            return None
        if not lengths:
            raise _HTTPError(411, "content length required")
        types = self.headers.get_all("Content-Type", [])
        if (len(types) != 1 or types[0].split(";")[0].strip().lower() != "application/json"
                or self.headers.get_all("Content-Encoding")):
            raise _HTTPError(415, "JSON required")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise _HTTPError(400, "invalid request")
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant, parse_float=_finite_float)
        if not isinstance(body, dict):
            raise _HTTPError(400, "JSON object required")
        if "mac" in body and (not isinstance(body["mac"], str) or len(body["mac"]) > 64):
            raise _HTTPError(400, "invalid metadata")
        return body

    @staticmethod
    def _revision(qs):
        value = qs.get("rev", [None])[0]
        if value is None:
            return None
        if not re.fullmatch(r"(?:-1|0|[1-9][0-9]{0,18})", value):
            raise _HTTPError(400, "invalid revision")
        rev = int(value)
        if rev > 2**63 - 1:
            raise _HTTPError(400, "invalid revision")
        return rev

    def _dispatch(self):
        if len(self.path) > 2048:
            raise _HTTPError(414, "request target too long")
        url = urlsplit(self.path)
        if url.scheme or url.netloc or url.fragment:
            raise _HTTPError(400, "invalid request target")
        route = url.path.removeprefix("/api/v1/device/")
        if url.path != "/api/v1/device/" + route or route not in ROUTES:
            raise _HTTPError(404, "not found")
        if self.command != ROUTES[route]:
            raise _HTTPError(405, "method not allowed")
        # Admission auth before parsing a body, registering a waiter, or side effects.
        device_id, token = self._identity()
        qs = parse_qs(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=20)
        allowed = ({"rev", "t"} | LEGACY_QUERY if route == "wait" else
                   {"rev"} | LEGACY_QUERY if route == "sync" else
                   {"rev"} if route == "market" else set())
        if not set(qs) <= allowed or any(len(values) != 1 for values in qs.values()):
            raise _HTTPError(400, "invalid query")
        body = self._body()
        self._read_deadline.cancel()
        if self._read_expired.is_set():
            raise _HTTPError(408, "request timeout")
        if self.server.stopping.is_set():
            raise WaitCancelled()
        runtime = self.server.runtime
        if route == "sync":
            return runtime.sync(device_id, token, self._revision(qs), max_bytes=MAX_RESPONSE_BYTES,
                                cancel=self.server.stopping)
        if route == "market":
            return runtime.market(device_id, token, self._revision(qs), max_bytes=MAX_RESPONSE_BYTES)
        if route == "wait":
            value = qs.get("t", ["25"])[0]
            if len(value) > 16 or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value):
                raise _HTTPError(400, "invalid wait duration")
            timeout = float(value)
            if not 0 <= timeout <= 28:
                raise _HTTPError(400, "invalid wait duration")
            rev = self._revision(qs)
            with self.server.wait_slot(device_id):
                return runtime.wait(device_id, token, rev, timeout=timeout,
                                    poll_interval=self.server.poll_interval,
                                    cancel=self.server.stopping, max_bytes=MAX_RESPONSE_BYTES)
        if route == "heartbeat":
            if not set(body) <= {"rssi", "mac"} or "rssi" not in body:
                raise _HTTPError(400, "invalid heartbeat")
            runtime.heartbeat(device_id, token, body["rssi"])
        else:
            if not set(body) <= {"type", "page", "mac"}:
                raise _HTTPError(400, "invalid event")
            event, page = body.get("type"), body.get("page")
            if (not isinstance(event, str) or not isinstance(page, str)
                    or not 0 < len(page) <= 64):
                raise _HTTPError(400, "invalid event")
            if event == "page_change":
                runtime.page_event(device_id, token, page)
            elif event in {"boot", "face_change", "ota_ok"} or re.fullmatch(r"ota_fail_[0-9]{1,3}", event):
                # Legacy informational events are acknowledged, not generic writes.
                runtime.authenticate(device_id, token)
            else:
                raise _HTTPError(400, "unsupported event")
        return {"ok": True}

    def _handle(self):
        try:
            try:
                payload, status = self._dispatch(), 200
            except AccessDenied:
                payload, status = {"ok": False, "error": "device access denied"}, 401
            except PayloadTooLarge:
                payload, status = {"ok": False, "error": "payload unavailable"}, 503
            except WaitCancelled:
                payload, status = {"ok": False, "error": "server stopping"}, 503
            except _HTTPError as error:
                payload, status = {"ok": False, "error": error.message}, error.status
            except (ValueError, RecursionError):
                payload, status = {"ok": False, "error": "invalid request"}, 400
            except (sqlite3.Error, PermissionError):
                # Storage fail-closed errors may contain local paths. Keep them
                # out of both the wire response and the server traceback log.
                # AccessDenied is handled above as the uniform credential 401.
                payload, status = {"ok": False, "error": "storage unavailable"}, 503
            except TimeoutError:
                payload, status = {"ok": False, "error": "request timeout"}, 408
            self._reply(status, payload)
        except (ConnectionError, TimeoutError):
            # Response loss never requeues a command or implies execution success.
            self.close_connection = True

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _handle


class _CandidateServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, runtime, context, max_waiters, per_device, poll_interval, read_timeout):
        self.runtime, self.tls_context = runtime, context
        self.max_waiters, self.per_device = max_waiters, per_device
        self.poll_interval = poll_interval
        self.read_timeout = read_timeout
        self.stopping = threading.Event()
        self._wait_lock = threading.Lock()
        self._waiting = {}
        self._connections = threading.BoundedSemaphore(32)
        super().__init__(address, _Handler)

    @property
    def active_waits(self):
        with self._wait_lock:
            return sum(self._waiting.values())

    @contextmanager
    def wait_slot(self, device_id):
        with self._wait_lock:
            current = self._waiting.get(device_id, 0)
            if current >= self.per_device or sum(self._waiting.values()) >= self.max_waiters:
                raise _HTTPError(429, "too many waiters")
            self._waiting[device_id] = current + 1
        try:
            yield
        finally:
            with self._wait_lock:
                self._waiting[device_id] -= 1
                if not self._waiting[device_id]:
                    del self._waiting[device_id]

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(self.read_timeout)
        return request, address

    def process_request(self, request, address):
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self._connections.release()

    def finish_request(self, request, address):
        if self.tls_context is None:
            return super().finish_request(request, address)
        # Handshake in the bounded worker, not the accept loop: a stalled client
        # cannot block all other devices. The socket has a finite timeout above.
        try:
            with self.tls_context.wrap_socket(request, server_side=True) as secure:
                self.RequestHandlerClass(secure, address, self)
        except (ssl.SSLError, ConnectionError, TimeoutError):
            pass

    def shutdown(self):
        self.stopping.set()
        super().shutdown()

    def server_close(self):
        self.stopping.set()
        super().server_close()


def make_server(runtime, *, address=("127.0.0.1", 0), ssl_context=None,
                max_waiters=8, max_waiters_per_device=2, poll_interval=0.05, read_timeout=3):
    """Construct (but do not start) a bounded loopback test server.

    Plain HTTP is allowed only for local synthetic tests. The optional SSLContext
    enables host TLS tests; it does not configure firmware, a reverse proxy, or PG.
    """
    if not ipaddress.IPv4Address(address[0]).is_loopback:
        raise ValueError("candidate server requires an IPv4 loopback address")
    if (type(address[1]) is not int or not 0 <= address[1] <= 65535
            or type(max_waiters) is not int or not 1 <= max_waiters <= 16
            or type(max_waiters_per_device) is not int
            or not 1 <= max_waiters_per_device <= max_waiters
            or type(poll_interval) not in (int, float) or not math.isfinite(poll_interval)
            or not 0 < poll_interval <= 1
            or type(read_timeout) not in (int, float) or not math.isfinite(read_timeout)
            or not 0 < read_timeout <= 10):
        raise ValueError("invalid candidate server configuration")
    if ssl_context is not None and ssl_context.protocol != ssl.PROTOCOL_TLS_SERVER:
        raise ValueError("a server TLS context is required")
    return _CandidateServer(address, runtime, ssl_context, max_waiters,
                            max_waiters_per_device, poll_interval, read_timeout)

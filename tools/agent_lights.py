#!/usr/bin/env python3
"""Pair Claude Code and Codex hook events with a TF-X1 display."""
import argparse
from contextlib import closing
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import webbrowser
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

HOME = Path(os.environ.get("TFX1_AGENT_HOME", Path.home() / ".tfx1-agent")).resolve()
PORTAL = "https://altermater.spotairpod.com"
WAIT_TOOLS = {"askuserquestion", "exitplanmode", "request_user_input"}
WAIT_NOTICES = {"permission_prompt", "elicitation_dialog", "question", "input_required"}
EVENTS = {
    "claude": ("UserPromptSubmit", "PreToolUse", "PermissionRequest", "Notification", "PostToolUse",
               "PostToolUseFailure", "Stop", "StopFailure", "Interrupt", "SessionEnd", "Elicitation", "ElicitationResult"),
    "codex": ("UserPromptSubmit", "PreToolUse", "PermissionRequest", "PostToolUse", "Stop", "Interrupt", "SessionEnd"),
}


def database():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(HOME / "states.sqlite3", timeout=0.25, isolation_level="IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, state TEXT, target TEXT,"
               "turn TEXT, updated REAL)")
    return db


def event_value(source, payload):
    if not isinstance(payload, dict):
        return None
    event = payload.get("hook_event_name")
    session = payload.get("session_id")
    if event not in EVENTS[source] or not isinstance(session, str) or not 1 <= len(session) <= 256:
        return None
    session = hashlib.sha256((source + ":" + session).encode("utf-8", "replace")).hexdigest()
    turn = payload.get("turn_id")
    turn = hashlib.sha256(turn.encode("utf-8", "replace")).hexdigest() if isinstance(turn, str) else ""
    tool = payload.get("tool_name")
    tool = re.split(r"[./]|__", tool)[-1].lower()[:64] if isinstance(tool, str) else ""
    if event in ("Elicitation", "ElicitationResult"):
        marker = payload.get("elicitation_id") or payload.get("mcp_server_name")
        tool = "elicitation:" + hashlib.sha256(str(marker).encode("utf-8", "replace")).hexdigest()
    if event == "Notification" and payload.get("notification_type") not in WAIT_NOTICES:
        return None
    return session, turn, event, tool


def transition(previous, turn, event, tool):
    state, target, prior_turn = previous or ("idle", "", "")
    if event == "UserPromptSubmit":
        return "working", "", turn
    if turn and prior_turn and turn != prior_turn and event != "SessionEnd":
        return None
    if event in ("SessionEnd", "Interrupt", "StopFailure"):
        return "idle", "", turn or prior_turn
    if event == "Stop":
        return ("done", "", turn or prior_turn) if state == "working" else None
    if event in ("Elicitation", "PermissionRequest") or (event == "PreToolUse" and tool in WAIT_TOOLS):
        return "waiting", tool, turn or prior_turn
    if event == "Notification":
        return ("waiting", "", turn or prior_turn) if state != "waiting" else None
    if event in ("PostToolUse", "PostToolUseFailure", "ElicitationResult"):
        if state == "waiting" and (not target or tool != target):
            return None
        return ("working", "", turn or prior_turn) if state in ("working", "waiting") or previous is None else None
    return ("working", "", turn or prior_turn) if state == "working" or previous is None else None


def record(source, payload, now=None):
    decoded = event_value(source, payload)
    if not decoded:
        return
    session, turn, event, tool = decoded
    now = time.time() if now is None else now
    with closing(database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT state,target,turn FROM sessions WHERE id=?", (session,)).fetchone()
        updated = transition(previous, turn, event, tool)
        if updated:
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?)", (session, *updated, now))
        db.execute("DELETE FROM sessions WHERE updated<?", (now - 8 * 3600,))
        db.execute("DELETE FROM sessions WHERE id NOT IN (SELECT id FROM sessions ORDER BY updated DESC LIMIT 128)")


def recent_status(now=None):
    now = time.time() if now is None else now
    with closing(database()) as db:
        rows = db.execute("SELECT state,updated FROM sessions WHERE updated>=?", (now - 8 * 3600,)).fetchall()
    active = {state for state, updated in rows if state != "done" or updated >= now - 90}
    return next((state for state in ("waiting", "working", "done") if state in active), "idle"), bool(rows)


def aggregate(now=None):
    return recent_status(now)[0]


def atomic_write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def origin(value):
    parts = urlsplit(value)
    if parts.username or parts.password or not parts.hostname or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("Enter an HTTPS portal origin, without a path.")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")):
        raise ValueError("Use HTTPS for a remote portal.")
    return value.rstrip("/")


def pairing(mac, server):
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac, re.I):
        raise ValueError("Enter the MAC shown in Device Overview.")
    endpoint = origin(server)
    token = getpass.getpass("Paste the pairing token and press Enter (hidden): ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise ValueError("The pairing token is invalid.")
    return {"server": endpoint, "mac": mac.upper(), "token": token}


def save_pairing(config):
    atomic_write(HOME / "pairing.json", json.dumps(config).encode())


def configure(args):
    save_pairing(pairing(args.mac, args.server))
    print("Pairing saved locally. Run the relay after installing the hooks.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, url):
        return None


def post(config, path, data):
    server = origin(config["server"])
    handlers = [NoRedirect()]
    if server.startswith("http:"):
        handlers.append(ProxyHandler({}))
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + config["token"],
               "User-Agent": "AlterMater-TFX1-Relay/1.0"}
    request = Request(server + "/api/v1/agent/" + path, headers=headers, data=json.dumps(data).encode())
    with build_opener(*handlers).open(request, timeout=6) as response:
        raw = response.read(65536)
        return json.loads(raw) if raw else None


def send(config, state, nearby=(), recent_events=None):
    if config.get("mode") == "desktop":
        body = {"nearby": list(nearby), "state": state}
        if recent_events is not None:
            body["has_recent_events"] = recent_events
        return post(config, "desktop/status", body)
    return post(config, "status", {"mac": config["mac"], "state": state})


def nearby_displays():
    nonce = secrets.token_hex(16).encode("ascii")
    probe = b"TFX1-DISCOVER " + nonce
    signature = b"TFX1-HERE " + nonce + b" "
    sockets = []
    found = set()
    try:
        try:
            interfaces = {addr[4][0] for addr in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
        except OSError:
            interfaces = set()
        for address in sorted(interfaces or {"0.0.0.0"}):
            if address.startswith("127."):
                continue
            conn = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                conn.bind((address, 0))
                sockets.append(conn)
            except OSError:
                conn.close()
        for _ in range(2):
            active = []
            for conn in sockets:
                try:
                    conn.sendto(probe, ("255.255.255.255", 42175))
                    active.append(conn)
                except OSError:
                    continue
            deadline = time.monotonic() + .4
            while active and time.monotonic() < deadline and len(found) < 32:
                try:
                    ready, _, _ = select.select(active, [], [], max(0, deadline - time.monotonic()))
                except OSError:
                    break
                for conn in ready:
                    try:
                        payload, _ = conn.recvfrom(128)
                    except OSError:
                        continue
                    mac = payload[len(signature):]
                    if payload.startswith(signature) and re.fullmatch(rb"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
                        found.add(mac.decode("ascii"))
        return tuple(sorted(found)[:32])
    finally:
        for conn in sockets:
            conn.close()


class PairingRejected(ValueError):
    pass


def run():
    config = json.loads((HOME / "pairing.json").read_bytes())
    previous, next_send, next_discovery, nearby = None, 0.0, 0.0, ()
    try:
        while True:
            now = time.monotonic()
            status, recent_events = recent_status()
            if config.get("mode") == "desktop" and now >= next_discovery:
                nearby = nearby_displays()
                next_discovery = time.monotonic() + 9
            event = (status, nearby, recent_events)
            if now >= next_send or event != previous:
                try:
                    send(config, *event)
                    previous, next_send = event, time.monotonic() + 12
                except HTTPError as error:
                    if error.code in (401, 403):
                        raise PairingRejected("Pairing expired or was revoked. Create a new token.") from None
                    time.sleep(15 if error.code == 429 else 4)
                except OSError:
                    time.sleep(4)
            time.sleep(1)
    except KeyboardInterrupt:
        try:
            send(config, "idle")
        except OSError:
            pass


def hook_file(agent):
    if agent == "claude":
        return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "settings.json"
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "hooks.json"


def hook_command(agent, helper):
    if os.name == "nt" and agent == "codex":
        launcher = "py -3" if shutil.which("py") else "python"
        return f'{launcher} "{helper.as_posix()}" tfx1-hook {agent}'
    return shlex.join([Path(sys.executable).as_posix(), helper.as_posix(), "tfx1-hook", agent])


def relay_hook(entry, agent, helper):
    if not isinstance(entry, dict) or set(entry) != {"hooks"}:
        return False
    hooks = entry["hooks"]
    if not isinstance(hooks, list) or len(hooks) != 1:
        return False
    hook = hooks[0]
    if not isinstance(hook, dict) or set(hook) != {"type", "command"} or hook["type"] != "command":
        return False
    try:
        args = shlex.split(hook["command"]) if isinstance(hook["command"], str) else []
    except ValueError:
        return False
    if args[-3:] != [helper.as_posix(), "tfx1-hook", agent] or len(args) not in (4, 5):
        return False
    launcher = Path(args[0]).stem.lower()
    return (launcher == "py" and args[1:-3] == ["-3"]) or (
        len(args) == 4 and re.fullmatch(r"python(?:[0-9.]+)?", launcher) is not None)


def install(agent, remove=False):
    helper = HOME / "agent_lights.py"
    path = hook_file(agent)
    old = path.read_bytes() if path.is_file() else b"{}"
    data = json.loads(old.decode("utf-8-sig"))
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict) or any(not isinstance(hooks.get(name, []), list) for name in EVENTS[agent]):
        raise ValueError("The existing hook config uses an unsupported format.")
    command = hook_command(agent, helper)
    entry = {"hooks": [{"type": "command", "command": command}]}
    changed = False
    for event in EVENTS[agent]:
        entries = hooks.get(event, [])
        keep = [existing for existing in entries
                if existing != entry and not (os.name == "nt" and relay_hook(existing, agent, helper))]
        if not remove:
            keep.append(entry)
        if keep != entries:
            changed = True
            if keep:
                hooks[event] = keep
            else:
                hooks.pop(event, None)
    if not remove:
        atomic_write(helper, Path(__file__).read_bytes())
    if changed:
        if path.exists():
            atomic_write(path.with_name(f"{path.name}.tfx1-{time.time_ns()}.bak"), old)
        atomic_write(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())
    print(f"{agent}: {'removed' if remove else 'installed'} TF-X1 hooks")


def pair_with_portal():
    config = {"server": PORTAL, "mode": "desktop", "token": secrets.token_urlsafe(32)}
    pairing_request = post(config, "desktop/start", {})
    request = pairing_request["request"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", request):
        raise ValueError("The server returned an invalid pairing request.")
    url = f"{PORTAL}/#agent-lights?request={request}"
    print("Finish pairing in the browser. Select Pair this computer.")
    if not webbrowser.open(url):
        print(url)
    deadline = time.monotonic() + min(300, pairing_request["expires_in"])
    while time.monotonic() < deadline:
        try:
            result = post(config, "desktop/exchange", {"request": request})
        except HTTPError as error:
            if error.code not in (429, 502, 503, 504):
                raise ValueError("Pairing expired. Reopen the relay and try again.") from error
        except OSError:
            pass
        else:
            if result.get("paired") is True:
                save_pairing(config)
                print("Computer paired.")
                return
        time.sleep(2)
    raise ValueError("Pairing timed out. Reopen the relay and try again.")


def register_windows_launcher():
    import winreg

    helper = HOME / "agent_lights.py"
    key = r"Software\Classes\tfx1-agent"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as root:
        winreg.SetValueEx(root, "", 0, winreg.REG_SZ, "URL:TF-X1 Agent Status Lights")
        winreg.SetValueEx(root, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\shell\open\command") as command:
        value = f'"{sys.executable}" -I "{helper}" windows-setup --uri "%1"'
        winreg.SetValueEx(command, "", 0, winreg.REG_SZ, value)


def windows_setup(repair, uri=None):
    if os.name != "nt":
        raise ValueError("This launcher requires Windows. Use the configure, install, and run commands.")
    if uri is not None and uri not in ("tfx1-agent://connect", "tfx1-agent://connect/"):
        raise ValueError("Unrecognized TF-X1 launcher link.")
    import msvcrt

    HOME.mkdir(parents=True, exist_ok=True)
    with (HOME / "desktop-relay.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("The desktop relay is already open. Use its existing window.") from None
        saved = HOME / "pairing.json"
        if repair or not saved.is_file() or json.loads(saved.read_bytes()).get("mode") != "desktop":
            pair_with_portal()
        for agent in EVENTS:
            install(agent)
        if uri is None:
            register_windows_launcher()
        print("\nRelay running. Keep this window open. Press Ctrl+C to stop.")
        print("Codex: open Settings > Hooks and review and trust the TF-X1 hooks before a new turn.")
        print("Restart Claude Code if it was running when you installed the hooks.")
        try:
            run()
        except PairingRejected:
            print("\nDesktop relay disconnected. Open the launcher to pair again.")
            pair_with_portal()
            print("Relay running. Press Ctrl+C to stop.")
            run()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    pair = commands.add_parser("configure")
    pair.add_argument("--server", default=PORTAL)
    pair.add_argument("--mac", required=True)
    for action in ("install", "uninstall", "tfx1-hook"):
        sub = commands.add_parser(action)
        sub.add_argument("agent", choices=EVENTS)
    commands.add_parser("run")
    commands.add_parser("status")
    windows = commands.add_parser("windows-setup")
    windows.add_argument("--repair", action="store_true")
    windows.add_argument("--uri")
    args = parser.parse_args()
    if args.action == "tfx1-hook":
        try:
            payload = json.loads(sys.stdin.buffer.read(1024 * 1024 + 1))
            record(args.agent, payload)
            if args.agent == "codex" and isinstance(payload, dict) and payload.get("hook_event_name") == "Stop":
                print("{}")
        except (OSError, sqlite3.Error, ValueError):
            if args.agent == "codex":
                print("{}")
        return
    try:
        if args.action == "configure":
            configure(args)
        elif args.action in ("install", "uninstall"):
            install(args.agent, args.action == "uninstall")
        elif args.action == "run":
            run()
        elif args.action == "windows-setup":
            windows_setup(args.repair, args.uri)
        else:
            print(aggregate())
    except (KeyboardInterrupt, EOFError):
        print("\nSetup canceled.")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

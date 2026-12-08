"""Enroll one TF-X1 at the factory, or register its fingerprint on the server."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import device_access


def load_or_create(path, mac):
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["mac"] != mac:
            raise ValueError("key file is for a different device")
        device_access.digest(record["key"])
        return record["key"]
    key = secrets.token_hex(32)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump({"mac": mac, "key": key}, file)
        file.flush()
        os.fsync(file.fileno())
    return key


def exchange(port, request, prefix):
    port.write(request.encode("ascii") + b"\n")
    until = time.monotonic() + 5
    while time.monotonic() < until:
        line = port.readline(256).decode("ascii", "ignore").strip()
        if line.startswith(prefix):
            return line
    raise TimeoutError("device did not acknowledge the provisioning protocol")


def enroll(port, mac, key_file):
    port.reset_input_buffer()
    for attempt in range(9):
        try:
            identity = exchange(port, "PROVISION:ID", "PROVISION:ID=")
            break
        except TimeoutError:
            if attempt == 8:
                raise
    if identity != "PROVISION:ID=" + mac:
        raise ValueError("connected device differs from expected MAC")
    key = load_or_create(key_file, mac)
    if exchange(port, "PROVISION:KEY=" + key, "PROVISION:") != "PROVISION:OK":
        raise ValueError("device did not accept the key; retain its original key file")
    return device_access.digest(key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    write = commands.add_parser("enroll")
    write.add_argument("--port", required=True)
    write.add_argument("--key-file", type=Path, required=True)
    register = commands.add_parser("register")
    register.add_argument("--fingerprint", required=True)
    legacy = commands.add_parser("allow-legacy")
    for command in (register, legacy):
        command.add_argument("--state-dir", required=True, type=Path)
    for command in (write, register, legacy):
        command.add_argument("--mac", required=True, type=str.upper)
    args = parser.parse_args()
    device_access.stem(args.mac)
    if args.action == "enroll":
        import serial
        with serial.Serial(args.port, 115200, timeout=0.25, write_timeout=3) as port:
            print(args.mac, "SHA-256", enroll(port, args.mac, args.key_file))
    else:
        device_access.register(args.state_dir / "device-keys", args.mac, getattr(args, "fingerprint", None))
        print(args.mac, args.action, "OK")


if __name__ == "__main__":
    main()

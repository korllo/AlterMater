"""Factory-provisioned devices. Registry files contain digests only."""
import hashlib
import hmac
import os
from pathlib import Path
import re
import tempfile


def stem(mac):
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
        raise ValueError("expected a canonical device MAC")
    return mac.replace(":", "")


def digest(key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("expected a 32-byte lowercase hex key")
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def setup_pairing_code(key, *, short=False):
    """Match the locally displayed code, including the legacy six-character format."""
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("expected a 32-byte lowercase hex key")
    label = b"TF-X1 setup pairing v2" if short else b"TF-X1 setup pairing v1"
    digest_bytes = hmac.digest(key.encode("ascii"), label, "sha256")
    value = int.from_bytes(digest_bytes[:4], "big")
    if short:
        code = []
        for _ in range(4):
            value, digit = divmod(value, 26)
            code.append(chr(ord("A") + digit))
        return "".join(reversed(code))
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(alphabet[(value >> shift) & 31] for shift in (27, 22, 17, 12, 7, 2))


def authorized(directory, mac, key):
    path = Path(directory) / stem(mac)
    try:
        expected = path.with_suffix(".sha256").read_text("ascii").strip()
    except FileNotFoundError:
        return key is None and path.with_suffix(".legacy").is_file()
    except (OSError, UnicodeError):
        return False
    try:
        return bool(re.fullmatch("[0-9a-f]{64}", expected)) and hmac.compare_digest(expected, digest(key))
    except ValueError:
        return False


def register(directory, mac, fingerprint=None):
    directory = Path(directory)
    name = stem(mac)
    if fingerprint is not None and not re.fullmatch("[0-9a-f]{64}", fingerprint):
        raise ValueError("invalid SHA-256 fingerprint")
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = directory / (name + (".sha256" if fingerprint else ".legacy"))
    value = ((fingerprint or "legacy") + "\n").encode("ascii")
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(value)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        # Link only after the complete record is on disk. Concurrent operators
        # cannot overwrite a different key, and readers never see partial data.
        try:
            os.link(temp, target)
        except FileExistsError:
            if target.read_bytes() != value:
                raise ValueError("device already has a different fingerprint")
        if fingerprint:
            (directory / (name + ".legacy")).unlink(missing_ok=True)
        elif (directory / (name + ".sha256")).exists():
            target.unlink(missing_ok=True)
            raise ValueError("provisioned device cannot use legacy access")
    finally:
        temp.unlink(missing_ok=True)

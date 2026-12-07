"""Validate an ESP32-S3 app image, then atomically release a manifest in a local directory."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile

VERSION = re.compile(r"tfx1-(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
MARKER = b"TFX1_RELEASE="


def version_key(version):
    match = VERSION.fullmatch(version)
    if match is None:
        raise ValueError("expected canonical version tfx1-N.N.N")
    return tuple(map(int, match.groups()))


def validate(image, version):
    if (not 64 <= len(image) <= 0x330000 or image[0] != 0xE9 or not 1 <= image[1] <= 16
            or image[12:14] != b"\x09\x00" or image[23] != 1
            or image[32:36] != struct.pack("<I", 0xABCD5432)):
        raise ValueError("expected an ESP32-S3 application image with an appended SHA-256")
    offset = 24
    checksum = 0xEF
    for _ in range(image[1]):
        if offset + 8 > len(image):
            raise ValueError("truncated segment header")
        length = struct.unpack_from("<I", image, offset + 4)[0]
        offset += 8
        if length > len(image) - offset:
            raise ValueError("truncated segment")
        for byte in memoryview(image)[offset:offset + length]:
            checksum ^= byte
        offset += length
    end = (offset + 16) & ~15
    if (len(image) != end + 32 or image[end - 1] != checksum
            or hashlib.sha256(image[:end]).digest() != image[end:]):
        raise ValueError("invalid image length, checksum or SHA-256 trailer")
    if image.count(MARKER) != 1 or MARKER + version.encode("ascii") + b"\0" not in image:
        raise ValueError("release marker in image differs from the requested version")


@contextmanager
def publication_lock(directory):
    with (directory / ".release.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # closing the descriptor releases the lock, including after a crash


def atomic_write(target, data):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        path = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            path.unlink(missing_ok=True)
            raise
    try:
        path.chmod(0o644)
        os.replace(path, target)
    finally:
        path.unlink(missing_ok=True)


def publish(binary, version, directory):
    key = version_key(version)
    image = binary.read_bytes()
    validate(image, version)
    digest = hashlib.sha256(image).hexdigest()
    manifest = {"version": version, "size": len(image), "sha256": digest,
                "url": f"/firmware/{digest}.bin"}
    directory.mkdir(parents=True, exist_ok=True)
    with publication_lock(directory):
        pointer = directory / "manifest.json"
        previous = None
        if pointer.exists():
            previous = json.loads(pointer.read_text(encoding="utf-8"))
        elif (directory / "tfx1.bin").exists():
            previous = {"version": (directory / "version.txt").read_text().strip(),
                        "sha256": hashlib.sha256((directory / "tfx1.bin").read_bytes()).hexdigest()}
        if previous is not None:
            old = version_key(previous["version"])
            if key < old or (key == old and previous["sha256"] != digest):
                raise ValueError("release would overwrite a version or downgrade it")
        immutable = directory / f"{digest}.bin"
        if immutable.exists():
            if immutable.read_bytes() != image:
                raise ValueError("existing immutable artifact has different bytes")
        else:
            atomic_write(immutable, image)
        atomic_write(pointer, (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
        if os.name != "nt":
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(publish(args.binary, args.version, args.output), indent=2))

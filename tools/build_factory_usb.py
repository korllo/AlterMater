"""Package a blank-flash TF-X1 image and the Windows USB installer."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from prepare_ota import validate

FLASH_BYTES = 8 * 1024 * 1024
BOOTLOADER_SHA = "498031444695367d9af10f75f7c8c060e2237c39879eac287223dd4b4c1077fe"
BOOT_SEED_SHA = "f94c5d786a7a8fab06ac5d10e33bf37711a6697636dc037559ea19cc410a17f0"
ESPTOOL_SHA = "ef0522120afb5e8e673d68726c32e0de416990fc62dc313191721edeb0a74fc6"
ESPTOOL_SOURCE_SHA = "74067faf6837f18af7acf6e61e0b9a4c0851bcc58a06ea846b14e5f30c000ecd"
PARTITIONS = (
    (1, 2, 0x9000, 0x5000, "nvs"),
    (1, 0, 0xE000, 0x2000, "otadata"),
    (0, 0x10, 0x10000, 0x330000, "app0"),
    (0, 0x11, 0x340000, 0x330000, "app1"),
    (1, 0x82, 0x670000, 0x180000, "spiffs"),
    (1, 3, 0x7F0000, 0x10000, "coredump"),
)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def verify_partitions(data):
    if len(data) != 0xC00:
        raise ValueError("Expected a 3072-byte ESP32-S3 partition table")
    entry_struct = struct.Struct("<HBBII16sI")
    for position, expected in enumerate(PARTITIONS):
        magic, kind, subtype, start, size, name, flags = entry_struct.unpack_from(data, 32 * position)
        record = (kind, subtype, start, size, name.rstrip(b"\0").decode("ascii"))
        if magic != 0x50AA or record != expected or flags != 0:
            raise ValueError(f"Unexpected partition {expected[-1]}")
    tail = 32 * len(PARTITIONS)
    checksum = hashlib.md5(data[:tail], usedforsecurity=False).digest()
    if data[tail:tail + 32] != b"\xeb\xeb" + b"\xff" * 14 + checksum or any(
        byte != 0xFF for byte in data[tail + 32:]
    ):
        raise ValueError("Partition table checksum or padding does not match")


def merge(build, boot_seed):
    """Keep factory parts separate from the app-only OTA artifact."""
    app = (build / "tfx1.ino.bin").read_bytes()
    boot = (build / "tfx1.ino.bootloader.bin").read_bytes()
    partitions = (build / "tfx1.ino.partitions.bin").read_bytes()
    seed = boot_seed.read_bytes()
    header = (ROOT / "firmware" / "tfx1" / "config.h").read_text(encoding="utf-8")
    version = re.search(r'^#define FW_VERSION "(tfx1-[0-9]+\.[0-9]+\.[0-9]+)"$', header, re.MULTILINE)[1]
    validate(app, version)
    verify_partitions(partitions)
    if digest(boot) != BOOTLOADER_SHA or digest(seed) != BOOT_SEED_SHA:
        raise ValueError("Use the bootloader and OTA selection seed verified on TF-X1")
    merged = bytearray(b"\xff" * FLASH_BYTES)
    for offset, content in ((0, boot), (0x8000, partitions), (0xE000, seed), (0x10000, app)):
        merged[offset:offset + len(content)] = content
    manifest = {"version": version, "chip": "esp32s3", "flash_bytes": FLASH_BYTES,
                "partition_sha256": digest(partitions), "bootloader_sha256": digest(boot),
                "application_sha256": digest(app), "image_sha256": digest(merged)}
    return merged, manifest


def vendor_files(archive, source):
    if digest(archive.read_bytes()) != ESPTOOL_SHA:
        raise ValueError("Espressif Windows release archive failed SHA-256 verification")
    if digest(source.read_bytes()) != ESPTOOL_SOURCE_SHA:
        raise ValueError("Espressif source archive failed SHA-256 verification")
    with zipfile.ZipFile(archive) as vendor:
        executable, = (name for name in vendor.namelist() if Path(name).name.lower() == "esptool.exe")
        exe = vendor.read(executable)
    if exe[:2] != b"MZ":
        raise ValueError("The Espressif asset does not contain a Windows executable")
    with tarfile.open(source) as vendor_source:
        license_text = vendor_source.extractfile("esptool-5.2.0/LICENSE").read()
        vendor_source.getmember("esptool-5.2.0/esptool/__init__.py")
    return exe, license_text


def package(args):
    image, manifest = merge(args.build, args.boot_seed)
    exe, license_text = vendor_files(args.esptool_archive, args.esptool_source)
    manifest.update(esptool="5.2.0", esptool_sha256=digest(exe))
    scripts = ROOT / "firmware" / "factory-usb"
    with zipfile.ZipFile(args.output, "x", zipfile.ZIP_DEFLATED) as out:
        for name in ("Flash-TF-X1.bat", "Verify-TF-X1.bat", "Flash-TF-X1.ps1", "START-HERE.txt"):
            text = (scripts / name).read_text(encoding="utf-8")
            encoding = "utf-8-sig" if name.endswith(".txt") else "utf-8"
            out.writestr(name, text.replace("\n", "\r\n").encode(encoding))
        out.writestr("TFX1-Factory.bin", image)
        out.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        out.writestr("esptool.exe", exe)
        out.writestr("esptool-LICENSE.txt", license_text)
        out.write(args.esptool_source, "source/esptool-v5.2.0.tar.gz", zipfile.ZIP_STORED)
    print(f"{args.output}: {manifest['version']} factory SHA-256 {manifest['image_sha256']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "boot-seed", "esptool-archive", "esptool-source", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    package(parser.parse_args())


if __name__ == "__main__":
    main()

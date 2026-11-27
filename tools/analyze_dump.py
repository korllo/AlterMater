#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分析 TF-X1 原厂固件 dump：分区表 + 可读字符串（含中文）

用法: python analyze_dump.py backup/tf-x1-full-8mb.bin
"""

import os
import re
import struct
import sys

PART_MAGIC = b"\xaa\x50"
PART_TYPES = {0: "app", 1: "data"}
PART_SUBTYPES = {
    0x00: "factory", 0x10: "ota_0", 0x11: "ota_1", 0x20: "test",
    0x00 + 0x100: "", 0x81: "nvs", 0x82: "phy", 0x83: "spiffs",
    0x80: "ota", 0x01: "phy",
}


def parse_partitions(data):
    out = []
    base = 0x8000
    for i in range(95):
        off = base + i * 32
        if off + 32 > len(data):
            break
        magic = data[off:off + 2]
        if magic != PART_MAGIC:
            break
        ptype, psub, poff, psize = struct.unpack("<BBII", data[off + 2:off + 12])
        label = data[off + 12:off + 28].split(b"\x00")[0].decode("ascii", "ignore")
        flags = struct.unpack("<I", data[off + 28:off + 32])[0]
        out.append({"label": label, "type": ptype, "sub": psub,
                    "offset": poff, "size": psize, "flags": flags})
    return out


def extract_strings(blob, min_len=4):
    """同时尝试 UTF-8 与 GBK，抓可读文本"""
    results = []
    # 用正则切出可打印连续段
    for m in re.finditer(rb"(?:[\x20-\x7e]|[\xe4-\xe9][\x80-\xbf]{2}){%d,}" % min_len, blob):
        raw = m.group()
        try:
            s = raw.decode("utf-8")
            if sum(1 for c in s if c.isprintable()) / max(1, len(s)) > 0.9:
                results.append((m.start(), s))
        except UnicodeDecodeError:
            continue
    # GBK 中文段
    for m in re.finditer(rb"(?:[\xb0-\xf7][\xa1-\xfe]|[\x20-\x7e]){%d,}" % min_len, blob):
        raw = m.group()
        try:
            s = raw.decode("gbk")
            cn = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
            if cn >= 2:
                results.append((m.start(), s))
        except UnicodeDecodeError:
            continue
    results.sort(key=lambda x: x[0])
    seen, uniq = set(), []
    for off, s in results:
        key = s.strip()
        if key and key not in seen:
            seen.add(key)
            uniq.append((off, s))
    return uniq


def main():
    if len(sys.argv) < 2:
        print("用法: python analyze_dump.py <dump.bin>")
        return
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()
    print(f"文件: {path}  大小: {len(data)/1048576:.2f} MB")

    parts = parse_partitions(data)
    print("\n=== 分区表 ===")
    print(f"{'label':<12}{'type':<8}{'sub':<8}{'offset':<12}{'size':<12}")
    for p in parts:
        print(f"{p['label']:<12}{p['type']:<8}{p['sub']:<8}0x{p['offset']:08x}  0x{p['size']:08x}")

    outdir = os.path.join(os.path.dirname(path), "strings")
    os.makedirs(outdir, exist_ok=True)

    for p in parts:
        seg = data[p["offset"]:p["offset"] + p["size"]]
        if not seg:
            continue
        strings = extract_strings(seg)
        out = os.path.join(outdir, f"{p['label']}.txt")
        with open(out, "w", encoding="utf-8") as f:
            for off, s in strings:
                f.write(f"0x{p['offset']+off:08x}\t{s}\n")
        print(f"  {p['label']:<12} 提取 {len(strings):>6} 条 -> {out}")

        hits = [s for _, s in strings if re.search(r"(GPIO|PIN|pin|TFT|touch|Touch|http|api|PAGE|SOUND|STATE|font|字库|固件|配网|天气|订阅|触摸|亮度)", s)]
        if hits:
            kw = os.path.join(outdir, f"{p['label']}.keyword.txt")
            with open(kw, "w", encoding="utf-8") as f:
                f.write("\n".join(hits[:400]))
            print(f"      ↳ 关键字命中 {len(hits)} 条 -> {kw}")


if __name__ == "__main__":
    main()

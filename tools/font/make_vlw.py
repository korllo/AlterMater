# -*- coding: utf-8 -*-
"""把 glyphs.json 组装成 TFT_eSPI 的 VLW 字体（大端），并输出 C 头文件。"""

import base64
import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
GLYPHS = os.path.join(ROOT, "glyphs.json")

SIZE = 16
ASCENT = 17
DESCENT = 4
NAME = "YaHei16"


def main():
    items = json.load(open(GLYPHS, encoding="ascii"))
    items.sort(key=lambda g: g[0])

    header = struct.pack(">IIIIii", len(items), 0x0B, SIZE, 0, ASCENT, DESCENT)

    records = bytearray()
    bitmaps = bytearray()
    for code, adv, w, h, dy, dx, b64 in items:
        records += struct.pack(">Iiiiiii", code, h, w, adv, dy, dx, 0)
        bitmaps += base64.b64decode(b64) if b64 else b""

    tail = bytearray()
    tail += bytes([4]) + b"Font" + b"\x00"
    tail += bytes([len(NAME)]) + NAME.encode("ascii")
    tail += bytes([1])

    blob = header + bytes(records) + bytes(bitmaps) + bytes(tail)
    total_kl = len(blob) / 1024
    print(f"glyphs={len(items)}  header={len(header)}  records={len(records)}  "
          f"bitmaps={len(bitmaps)}  total={total_kl:.0f} KB")

    out_h = os.path.join(ROOT, "font_main.h")
    with open(out_h, "w", encoding="ascii") as f:
        f.write("// Auto-generated from Microsoft YaHei 16px by tools/font/make_vlw.py\n")
        f.write(f"// glyphs={len(items)}  size={SIZE}  ascent={ASCENT}  descent={DESCENT}\n")
        f.write("#include <pgmspace.h>\n")
        f.write("const uint8_t FontMain[] PROGMEM = {\n")
        for i in range(0, len(blob), 24):
            chunk = blob[i:i + 24]
            f.write(",".join("0x%02X" % b for b in chunk))
            f.write(",\n")
        f.write("};\n")

    print(f"wrote {out_h}  ({os.path.getsize(out_h)/1024/1024:.1f} MB source)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

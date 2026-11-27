# -*- coding: utf-8 -*-
"""用生成的 VLW 字体渲染 240x240 效果图（纯 stdlib，自带 PNG 编码）。"""

import json
import os
import struct
import zlib

ROOT = os.path.dirname(os.path.abspath(__file__))
GLYPHS = os.path.join(ROOT, "glyphs.json")

W = H = 240
BG = (11, 15, 20)
FG = (230, 237, 243)
DIM = (139, 148, 158)
FAINT = (77, 87, 99)
ACC = (57, 208, 168)

SIZE, ASC, DESC = 16, 17, 4


class Font:
    def __init__(self):
        items = sorted(json.load(open(GLYPHS, encoding="ascii")), key=lambda g: g[0])
        self.g = {}
        import base64
        for code, adv, w, h, dy, dx, b64 in items:
            self.g[code] = (adv, w, h, dy, dx, base64.b64decode(b64) if b64 else b"")

    def raw_width(self, s):
        return sum(self.g.get(ord(c), (0,))[0] for c in s)

    def tok_width(self, s):
        return sum(self.g.get(ord(c), (0,))[0] for c in s)

    def width(self, s):
        total, words, cur = 0, 0, 0
        for ch in s:
            if ch == " ":
                if cur:
                    total += cur
                    words += 1
                    cur = 0
                continue
            cur += self.g.get(ord(ch), (0,))[0]
        if cur:
            total += cur
            words += 1
        return total + (words - 1) * 6 if words > 1 else total


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(BG * (w * h))

    def fill(self, x, y, w, h, color):
        for j in range(max(0, y), min(self.h, y + h)):
            row = j * self.w
            for i in range(max(0, x), min(self.w, x + w)):
                k = (row + i) * 3
                self.px[k:k + 3] = bytes(color)

    def blend(self, x, y, a, color):
        if a <= 0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        k = (y * self.w + x) * 3
        if a >= 255:
            self.px[k:k + 3] = bytes(color)
            return
        inv = 255 - a
        for c in range(3):
            self.px[k + c] = (color[c] * a + self.px[k + c] * inv) // 255

    def png(self, path):
        raw = bytearray()
        for j in range(self.h):
            raw.append(0)
            raw += self.px[j * self.w * 3:(j + 1) * self.w * 3]

        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

        png = b"\x89PNG\r\n\x1a\n"
        png += chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        png += chunk(b"IEND", b"")
        open(path, "wb").write(png)


def draw(cv, font, text, x, y, color, align="L"):
    """y 为文字块垂直中心（与固件 MC_DATUM 一致）。"""
    total = font.width(text)
    left = x if align == "L" else (x - total if align == "R" else x - total // 2)
    cx = left
    i = 0
    while i <= len(text):
        sp = text.find(" ", i)
        word = text[i:] if sp < 0 else text[i:sp]
        if word:
            wx = cx
            for ch in word:
                adv, w, h, dy, dx, b64 = font.g.get(ord(ch), (0, 0, 0, 0, 0, b""))
                if w and h:
                    top = y - (ASC + DESC) // 2 + ASC - dy   # 与 TFT_eSPI 一致
                    gx = wx + dx
                    for j in range(h):
                        for k in range(w):
                            a = b64[j * w + k]
                            cv.blend(gx + k, top + j, a, color)
                wx += adv
            cx += font.tok_width(word) + 6
        else:
            cx += 6
        if sp < 0:
            break
        i = sp + 1


def main():
    f = Font()
    cv = Canvas(W, H)

    # 日历页复刻
    cv.fill(0, 0, W, H, BG)
    draw(cv, f, "2026年11月", 16, 21, FG, "L")
    draw(cv, f, "周三", 224, 21, FAINT, "R")
    cv.fill(18, 40, 204, 1, (30, 39, 51))

    x0, cw, y0, ch = 20, 29, 68, 23
    for c, wd in enumerate("一二三四五六日"):
        draw(cv, f, wd, x0 + c * cw + cw // 2, 56, (57, 66, 79), "C")

    rows = [[0]*6 + [1], list(range(2, 9)), list(range(9, 16)),
            list(range(16, 23)), list(range(23, 30)), [30] + [0]*6]
    for r, row in enumerate(rows):
        for c, d in enumerate(row):
            if not d:
                continue
            cx = x0 + c * cw + cw // 2
            cy = y0 + r * ch + ch // 2
            if d == 18:
                for j in range(-10, 11):
                    for i in range(-10, 11):
                        if i * i + j * j <= 100:
                            cv.blend(cx + i, cy + j, 255, ACC)
                draw(cv, f, str(d), cx, cy, (4, 21, 15), "C")
            else:
                draw(cv, f, str(d), cx, cy, (77, 87, 99) if c >= 5 else FG, "C")

    # 文字样张
    draw(cv, f, "AQI 108", 224, 28, (219, 109, 40), "R")
    draw(cv, f, "湿度 69%", 120, 178, DIM, "C")
    draw(cv, f, "7° / 10°", 16, 208, DIM, "L")
    draw(cv, f, "11月18日 周三", 120, 220, FG, "C")
    draw(cv, f, "2 项未完成", 16, 232, DIM, "L")

    out = os.path.join(ROOT, "font_sample.png")
    cv.png(out)
    print("wrote", out)
    print("宽度校验: 2026年11月 =", f.width("2026年11月"),
          "| 11月18日 周三 =", f.width("11月18日 周三"),
          "| AQI 108 =", f.width("AQI 108"))


if __name__ == "__main__":
    main()

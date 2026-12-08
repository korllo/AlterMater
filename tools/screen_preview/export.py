# /// script
# dependencies = ["pillow==13.0.0"]
# ///
"""Compile TF-X1 UI with its TFT_eSPI sprite renderer and export native-size frames."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]
FW = ROOT / "firmware/tfx1"
PAGES = (
    ("clock-flip", "Flip"), ("clock-analog", "Analog"), ("clock-rings", "Rings"),
    ("clock-minimal", "Minimal"), ("clock-modular", "Modular"), ("clock-pixel", "Amber"),
    ("weather", "Weather"), ("calendar", "Calendar"), ("market", "Markets"),
    ("timer", "Focus"), ("todo", "Tasks"), ("agent", "Agent"),
)


def write_locale_header(path):
    payload = runpy.run_path(str(ROOT / "backend/core/i18n.py"))["device_payload"]("zh-CN")

    def literal(text):
        return json.dumps(text, ensure_ascii=False)

    with path.open("w", encoding="utf-8") as header:
        for name, key in (("WD_SHORT", "weekdays"), ("WD_FULL", "weekdays_full"), ("MON_NAME", "months")):
            values = ", ".join(map(literal, payload[key]))
            index = "i - 1" if name == "MON_NAME" else "i"
            header.write(f"""const char *{name}(int i) {{
  static const char *values[] = {{{values}}};
  return values[{index}];
}}
""")
        for name, key in (("LS", "states"), ("LL", "labels")):
            values = ", ".join(f"{{{literal(k)}, {literal(v)}}}" for k, v in payload[key].items())
            header.write(f"""const char *{name}(const char *key, const char *fallback) {{
  static const std::map<std::string,const char *> values = {{{values}}};
  auto it = values.find(key);
  return it == values.end() ? fallback : it->second;
}}
""")


def prepare(stage, tft):
    properties = tft / "library.properties"
    if not properties.is_file() or "version=2.5.43" not in properties.read_text().splitlines():
        raise ValueError(f"Expected TFT_eSPI 2.5.43 at {tft}. Use --tft to specify its directory.")

    # Only the transport header is substituted. Local includes in ui.h still
    # resolve to the firmware's own drawing, numeral and VLW headers.
    ui = (FW / "ui.h").read_text(encoding="utf-8")
    include = '#include "net.h"'
    if ui.count(include) != 1:
        raise ValueError("Cannot identify the UI transport header")
    (stage / "ui.h").write_text(ui.replace(include, '#include "host_runtime.h"'), encoding="utf-8")

    net = (FW / "net.h").read_text(encoding="utf-8")
    for filename, start, stop in (
        ("device_types.h", "struct MarketSym", "static DeviceConfig cfg"),
        ("device_calendar.h", "inline bool isLeap(", "// ---------------- 行情"),
    ):
        offset = net.index(start)
        source = net[offset:net.index(stop, offset)]
        (stage / filename).write_text(source, encoding="utf-8")
    write_locale_header(stage / "device_locale.h")

    # The library stores glyph flash addresses in a 32-bit local. Widen it
    # on a 64-bit host, preserving the library's pixel and font algorithms.
    for name in ("TFT_eSPI.cpp", "Extensions/Sprite.cpp"):
        source = (tft / name).read_text(encoding="utf-8")
        if source.count("uint32_t flash_address") != 1:
            raise ValueError(f"Cannot adapt glyph address width in {name}")
        dest = stage / name
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(source.replace("uint32_t flash_address", "uintptr_t flash_address"), encoding="utf-8")


def overview(out):
    sheet = Image.new("RGB", (800, 1160), "#13181b")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=16)
    for i, (key, label) in enumerate(PAGES):
        x = 20 + i % 3 * 260
        y = 18 + i // 3 * 285
        with Image.open(out / (key + ".png")) as frame:
            sheet.paste(frame, (x, y))
        draw.text((x, y + 248), label, font=font, fill="#e3e5e0")
    sheet.save(out / "overview.png")


def save_animation(frames, out):
    # A shared palette prevents stationary glyphs from changing shade when
    # the river animation changes the distribution of colors in the scene.
    images = []
    for filename in sorted(frames.glob("frame-*.ppm")):
        with Image.open(filename) as frame:
            images.append(frame.copy())
    if len(images) != 48:
        raise ValueError(f"Expected 48 animation frames, found {len(images)}")
    samples = Image.new("RGB", (240, 240 * len(images)))
    for index, frame in enumerate(images):
        samples.paste(frame, (0, 240 * index))
    palette = samples.quantize(256)
    indexed = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in images]
    indexed[0].save(out / "alert-flood.gif", save_all=True, append_images=indexed[1:],
                    duration=100, loop=0, optimize=False, disposal=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tft", type=Path, default=ROOT / "tools/arduino-user/libraries/TFT_eSPI")
    parser.add_argument("--cxx", default=os.environ.get("CXX", "c++"),
                        help="C++17 compiler executable, including Zig")
    parser.add_argument("--out", type=Path, default=ROOT / "docs/screen-ui")
    parser.add_argument("--alerts", action="store_true", help="Export playback fixtures and flood animation")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="tfx1-screen-") as scratch:
        stage = Path(scratch)
        tft = args.tft.resolve()
        prepare(stage, tft)
        binary = stage / ("preview.exe" if os.name == "nt" else "preview")
        compiler = [args.cxx]
        if Path(args.cxx).stem == "zig":
            compiler.append("c++")
        flags = ["-std=c++17", "-O1", "-Wno-narrowing", "-Wno-attributes", "-DUSER_SETUP_LOADED",
                 "-include", str(ROOT / "firmware/User_Setup.h")]
        for include in (stage, TOOLS / "host", TOOLS, FW, tft):
            flags.extend(["-I", str(include)])
        subprocess.run([*compiler, *flags, str(TOOLS / "preview.cpp"), str(stage / "TFT_eSPI.cpp"),
                        "-o", str(binary)], check=True)

        frames = stage / "frames"
        subprocess.run([str(binary), str(frames), "alerts" if args.alerts else "daily"], check=True)
        args.out.mkdir(parents=True, exist_ok=True)
        for filename in frames.glob("*.ppm"):
            if filename.stem.startswith("frame-"):
                continue
            with Image.open(filename) as frame:
                if frame.size != (240, 240):
                    raise ValueError(f"Unexpected frame size {frame.size} in {filename.name}")
                frame.save(args.out / (filename.stem + ".png"))
        if args.alerts:
            save_animation(frames, args.out)
        else:
            overview(args.out)


if __name__ == "__main__":
    main()

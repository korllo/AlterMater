"""Build the production OTA health code with a simulated SDK and run ten boot scenarios.

Run python firmware/tests/test_ota_health.py with c++, g++, clang++ or zig on PATH.
Set CXX to the path of a specific compiler executable, including zig.exe.
The suite only needs a native C++17 compiler and Python's standard library.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
CASES = (
    "existing", "display", "commit_error", "normal", "missing_clock",
    "fallback_good", "fallback_invalid", "fallback_corrupt", "fallback_unselected", "fallback_blank",
)


class OtaHealth(unittest.TestCase):
    def test_boot_paths(self):
        compiler = os.getenv("CXX") or next(
            (path for name in ("c++", "g++", "clang++", "zig") if (path := shutil.which(name))), None
        )
        self.assertTrue(compiler, "Set CXX to a native C++17 compiler or Zig executable")
        args = [compiler]
        if Path(compiler).stem.lower() == "zig":
            args.append("c++")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # SDK entry points are supplied by the fixture before it includes ota_health.cpp.
            for header in ("Arduino.h", "esp_ota_ops.h", "esp_image_format.h", "hal/wdt_hal.h", "soc/rtc.h"):
                path = root / header
                path.parent.mkdir(exist_ok=True)
                path.touch()
            exe = root / ("health.exe" if os.name == "nt" else "health")
            subprocess.run([*args, "-std=c++17", "-I", tmp, TESTS / "ota_health_fixture.cpp",
                            "-o", exe], check=True)
            for case in CASES:
                with self.subTest(case=case):
                    subprocess.run([exe, case], check=True)


if __name__ == "__main__":
    unittest.main()

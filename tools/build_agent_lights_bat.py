"""Build a standalone Windows launcher from the bundled relay source."""
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tools = Path(__file__).resolve().parent
    launcher = tools.parent / "TFX1-Agent-Lights.bat"
    if args.output.resolve() == launcher:
        parser.error("Choose an output path other than the launcher template.")
    launcher_text = launcher.read_text(encoding="utf-8").rstrip()
    relay = (tools / "agent_lights.py").read_text(encoding="utf-8")
    args.output.write_bytes((launcher_text + "\n::TFX1-PYTHON\n" + relay).replace("\n", "\r\n").encode("utf-8"))


if __name__ == "__main__":
    main()

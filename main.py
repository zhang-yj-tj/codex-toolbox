"""Canonical entry point: double-click for the desktop manager."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    entry = Path(__file__).resolve().parent / "plugins" / "toolbox-manager" / "main.py"
    sys.path.insert(0, str(entry.parent))
    runpy.run_path(str(entry), run_name="__main__")

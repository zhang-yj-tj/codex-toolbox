"""This plugin is also independently runnable by double-clicking main.py."""
import sys

if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        if sys.version_info < (3, 11):
            raise RuntimeError("Python 3.11 or newer is required. Install from python.org.")
        from toolbox.cli import main
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        if len(sys.argv) == 1:
            try:
                from tkinter import messagebox
                messagebox.showerror("Codex Toolbox startup failed", str(exc))
            except Exception:
                print(str(exc), file=sys.stderr)
                input("Press Enter to close...")
        else:
            print(str(exc), file=sys.stderr)
        raise SystemExit(1)

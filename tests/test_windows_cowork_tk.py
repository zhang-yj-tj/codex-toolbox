"""Regression coverage for the shared desktop's Tk preflight. No UI."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/windows-cowork"
sys.path.insert(0, str(PLUGIN))
from cowork.engine import Engine
from cowork.state import State
from cowork.tk_preflight import check_shared_tk


class SharedTkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.exe = self.root / "python.exe"
        self.exe.write_bytes(b"mock; never executed")
        self.script = self.root / "root fixture.pyw"
        self.script.write_text("import tkinter as tk\noriginal=tk.Tk\nclass TestRoot(original): pass\ntk.Tk=TestRoot\n")

    def test_unsafe_wrapper_rejected_before_backend_and_stable_receipt(self):
        backend = Mock()
        state = State(self.root, codec=lambda value, decrypt=False: value)
        engine = Engine(self.root, backend=backend, state=state)
        s = engine.new_session(engine.prepare_session()["session_ticket"], "test")
        args = {k: s[k] for k in ("session_id", "session_key")}
        args.update(request_id="launch", executable=str(self.exe), independent_instance=True,
                    arguments=["-B", self.script.name, "--fixture"])
        result = engine.launch_app(**args)
        self.assertEqual(result["state"], "rejected")
        self.assertIn("SHARED_TK_STARTUP_UNSAFE", result["result"]["error"])
        self.script.write_text("print('replaced')")
        self.assertEqual(engine.launch_app(**args), result)
        backend.call.assert_not_called()

    def test_direct_roots(self):
        for args in (["-B", "-X", "utf8", "--", self.script.name],
                     ["-c", "import tkinter as tk\nclass Root(tk.Tk): pass\nRoot()"],
                     ["-m", "tkinter"], ["-mtkinter"],
                     ["-c", "import tkinter as gui; gui.Tk()"],
                     ["-cfrom tkinter import Tk as Root; Root()"],
                     ["-c", "from tkinter import *; Tk()"]):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "SHARED_TK_STARTUP_UNSAFE"):
                check_shared_tk(self.exe, args, self.root)

    def test_unrelated_and_inconclusive_are_not_misclassified(self):
        for source in ("import tkinter as tk\ndef label(root: tk.Tk): pass",
                       "from tkinter import Tk\nprint('import only')",
                       "import tkinter as tk\nclass OptionalGUI(tk.Tk): pass\nprint(123)",
                       "print('import tkinter as tk; tk.Tk()')",
                       "pass\n#" + "x" * 524288, "different interpreter syntax!"):
            self.script.write_text(source)
            check_shared_tk(self.exe, [str(self.script)], self.root)
        check_shared_tk(self.root / "other.exe", ["-m", "tkinter"], self.root)
        check_shared_tk(self.exe, ["-m", "other", str(self.script)], self.root)
        check_shared_tk(self.exe, ["missing.py"], self.root)

    def test_private_mode_is_not_a_fallback_or_restricted_by_shared_guard(self):
        backend = Mock()
        backend.call.return_value = {"interaction": {}}
        state = State(self.root, codec=lambda value, decrypt=False: value)
        engine = Engine(self.root, backend=backend, state=state)
        s = engine.new_session(engine.prepare_session()["session_ticket"], "test", mode="private")
        r = engine.launch_app(s["session_id"], s["session_key"], "launch", str(self.exe),
                              [str(self.script)], independent_instance=True)
        self.assertEqual(r["state"], "completed")
        self.assertEqual(backend.call.call_args.args[0]["mode"], "private")

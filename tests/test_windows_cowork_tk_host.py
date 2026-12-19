"""Cooperative Tk interface regressions, without starting a GUI in the suite."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/windows-cowork"
sys.path.insert(0, str(PLUGIN))
from cowork.tk_preflight import check_shared_tk

if sys.platform == "win32":
    import ctypes
    import tkinter as tk
    from cowork import tk_host


class CooperativeEntryTests(unittest.TestCase):
    def test_cooperative_import_does_not_disable_raw_preflight(self):
        exe = Path("python.exe")
        source = "from cowork.tk_host import BackgroundTk; root = BackgroundTk()"
        check_shared_tk(exe, ["-c", source], PLUGIN)
        with self.assertRaisesRegex(ValueError, "SHARED_TK_STARTUP_UNSAFE"):
            check_shared_tk(exe, ["-c", source + "; from tkinter import Tk; Tk()"], PLUGIN)


@unittest.skipUnless(sys.platform == "win32", "Windows native host only")
class TkHostTests(unittest.TestCase):
    def setUp(self):
        self.host = Mock(container=2, child=3, activated=False, shown=False,
                         close_requested=False)
        self.root_init = self.start(patch.object(tk.Tk, "__init__", autospec=True,
                                                side_effect=self.initialize_root))
        self.root_destroy = self.start(patch.object(tk.Tk, "destroy", autospec=True))
        self.start(patch.object(tk, "_default_root", None))
        self.create_host = self.start(patch.object(tk_host, "_Host", return_value=self.host))
        self.start(patch.object(tk_host.BackgroundTk, "update_idletasks"))
        self.start(patch.object(tk_host.BackgroundTk, "winfo_id", return_value=3))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    @staticmethod
    def initialize_root(root, **kwargs):
        root.tk = Mock()
        tk._default_root = root

    def test_explicit_root_and_reject_second_root_or_external_use(self):
        root = tk_host.BackgroundTk(className="OwnedApp")
        self.root_init.assert_called_once_with(root, className="OwnedApp", use="0x2")
        with self.assertRaisesRegex(RuntimeError, "TK_REQUIRES_FRESH"):
            tk_host.BackgroundTk()
        with self.assertRaises(TypeError):
            tk_host.BackgroundTk(use="0x999")
        self.create_host.assert_called_once()
        root.destroy()
        self.root_destroy.assert_called_once_with(root)
        self.host.destroy.assert_called_once_with()
        self.assertIsNone(tk._default_root)

    def test_constructor_validation_failure_tears_down_tk_and_host(self):
        self.host.child = 0
        with self.assertRaisesRegex(RuntimeError, "TK_EMBEDDING_UNVERIFIED"):
            tk_host.BackgroundTk()
        self.root_destroy.assert_called_once()
        self.host.destroy.assert_called_once_with()
        self.assertIsNone(tk._default_root)

    def test_show_failure_cleans_up_before_event_loop(self):
        root = tk_host.BackgroundTk()
        self.host.show.side_effect = RuntimeError("mapping failed")
        with patch.object(tk.Tk, "mainloop") as loop:
            with self.assertRaisesRegex(RuntimeError, "mapping failed"):
                root.mainloop()
        loop.assert_not_called()
        self.host.prepare.assert_called_once_with(root)
        self.root_destroy.assert_called_once_with(root)
        self.host.destroy.assert_called_once_with()

    def test_close_queues_existing_application_protocol(self):
        root = tk_host.BackgroundTk()
        self.host.close_requested = True
        root.protocol = Mock(return_value="application_close")
        root.after = Mock(return_value="close-poll")
        root.after_cancel = Mock()
        root._close_poll()
        root.tk.call.assert_called_once_with("after", "idle", "application_close")
        self.assertFalse(self.host.close_requested)
        self.root_destroy.assert_not_called()
        self.host.destroy.assert_not_called()
        # The app owns the close decision. Its eventual explicit destroy
        # cancels the timer and releases both Tk and the native frame.
        root.destroy()
        root.after_cancel.assert_called_once_with("close-poll")
        self.root_destroy.assert_called_once_with(root)
        self.host.destroy.assert_called_once_with()


@unittest.skipUnless(sys.platform == "win32", "Windows native host only")
class ContainerMessageTests(unittest.TestCase):
    def test_attach_only_accepts_own_thread_child_in_the_container(self):
        host = tk_host._Host.__new__(tk_host._Host)
        host.frame, host.container, host.child = 1, 2, None
        host.tid = 33
        host.u = Mock()
        host.u.GetWindowThreadProcessId.return_value = 31
        host.u.GetParent.return_value = 2
        self.assertEqual(host._proc(2, tk_host.TK_ATTACHWINDOW, 3, 0), 0)
        self.assertIsNone(host.child)
        host.u.GetWindowThreadProcessId.return_value = 33
        host.u.GetParent.return_value = 999
        self.assertEqual(host._proc(2, tk_host.TK_ATTACHWINDOW, 3, 0), 0)
        self.assertIsNone(host.child)
        host.u.GetParent.return_value = 2
        self.assertEqual(host._proc(2, tk_host.TK_ATTACHWINDOW, 3, 0), 2)
        self.assertEqual(host.child, 3)
        self.assertEqual(host._proc(2, tk_host.TK_ATTACHWINDOW, 4, 0), 0)
        self.assertEqual(host.child, 3)
        self.assertEqual(host._proc(1, tk_host.WM_CLOSE, 0, 0), 0)
        self.assertTrue(host.close_requested)
        host.u.DestroyWindow.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "Windows native host only")
class WakeTimerTests(unittest.TestCase):
    def setUp(self):
        self.user = Mock()
        self.user.GetActiveWindow.return_value = 0
        self.user.LoadCursorW.return_value = 1
        self.user.RegisterClassW.return_value = 1
        self.user.CreateWindowExW.side_effect = [101, 102]
        self.user.GetParent.return_value = 101
        self.user.GetWindowLongW.return_value = tk_host.WS_CHILD
        self.user.SendMessageW.side_effect = [102, 1]
        self.user.SetTimer.return_value = 123
        self.user.KillTimer.return_value = 1
        self.user.DestroyWindow.return_value = 1
        self.user.UnregisterClassW.return_value = 1
        self.user.IsWindow.return_value = 1
        api = patch.object(tk_host, "_api", return_value=(self.user, 1, 2))
        self.addCleanup(api.stop)
        api.start()

    def test_timer_uses_own_frame_no_callback_and_requested_id_on_cleanup(self):
        host = tk_host._Host()
        self.addCleanup(host.destroy)
        self.user.SetTimer.assert_called_once_with(101, tk_host.WAKE_TIMER_ID, 100, None)
        self.assertTrue(host.wake_timer_active)
        self.assertEqual(host._proc(101, tk_host.WM_TIMER, tk_host.WAKE_TIMER_ID, 0), 0)
        self.user.DefWindowProcW.assert_not_called()
        self.assertFalse(host.activated)
        host.destroy()
        self.user.KillTimer.assert_called_once_with(101, tk_host.WAKE_TIMER_ID)
        calls = [call[0] for call in self.user.mock_calls]
        self.assertLess(calls.index("KillTimer"), calls.index("DestroyWindow"))
        self.assertLess(calls.index("DestroyWindow"), calls.index("UnregisterClassW"))
        self.assertFalse(host.wake_timer_active)
        self.assertNotIn(host, tk_host._Host._registered_hosts)
        host.destroy()
        self.user.KillTimer.assert_called_once()

    def test_unrelated_timer_messages_follow_existing_default_proc(self):
        host = tk_host._Host()
        self.addCleanup(host.destroy)
        self.user.DefWindowProcW.return_value = 7
        unrelated_id = tk_host.WAKE_TIMER_ID + 1
        self.assertEqual(host._proc(101, tk_host.WM_TIMER, unrelated_id, 0), 7)
        self.user.DefWindowProcW.assert_called_with(101, tk_host.WM_TIMER, unrelated_id, 0)
        self.assertEqual(host._proc(102, tk_host.WM_TIMER, tk_host.WAKE_TIMER_ID, 0), 7)
        self.user.DefWindowProcW.assert_called_with(102, tk_host.WM_TIMER, tk_host.WAKE_TIMER_ID, 0)

    def test_timer_creation_failure_releases_hidden_frame_and_class(self):
        self.user.SetTimer.return_value = 0
        registered_before = set(tk_host._Host._registered_hosts)
        with self.assertRaisesRegex(RuntimeError, "TK_WAKE_TIMER_UNAVAILABLE"):
            tk_host._Host()
        self.user.KillTimer.assert_not_called()
        self.user.DestroyWindow.assert_called_once_with(101)
        self.user.UnregisterClassW.assert_called_once()
        self.assertEqual(tk_host._Host._registered_hosts, registered_before)

    def test_kill_timer_failure_still_destroys_frame_and_reports_error(self):
        host = tk_host._Host()
        self.addCleanup(host.destroy)
        self.user.KillTimer.return_value = 0
        with self.assertRaises(OSError):
            host.destroy()
        self.user.DestroyWindow.assert_called_once_with(101)
        self.user.UnregisterClassW.assert_called_once()
        self.assertFalse(host.wake_timer_active)
        self.assertIsNone(host.frame)
        self.assertNotIn(host, tk_host._Host._registered_hosts)

    def test_cleanup_failure_preserves_callback_and_timer_until_retry(self):
        host = tk_host._Host()
        self.user.KillTimer.return_value = 0
        self.user.DestroyWindow.return_value = 0
        with self.assertRaises(OSError) as failed:
            host.destroy()
        self.assertTrue(any("wake timer cleanup failed" in note for note in failed.exception.__notes__))
        self.assertEqual(host.frame, 101)
        self.assertTrue(host.wake_timer_active)
        self.assertIn(host, tk_host._Host._registered_hosts)
        self.user.UnregisterClassW.assert_not_called()
        self.user.KillTimer.return_value = 1
        self.user.DestroyWindow.return_value = 1
        host.destroy()
        self.assertFalse(host.wake_timer_active)
        self.assertNotIn(host, tk_host._Host._registered_hosts)


@unittest.skipUnless(sys.platform == "win32", "Windows native host only")
class TimerApiTests(unittest.TestCase):
    def test_native_timer_ids_have_pointer_width(self):
        user, _, _ = tk_host._api()
        self.assertEqual(ctypes.sizeof(user.SetTimer.restype), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(ctypes.sizeof(user.SetTimer.argtypes[1]), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(ctypes.sizeof(user.KillTimer.argtypes[1]), ctypes.sizeof(ctypes.c_void_p))


if __name__ == "__main__":
    unittest.main()

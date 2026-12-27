"""The one-click entry uses the same batch implementation in CLI and desktop."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/toolbox-manager"))
from toolbox.cli import dispatch, main, parser
from toolbox.storage import ToolboxError


class UpdateAllInterfaceTests(unittest.TestCase):
    def test_command_available_without_optional_bridge(self):
        args = parser(False).parse_args(["--repo", str(ROOT), "update-all", "--request-id", "resume-1"])
        self.assertEqual(args.command, "update-all")
        self.assertEqual(args.request_id, "resume-1")
        self.assertNotIn("--platform", parser(False).format_help())

    def test_dispatch_forwards_existing_paths_and_stable_batch(self):
        args = parser(True).parse_args([
            "--repo", str(ROOT), "--home", str(ROOT / "temporary-test-home"),
            "--resource-repo", str(ROOT / "temporary-resources"), "update-all", "--request-id", "resume-1",
        ])
        with patch("toolbox.update_all.UpdateAll") as batch:
            batch.return_value.run.return_value = {"state": "completed"}
            self.assertEqual(dispatch(args)["state"], "completed")
            batch.assert_called_once_with(args.repo, args.home, args.resource_repo, args.bridge_home)
            batch.return_value.run.assert_called_once_with("resume-1")

    def test_platform_limited_selector_cannot_accidentally_apply_all(self):
        args = parser(True).parse_args(["--platform", "antigravity", "update-all"])
        with self.assertRaisesRegex(ToolboxError, "platform-limited"):
            dispatch(args)

    def test_json_exit_code_reflects_partial_completion(self):
        for state, expected in [("completed", 0), ("partial", 3), ("waiting", 3)]:
            with self.subTest(state=state), patch("toolbox.antigravity.installed_bridge", return_value=None), \
                    patch("toolbox.cli.dispatch", return_value={"state": state}), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["--json", "update-all"]), expected)
                result = json.loads(output.getvalue())
                self.assertEqual(result["ok"], state == "completed")
                self.assertEqual(result["result"]["state"], state)

    def test_desktop_exposes_one_global_button_without_optional_tab(self):
        from test_antigravity_manager import OptionalTests
        nodes = OptionalTests().render_widgets_without_opening_windows(False)
        button = next(node for node in nodes if node.options.get("text") == "更新全部")
        self.assertEqual(button.options["state"], "normal")
        self.assertTrue(callable(button.options["command"]))

    def test_desktop_click_runs_batch_and_consumes_progress_without_finishing_early(self):
        from test_antigravity_manager import OptionalTests
        nodes = OptionalTests().render_widgets_without_opening_windows(False)
        root = nodes[0]
        button = next(node for node in nodes if node.options.get("text") == "更新全部")
        poll = root.timers[0][1]
        pending = []
        class DeferredThread:
            def __init__(self, *, target, daemon):
                self.target = target
            def start(self):
                pending.append(self.target)
        def run(request_id, progress):
            self.assertTrue(request_id)
            progress({"section": "codex", "id": "fixture", "state": "already_current"})
            return {"state": "completed", "codex": {"items": []}, "antigravity": {"items": []}, "agents": {"items": []}}
        with patch("toolbox.update_all.UpdateAll") as batch, patch("toolbox.gui.threading.Thread", DeferredThread):
            batch.return_value.run.side_effect = run
            button.options["command"]()
            self.assertEqual(button.options["state"], "disabled")
            button.options["command"]()  # Busy click cannot dispatch another batch.
            self.assertEqual(len(pending), 1)
            pending[0]()
            poll()  # Progress must not release busy state.
            self.assertEqual(button.options["state"], "disabled")
            poll()  # Completion releases controls and renders the receipt.
            self.assertEqual(button.options["state"], "normal")
            batch.return_value.run.assert_called_once()


if __name__ == "__main__":
    unittest.main()

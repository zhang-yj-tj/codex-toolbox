"""Keep the distributed global preferences in sync with the public catalog."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AgentsTemplateTests(unittest.TestCase):
    def test_codex_plugin_table_matches_catalog(self):
        template = (ROOT / "docs/templates/AGENTS.md").read_text(encoding="utf-8")
        section = re.search(
            r"^## Codex 插件：用途和使用时机\n(.*?)(?=^## |\Z)",
            template,
            re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(section, "Missing Codex plugin table in the AGENTS.md template")
        documented = re.findall(
            r"^\|\s*[^|\n]*`([a-z0-9][a-z0-9-]*)`\s*\|",
            section.group(1),
            re.MULTILINE,
        )
        catalog = json.loads((ROOT / "catalog/catalog.json").read_text(encoding="utf-8"))
        self.assertCountEqual(documented, [plugin["id"] for plugin in catalog["plugins"]])


if __name__ == "__main__":
    unittest.main()

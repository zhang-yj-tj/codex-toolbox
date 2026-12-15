"""Validate the project's service catalog, distinct from Codex marketplace JSON."""
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from .storage import ToolboxError, identifier, inside, read_json, tree_digest

DEFAULT_MARKET_SOURCE = "https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git"


def validate_market_source(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        raise ToolboxError("Marketplace source must be a Git URL")
    try:
        parsed = urlsplit(value)
        _ = parsed.port  # Validate the port even when it is not used separately.
    except ValueError as exc:
        raise ToolboxError("Invalid marketplace Git URL") from exc
    if (parsed.scheme not in {"http", "https", "ssh"} or not parsed.hostname
            or not parsed.path.strip("/") or parsed.password is not None or parsed.query or parsed.fragment
            or (parsed.username and parsed.scheme != "ssh")):
        raise ToolboxError("Marketplace source requires an HTTP(S) or SSH Git URL without embedded secrets")
    return value


class Catalog:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.raw = read_json(self.root / "catalog/catalog.json")
        if not isinstance(self.raw, dict) or not all(key in self.raw for key in ["schema_version", "marketplace", "plugins", "services"]):
            raise ToolboxError("Catalog must contain schema_version, marketplace, plugins and services")
        if self.raw.get("schema_version") != 1:
            raise ToolboxError("Unsupported catalog schema; update the manager first")
        identifier(self.raw["marketplace"])
        self.marketplace_source = validate_market_source(self.raw.get("marketplace_source", DEFAULT_MARKET_SOURCE))
        self.plugins = self._index("plugins")
        self.services = self._index("services")
        for item in [*self.plugins.values(), *self.services.values()]:
            if not re.fullmatch(r"\d+\.\d+\.\d+", item.get("version", "")):
                raise ToolboxError("Versions must be exact numeric x.y.z values")
            if not re.fullmatch(r"[0-9a-f]{64}", item.get("sha256", "")):
                raise ToolboxError(f"Missing content digest for {item['id']}")
        for item in self.plugins.values():
            if not all(key in item for key in ["title", "description", "path", "services", "platforms"]):
                raise ToolboxError("Incomplete plugin entry")
            inside(self.root, item["path"])
            self._platforms(item)
            self.dependencies(item["id"])
        for item in self.services.values():
            if not all(key in item for key in ["description", "runner", "entrypoint", "source", "depends_on", "platforms"]):
                raise ToolboxError("Incomplete service entry")
            self._platforms(item)
            if item.get("runner") != "python-http":
                raise ToolboxError("v1 supports only python-http service recipes")
            inside(self.root, item["entrypoint"])
            if item.get("source", {}).get("type") not in {"bundled", "https-zip"}:
                raise ToolboxError("Unsupported artifact source")
            if item["source"]["type"] == "bundled":
                inside(self.root, item["source"]["path"])
        for service_id in self.services:
            self._walk_services([service_id])

    def _index(self, key):
        result = {}
        if not isinstance(self.raw.get(key), list):
            raise ToolboxError(f"{key} must be an array")
        for value in self.raw.get(key, []):
            if not isinstance(value, dict) or "id" not in value:
                raise ToolboxError(f"Invalid {key} record")
            component_id = identifier(value["id"])
            if component_id in result:
                raise ToolboxError(f"Duplicate {key} entry: {component_id}")
            result[component_id] = value
        return result

    def _platforms(self, item):
        platforms = item["platforms"]
        if not isinstance(platforms, list) or not platforms or any(p not in {"windows", "linux", "darwin"} for p in platforms):
            raise ToolboxError("Invalid supported platforms")
        dependency_key = "services" if "services" in item else "depends_on"
        if not isinstance(item[dependency_key], list):
            raise ToolboxError("Dependencies must be an array")
        for dep in item[dependency_key]:
            identifier(dep)

    def _walk_services(self, roots):
        ordered, visited, visiting = [], set(), set()

        def visit(component_id):
            if component_id in visiting:
                raise ToolboxError("Service dependency cycle")
            if component_id in visited:
                return
            if component_id not in self.services:
                raise ToolboxError(f"Unknown service dependency: {component_id}")
            visiting.add(component_id)
            for dep in self.services[component_id].get("depends_on", []):
                visit(dep)
            visiting.remove(component_id)
            visited.add(component_id)
            ordered.append(self.services[component_id])
        for root in roots:
            visit(root)
        return ordered

    def dependencies(self, plugin_id):
        if plugin_id not in self.plugins:
            raise ToolboxError(f"Unknown plugin: {plugin_id}")
        return self._walk_services(self.plugins[plugin_id].get("services", []))

    def verify(self):
        for plugin in self.plugins.values():
            directory = inside(self.root, plugin["path"])
            if tree_digest(directory) != plugin["sha256"]:
                raise ToolboxError(f"Plugin content mismatch: {plugin['id']}")
            manifest = read_json(directory / "plugin.json")
            if manifest.get("name") != plugin["id"] or manifest.get("version") != plugin["version"]:
                raise ToolboxError(f"Plugin manifest/catalog mismatch: {plugin['id']}")
        for service in self.services.values():
            source = service["source"]
            if source["type"] == "bundled":
                directory = inside(self.root, source["path"])
                if tree_digest(directory) != service["sha256"]:
                    raise ToolboxError(f"Service content mismatch: {service['id']}")
                if not inside(directory, service["entrypoint"]).is_file():
                    raise ToolboxError("Service entrypoint missing")
        return {"valid": True, "plugins": len(self.plugins), "services": len(self.services)}

    def listing(self, plugin_id):
        """Read the UI name while preserving the stable installation ID."""
        item = dict(self.plugins[plugin_id])
        directory = inside(self.root, item["path"])
        display_name = None
        summary = None
        for relative in ("plugin.json", ".codex-plugin/plugin.json"):
            path = inside(directory, relative)
            if not path.is_file():
                continue
            manifest = read_json(path)
            if not isinstance(manifest, dict):
                raise ToolboxError(f"Invalid plugin manifest: {plugin_id}")
            interface = manifest
            for key in ("extensions", "com.openai", "interface"):
                interface = interface.get(key) if isinstance(interface, dict) else None
            if isinstance(interface, dict):
                name = interface.get("displayName")
                brief = interface.get("shortDescription")
                if display_name is None and isinstance(name, str) and name.strip():
                    display_name = name.strip()
                if summary is None and isinstance(brief, str) and brief.strip():
                    summary = " ".join(brief.split())
        item["display_name"] = display_name or item.get("title") or plugin_id
        item["title"] = item["display_name"]
        item["summary"] = summary or " ".join(str(item.get("description") or "暂无功能简介").split())
        return item

    def plan(self, plugin_id, state):
        if sys.version_info < (3, 11):
            raise ToolboxError("Python 3.11+ is required")
        from platform import system
        platform = system().lower()
        entries = [self.plugins.get(plugin_id), *self.dependencies(plugin_id)]
        for entry in entries:
            if platform not in entry.get("platforms", ["windows", "linux", "darwin"]):
                raise ToolboxError(f"Unsupported platform for {entry['id']}: {platform}")
        presentation = self.listing(plugin_id)
        return {
            "plugin": plugin_id,
            "display_name": presentation["display_name"],
            "summary": presentation["summary"],
            "marketplace_source": self.marketplace_source,
            "version": self.plugins[plugin_id]["version"],
            "services": [{"id": item["id"], "version": item["version"]} for item in entries[1:]],
            "installed": plugin_id in state.get("plugins", {}),
            "native_registration": "Install/update defaults to the configured codex-toolbox Git marketplace; --prepare-only skips Codex",
            "data_migration": "Not supported in v1; data-format changes must be handled separately",
        }

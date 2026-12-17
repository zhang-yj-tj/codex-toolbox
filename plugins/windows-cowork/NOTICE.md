# Third-party notices

The actual UI Automation runtime is `vendor/windows_mcp/uia`, extracted from CursorTouch/Windows-MCP 0.9.1, commit b4733e65edf49b401cb3dd507e6a8ef1daa4284d. Its files retain the original Python-UIAutomation-for-Windows/yinkaisheng Apache-2.0 notices. The Windows-MCP project license is MIT. The facade, session broker and native helper are original MIT code.

Bundled comtypes 1.4.15 is MIT licensed. See `UPSTREAM.json` for the verified source-wheel URL/SHA-256, `vendor/comtypes-LICENSE.txt`, `vendor/Windows-MCP-LICENSE.md` and `vendor/Python-UIAutomation-APACHE-2.0.txt` for full licenses. Text line endings were normalized to UTF-8 LF. The original UIA package's global-input helpers exist in the vendored library but are not exposed or called by this plugin; only the facade's fixed control-pattern whitelist is reachable through MCP.

No upstream desktop service, analytics, OAuth, input tools, overlay or consent UI is distributed. Upstream ordinary package metadata requires Python 3.14; this extracted subset with bundled comtypes was tested under Python 3.12.10, and does not install the upstream distribution or modify site-packages. Other Python versions remain unverified.

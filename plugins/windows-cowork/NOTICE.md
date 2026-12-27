# Third-party notices

The optional independent Edge/Chrome adapter uses the Apache-2.0 Playwright Core 1.66.0 archive supplied by the sibling isolated-browser package. See that package's `vendor/playwright.json`, `vendor/PLAYWRIGHT-LICENSE` and `vendor/PLAYWRIGHT-NOTICE`. The adapter verifies the archived bytes before extracting them in a temporary directory. No duplicate archive or Node.js installation is distributed here.

The actual UI Automation runtime is `vendor/windows_mcp/uia`, extracted from CursorTouch/Windows-MCP 0.9.1, commit b4733e65edf49b401cb3dd507e6a8ef1daa4284d. Its files retain the original Python-UIAutomation-for-Windows/yinkaisheng Apache-2.0 notices. The Windows-MCP project license is MIT. The facade, session broker and native helper are original MIT code.

Bundled comtypes 1.4.15 is MIT licensed. See `UPSTREAM.json` for the verified source-wheel URL/SHA-256, `vendor/comtypes-LICENSE.txt`, `vendor/Windows-MCP-LICENSE.md` and `vendor/Python-UIAutomation-APACHE-2.0.txt` for full licenses. Text line endings were normalized to UTF-8 LF. The original UIA package's global-input helpers exist in the vendored library but are not exposed or called by this plugin; only the facade's fixed control-pattern whitelist is reachable through MCP.

No upstream desktop service, analytics, OAuth, input tools, overlay or consent UI is distributed. Upstream ordinary package metadata requires Python 3.14; this extracted subset with bundled comtypes was tested under Python 3.12.10, and does not install the upstream distribution or modify site-packages. Other Python versions remain unverified.

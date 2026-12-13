---
name: check-companion
description: Verify the local-echo toolbox plugin's companion service by calling its read-only companion_message MCP tool. Use for testing this toolbox installation chain.
---

Call the plugin's `companion_message` MCP tool and report the returned greeting and service version. Do not substitute invented output.

If the tool is absent, report that the current Codex session has not loaded it; start a new session after installation. If the tool returns a companion-unavailable error, use the installed toolbox manager to inspect status and start `echo-service` within the user's authorized setup request. Then retry once. Do not claim the service is healthy merely because the adapter process started.

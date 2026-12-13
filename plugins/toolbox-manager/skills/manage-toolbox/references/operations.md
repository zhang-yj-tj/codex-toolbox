# Operations reference

All global options precede the subcommand. Examples assume `ENTRY`, `REPO`, and `HOME` have been resolved to real absolute paths; they are not literal paths to execute.

```text
python ENTRY --repo REPO --home HOME --json list
python ENTRY --repo REPO --home HOME --json plan local-echo
python ENTRY --repo REPO --home HOME --json install local-echo --register-codex
python ENTRY --home HOME --json service start echo-service
python ENTRY --home HOME --json verify local-echo
python ENTRY --home HOME --json status
python ENTRY --repo REPO --home HOME --json refresh --ref main
python ENTRY --repo SNAPSHOT --home HOME --json update local-echo --register-codex
python ENTRY --home HOME --json rollback local-echo --register-codex
python ENTRY --home HOME --json service stop echo-service
```

- Exit 0: requested operation succeeded. Preparation without `--register-codex` does not install in Codex.
- Exit 1: invalid input, unsupported state, permission error, integrity failure, or execution error.
- Exit 3: pending native registration, unhealthy verification, or a reported rollback restart failure.
- Results use `{ "ok": boolean, "result": ... }`; failures use `{ "ok": false, "error": ... }`.
- `native_registered` is the last confirmed registration receipt, not a live guarantee. `codex_session_loaded` remains unknown until a real Codex tool call succeeds.
- If the official Codex CLI is unavailable, the manager still prepares a local marketplace at `HOME/marketplace`. Use the desktop app to add this folder, install the target plugin, and start a new task. Report manual installation separately because the manager has no receipt for it.
- Windows official npm Codex shims are resolved to `node_modules/@openai/codex/bin/codex.js` and invoked directly with Node. Unknown shell shims are rejected. Use a native `codex.exe`, the official npm installation, or the desktop app. Do not weaken the sandbox or change unrelated config.
- State lives outside the source checkout: packages, marketplace, state, history, config, data, logs, run receipts, and source snapshots under HOME.
- Services use the `python-http` contract documented by the repository. Unrecognized runners (Docker, Windows Services, npm, pip) are rejected in v1; do not invent a successful installation for them.
- Code artifacts are retained. Uninstallation, garbage collection, automatic startup at login, and data purges are intentionally not implemented in v1.

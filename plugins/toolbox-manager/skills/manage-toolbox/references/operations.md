# Operations reference

## Native login

`python ENTRY --repo REPO --home HOME --json login antigravity-bridge` opens the installed plugin's supported lightweight login entry when authentication is missing. The same command supports `plugin-importer`, `git-publisher` and `owner-ops`; the latter accepts an actual `--device` from its private inventory. An optional `--request-id` is for retrying the same interaction only. Omit it for a new request; active/unknown interactions are still deduplicated. A descriptor or dispatched process is not a displayed window, and a local completed receipt is not proof of platform access. Read returned status and retain the original business operation before continuing.

## Management commands

All global options precede the subcommand. Examples assume `ENTRY`, `REPO`, and `HOME` have been resolved to real absolute paths; they are not literal paths to execute.

```text
python ENTRY --repo REPO --home HOME --json update-all
python ENTRY --repo REPO --home HOME --json update-all --request-id PREVIOUS_BATCH_ID
python ENTRY --repo REPO --home HOME --json list
python ENTRY --repo REPO --home HOME --json plan grill-me
python ENTRY --repo REPO --home HOME --json install grill-me
python ENTRY --repo REPO --home HOME --json install grill-me --prepare-only
python ENTRY --home HOME --json verify grill-me
python ENTRY --home HOME --json status
python ENTRY --repo REPO --home HOME --json refresh --ref main
python ENTRY --repo SNAPSHOT --home HOME --json update grill-me
python ENTRY --home HOME --json rollback grill-me
```

- Exit 0: requested operation succeeded. Install/update performs native installation by default; `--prepare-only` does not. The old `--register-codex` flag remains compatible with install/update.
- Exit 1: invalid input, unsupported state, permission error, integrity failure, or execution error.
- Exit 3: pending native registration, unhealthy verification, network-capture readiness pending/unknown, isolated-browser extension onboarding pending/unknown, or a reported rollback restart failure.
- Results use `{ "ok": boolean, "result": ... }`; failures use `{ "ok": false, "error": ... }`.
- `native_registered` is the last confirmed registration receipt, not a live guarantee. `codex_session_loaded` remains unknown until a real Codex tool call succeeds.
- For `network-capture`, install/update results additionally contain `registration.capture_readiness`, and register/verify return `capture_readiness` directly. `native_install_verified` is the current exact enabled installation/cache check. `ready` is the plugin's dependency plus successful-interface-detection readiness (`null` if unverified), `dependencies_ready` is its component prerequisite result, and `details` contains versions/sources/states/last install and the component's `next_action` code, also exposed as `component_next_action`. These fields describe preparation, independently of active-session tools or actual packet capture. If native registration completes but preparation remains pending, the CLI exits 3 and preserves the registration receipt. The only component command run by the manager is `python -B <verified-native-cache>/main.py --dependency-status`, outside the mutation lock. No probe executes from source or retained backups. Preparation UI launch arguments appear only after verified native status when preparation/detection is incomplete; the manager itself never executes them or an installer. The installed plugin's authorized preparation workflow handles dependent software, the official licence, Windows UAC, incompatible WinPcap and reboot choices. With explicit user authorization (current request or applicable AGENTS.md) to accept standard software licences/EULAs for a requested install, update or repair, the agent may accept the official licence on the user's behalf and request required installation permissions; mandatory host review and Windows secure-desktop approval still apply. Verify does not start capture, software installation or windows; plan/list/doctor/prepare-only never invoke this component.
- For `isolated-browser` (0.1.6+), install/update return `registration.browser_onboarding`, while register/verify return `browser_onboarding` directly. The result includes `state` and `connection_ready` for actual extension connection, `verification_ready` and per-source `verification` for cookie import readback, `native_install_verified`, `detected_browsers`, `selected_browsers`, `extension_version`, `connected_sources_count` and `manual_install_required`. Combined `ready` is true when both connection and import verification are ready, false while either is incomplete, and null when unknown. The CLI exits 3 for incomplete onboarding even if native registration succeeds or the extension has connected. Empty and failed sources remain distinct. The manager runs only `python -B <verified-native-cache>/main.py --json onboarding-status`, with the mutation lock released. A matching native cache is reused, and mismatched, disabled or redirected cache paths cannot be executed. `prepare_argv` is the verified component command prefix to which the agent appends the user's selected browser IDs as `--browser ID`. `verify_sources_argv` is the command for subsequent per-source fresh-cookie import verification during an authorized onboarding task. The conversation reports the actual persistent extension paths and browser loading instructions; the existing manager GUI displays the same component status and paths. The component's individual import tests are headless and verify the actual import, independently of website login. Manager operations do not launch a setup window, prepare browser hosts or start import tests; plan/list/doctor/prepare-only do not invoke the component, and verify only reads status.
- If the official Codex CLI is unavailable, artifacts/services remain prepared and registration is pending. Use the desktop app's existing Git `codex-toolbox` marketplace to install the plugin, then start a new task. No local marketplace is generated. Report manual installation separately because the manager has no receipt for it.
- Registration calls marketplace-filtered native plugin list only (including the explicit legacy marketplace), adds the exact Git source on main only if absent, and confirms its Git source/root. It checks the source Git origin, main branch and clean worktree (allowing only native install metadata), fetches main and fast-forwards without reset/force or hooks, and updates only the native source revision metadata. It never calls marketplace upgrade, which can refresh unrelated installed caches. It then verifies the published package/dependencies match preparation. Before installing, it reads the enabled native identity/source/version and hashes the actual cache at `CODEX_HOME/plugins/cache/codex-toolbox/NAME/VERSION` (default `~/.codex`). This follows the official [PluginStore](https://github.com/openai/codex/blob/main/codex-rs/plugin-materialization/src/store.rs) layout; the CLI list's `source.path` is the marketplace source, not that cache. Exact matches return `native_action=reused_verified_installation` and synchronize the local receipt without plugin add. Otherwise it installs PLUGIN@codex-toolbox and checks the cache digest plus enabled/version receipt. A failed or timed-out add is reconciled once using the same full checks (`reconciled_verified_installation`); it is never blindly retried. Missing metadata, unreadable or mismatched cache cannot justify reuse. It does not change other installed plugins, force-remove files or alter permissions. `new_session_required` remains true because registration does not prove session loading.
- A legacy PLUGIN@codex-toolbox-managed installation stops registration with a migration message. Existing markets, artifacts and user config are retained; no automatic uninstall/migration is performed.
- `rollback` restores local artifacts/services only; `native_plugin_rolled_back=false`. Native historical rollback with `--register-codex` is rejected without changing state. A subsequent register also refuses if the prepared historical version differs from Git main.
- Plugin MCP files are unchanged. Ensure the published command is available and configure custom service paths through that plugin's documented supported mechanism. The manager does not inject Python paths or TOOLBOX_HOME into Codex's cache.
- Windows official npm Codex shims are resolved to `node_modules/@openai/codex/bin/codex.js` and invoked directly with Node. Unknown shell shims are rejected. Use a native `codex.exe`, the official npm installation, or the desktop app. Do not weaken the sandbox or change unrelated config.
- State lives outside the source checkout: packages, state, history, config, data, logs, run receipts, and source snapshots under HOME. packages/plugins contains retained backups, not an installation market. Old marketplace artifacts remain readable for recovery.
- Services use the `python-http` contract documented by the repository. Unrecognized runners (Docker, Windows Services, npm, pip) are rejected in v1; do not invent a successful installation for them.
- Code artifacts are retained. Uninstallation, garbage collection, automatic startup at login, and data purges are intentionally not implemented in v1.

The optional catalog `marketplace_source` is an HTTP(S) or SSH Git URL without embedded credentials. Preparation saves it per plugin receipt, including when only source metadata changed. Native register validates the exact selected Git source and can work without a source checkout. Legacy receipts/catalogs use the original GitHub URL. Refresh fetches this configured source; it does not silently use checkout origin. Existing client source changes are not automatic.

## Global AGENTS.md management

```text
python ENTRY --repo REPO --json agents status
python ENTRY --repo REPO --json agents diff
python ENTRY --repo REPO --json agents diff --merged REVIEWED_FILE
python ENTRY --repo REPO --json agents apply --merged REVIEWED_FILE --preview-id ID
python ENTRY --repo REPO --json agents apply --replace --preview-id ID
```

The source is the explicitly selected checkout or snapshot's `docs/templates/AGENTS.md`. Local instructions are `CODEX_HOME/AGENTS.md` (default `~/.codex/AGENTS.md`); the root development rules in REPO/AGENTS.md and the manager's `--home` are separate. A cache-only manager with no selected source reports the template unavailable. The agents commands are independent of the optional `--platform` selector and do not perform plugin installation, native CLI calls or remote refreshes.

Status reads presence, paths, exact byte SHA-256, sizes and comparison state. Diff returns `ready_for_preview`, a unified diff and `preview_id` bound to the source and destination paths and bytes, mode and proposed content. Exit 3 on unavailable diff; status still reports missing or invalid files. The apply modes are mutually exclusive and must use the preview for that exact mode and data. Merge mode preserves owner-specific rules when included in REVIEWED_FILE; full replacement is a distinct explicit action. The caller must have the user's actual authorization for the intended change.

Status, diff, plugin updates and normal startup do not create or update the local instruction file. Apply checks source and local content again under a target-specific lock, preserves the old bytes under `CODEX_HOME/.toolbox-agents/backups/` before changing them, stages the new data beside the target, verifies the preview again, and verifies the result after writing. An unchanged target creates no backup. Missing source, invalid UTF-8, links/junctions, non-regular files and inconsistent previews stop the requested write. A concurrent creation of a missing target is rejected. Tests must set CODEX_HOME to a disposable directory.

## “更新全部插件”与“更新全部”

`update-all` 是实际批处理命令，桌面“更新全部”调用同一实现。它统一处理所选来源的已安装 Codex 插件、可管理反重力插件和全局 AGENTS.md；没有变化的项不重复安装、探测或登录。未安装、不支持、禁用、其他来源及未知状态分别报告，不安装新包或迁移市场。显式单平台请求继续使用原逐项命令；`--platform antigravity update-all` 被拒绝以免扩大范围。

`--request-id` 用于同一批次中断后的核对与续接；首次省略时生成并返回 ID。复用 ID 不盲目重放未知写入，完整回执是历史操作结果。返回顶层 `state` 以及 `codex`、`antigravity`、`agents` 三类状态和逐项结果；完整成功为 `completed`、退出 0，失败、未知或待处理为部分完成、退出 3。来源刷新失败不将缓存称为最新版，显式无 Git 快照只比较所选快照。

AGENTS.md 完整采用所选仓库模板，仍经绑定预览、并发校验、备份、写入和读回；无变化不写。独立项失败继续其他项，管理器自身在 Codex 阶段最后更新。组件的安装/登记、准备状态和当前客户端工具加载保持分别报告。具体范围、恢复和限制见[管理 Skill](../SKILL.md#一键全部更新)。

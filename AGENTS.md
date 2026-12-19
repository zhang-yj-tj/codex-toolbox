# Codex Toolbox development

- Release destinations: use git-publisher and the owner’s confirmed persistent publication platform list. Default to every confirmed platform; explicit task-specific subsets and a confirmed single platform are supported. Established codex-toolbox repositories are Gogs (installation source, origin and main) and GitHub (existing main). Additional platforms require an actual configured repository and identity. Publish only reviewed same-history fast-forwards; verify each selected ref. Local installation/configuration is a separate task.
- Windows-first, Python 3.11+, standard library only at runtime. Root `main.py` is the canonical desktop/CLI entry. Keep the management plugin independently runnable using its own `main.py`.
- Read `docs/architecture.md` and `docs/catalog-format.md` before changing installation state or recipes.
- Do not run user-level installs, native Codex registration, login startup, or real server deployment merely to test code. Use explicit `--home` paths in a disposable test directory.
- Use `python main.py lock-catalog` after changing plugin or bundled-service content. Then `python main.py validate` and `python -m unittest discover -s tests -v`.
- Keep catalog hashes pinned. Never treat hashes as publisher authentication. Avoid arbitrary shell commands in recipes, automatic pip/npm install, or force writes to Codex config/cache.
- Retain user data, config and old artifacts across updates. Do not add purge/GC or migrations without a separate design and tests.
- Report `prepared`, native registration and actual Codex tool loading independently. Native integration is not verified by mock CLI tests.
- Public repository: never commit runtime receipts, credentials, `.env`, user paths, logs or personal data.
- For plugin imports/updates, read `plugins/plugin-importer/skills/import-plugin/SKILL.md`. Inspect actual entrypoints and re-audit the final package after adaptation. List retained, changed, added and removed checkpoints with explicit owner decision evidence; enforce the requested checkpoint count/conditions. Any unresolved item stays draft and must not reach the release branch/catalog. All runtime Skills must allow implicit invocation. Retain `IMPORT_REVIEW.md`; do not install locally merely to publish.

# Multi-chat and background-control validation

Original repository regression: 931 tests; 920 passed, 9 skipped, one failure and one error (864.593 seconds). Both failures were obsolete test adapters: the Antigravity health test expected the previous tool count, and the Blender quiet-wrapper test mocked the previous subprocess.run entry rather than the new Popen proxy. After test-only corrections the affected recheck passed (64 tests); production code and security assertions were unchanged. The full suite was not repeated after these test-only changes. The nonactivating authentication and native window-state integration fixtures were enabled; the legacy focusing fixture was disabled.

The construction of synthetic rejection inputs in test_feedback.py was also corrected for public source scanning. All 12 resulting inputs and rejection assertions were preserved; all 15 feedback tests passed again. Production code was unchanged. Secret scanning rules were not relaxed.

Actual Windows fixture acceptance covered launch without activation, minimizing, reading/writing a native Edit while minimized, background restoration and sending the owned window behind other windows, without a foreground change. This is not a guarantee for arbitrary third-party windows, GPU canvases or minimized screenshots.

Five Adobe installations were discovered, and the existing installed desktop controller session lifecycle was checked. Adobe tool registration, UTF-8 protocol routing, per-host contention and durable unknown-launch handling were tested; live Adobe launch, panel readiness and editing remain unverified. Blender, remote-device, network and message tests used isolated/synthetic environments rather than production writes.

See [concurrency scope](plugin-concurrency.md) and each package VALIDATION.json / IMPORT_REVIEW.md. Independent chats still revalidate actual documents, devices, receipts and authorization after waiting; single-call locks do not provide multi-call transactions.

After those checks, a concurrent remote LHomeDesk 0.1.9 upload implementation was integrated with the queued-device changes as 0.1.10. The changed LHomeDesk scope passed 122 focused tests (1 skipped), with no failures/errors and no live remote write. Other production code stayed at the full-run snapshot. The complete suite was not repeated after this scoped integration.

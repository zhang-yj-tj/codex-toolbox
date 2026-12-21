# Targeted code review

Review the changes, files, branch or PR the user names. With no named scope, review the local changes or latest commit if the worktree has no changes. Read the diff, then connected callers, callees, data paths, related tests and requirements. Consider the expected usage and load.

Check in priority order:

1. Correctness and compatibility: wrong results, crashes, boundary values, supported legacy data, callers and shared behavior.
2. Security and data integrity: validation, permissions, secrets, transactions, order of writes, error handling and duplicate requests.
3. Concurrency and scale: races, growing memory, repeated work, expensive queries and hot paths, under the actual expected workload.
4. Verification: missing checks for concrete risky behavior, including regressions a test could reproduce.
5. Simplicity: dead code, duplicate behavior, unused options, unnecessary dependencies or abstractions, and functions mixing unrelated responsibilities.

Confirm each finding against real code and a concrete input or scenario. Verify caller and usage claims by searching references. Describe the consequence, relevant path and line, and smallest correct fix. Treat stylistic preferences as optional and accepted shortcuts as potential risks only when their limits conflict with requirements or likely usage.

Report the most important findings first. Use the user's language. Include severity, evidence, impact and a fix, plus relevant verification gaps. If no issue is found, state what was checked. A review request delivers findings. Implement fixes when requested or when an already-authorized change needs correction to meet its acceptance criteria.

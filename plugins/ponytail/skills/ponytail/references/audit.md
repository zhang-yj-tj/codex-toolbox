# Codebase audit

Audit the scope the user requests. If they request a project audit without naming a narrower target, use the repository. Start with the README, build and deployment configuration, dependencies, entry points and tests. Establish expected usage and load. Trace the principal flows from inputs through persistence to outputs. Prioritize auth, money, writes, external side effects, concurrent jobs and other high-impact paths. For large projects, investigate risk areas deeply and disclose gaps in coverage.

Use the review criteria and evidence requirements in [review](review.md). For redundancy or dead-code findings, search across the relevant tree, including tests, fixtures, config, exports and dynamic references, before proposing deletion. Trace repeated implementations to find the one that should be reused, then recommend a change only when correctness and maintainability justify it.

Deliver ranked findings with file and line evidence, concrete impact, practical repair and relevant verification or coverage limits. Keep the report focused, prioritizing findings that change what the owner should do. Quantify line or dependency reductions only when measured or explicitly calculated. A requested audit is a report. Apply changes as part of a separate authorized implementation task or when the user already requested both audit and repair.

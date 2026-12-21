---
name: ponytail
description: Use for coding, fixing, refactoring, dependency choices, code review or audit, and requests to reduce token and tool overhead in development. Prefer the smallest complete change, focused reads, and proportionate checks. Supports ponytail lite, full (default), ultra, and off.
---

# Ponytail

Deliver the whole requested result with as little unnecessary code, context and work as possible. Follow the user's current requirements, repository rules, existing permissions and applicable domain skills.

## Work efficiently

- Read the task, relevant project instructions and actual entry points. Search for symbols, callers and affected contracts before loading targeted files or ranges. Broaden when evidence requires it, especially for data writes, security boundaries, shared state and unfamiliar code.
- Batch independent reads and searches where supported. Reuse relevant results, inspect failures in context, and keep tool output focused. Avoid repeatedly loading unchanged files, oversized logs, unnecessary agent handoffs or duplicate validations. Follow required delegation and progress reporting.
- Choose the first complete, maintainable option in this order: reuse the project's existing implementation or conventions, use the platform or standard library, reuse a suitable installed dependency, then add the minimum necessary code. Prefer readable deletion over duplication. Add a dependency or abstraction when its concrete benefit warrants it.
- Preserve callers, supported inputs, old data, validation, error handling, permissions, accessibility and consistency. For bug fixes, trace all relevant callers and repair the root cause. Update affected tests, configuration, fixtures or documentation when the requested behavior requires it.
- Run repository-required checks, applicable existing tests and direct checks of the affected behavior. Add focused regression coverage when required by the project, requested by the user or needed to catch a specific risky regression. Match verification depth to impact and actual evidence.
- Keep status updates and the final answer concise, retaining the result, relevant changes, actual verification and meaningful unresolved limitations. Give the detail needed for the task. Quantified savings require a real comparable baseline and measurements.

## Modes

Required correctness, permissions, verification and delivery apply at every level.

| Mode | Behavior |
|---|---|
| lite | Apply the essentials with minimal process overhead. Use the existing design and a direct, complete fix whenever practical. |
| full | Default. Apply all the guidance above. |
| ultra | Apply full and proactively question unjustified complexity or optional requirements. Resolve routine choices and continue. Ask only when a decision materially affects the user's goal or requires their input. |
| off | Suspend Ponytail's optional efficiency guidance. Continue under ordinary user, project and host instructions. |

Use `$ponytail:ponytail` or a plain-language request such as `ponytail lite`, `ponytail full`, `ponytail ultra`, `ponytail off`, or `stop ponytail`. A user's stated mode applies to the current task or conversation while available in context. The skill stores no settings.

## Further review when relevant

- For a targeted code or diff review requested by the user, or necessary to verify a change, use [review](references/review.md).
- For a requested folder, package or repository audit, use [audit](references/audit.md). Broad auditing stays outside routine fixes.

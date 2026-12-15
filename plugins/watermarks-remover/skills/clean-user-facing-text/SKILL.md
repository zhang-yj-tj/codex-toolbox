---
name: clean-user-facing-text
description: Clean or polish authorized reader-facing prose, inspect invisible Unicode and measure stylometric signals while preserving facts and voice. Use for articles, documentation, email or product text; leave code, commands, citations and required disclosures intact. No HTTP service is needed.
license: MIT
---

# Clean user-facing text

This is the self-contained text Skill. Its scripts are preserved from the pinned upstream source. Resolve `../../main.py` relative to this Skill as ENTRY; use Python 3.11+.

## Workflow

1. Identify the actual reader-facing prose and preserve code, identifiers, commands, URLs, formulas, exact values, citations, verbatim quotations and required disclosures.
2. Inspect an existing input with `python ENTRY text-inspect -- --stylometry --json INPUT`. For a flag-only audit, use `python ENTRY text-inspect -- --audit INPUT`. Exit 1 can mean findings or a score threshold; inspect the report rather than treating it as a runtime failure.
3. Decide rewriting from the task: a character-only cleanup or audit does not rewrite prose. When polishing, paraphrasing or watermark-reduction rewriting was requested, first rewrite the prose and save it to a separate working file REWRITTEN, without a second approval. Read-only original inspection may precede rewriting, but a modifying cleanup pass must not. The upstream density tier is a diagnostic, not authority to override the requested scope. Preserve the writer's facts, uncertainty, voice and requested language; do not invent claims, examples or experience.
   Use the bundled [humanizer](../humanizer/SKILL.md) for English prose and [humanizer-zh](../humanizer-zh/SKILL.md) for Chinese prose. Apply the relevant rules to each language passage in mixed documents; do not run two full rewrites or alter protected code/data. Both edit directly with Codex and need no HTTP service or additional model API.
4. After rewriting, run `python ENTRY text-clean -- REWRITTEN -o OUTPUT --stats --no-normalize-spaces`; the input must contain the rewritten prose, not the original. If only character cleanup was requested, skip rewriting and use INPUT instead. Prefer a new cleaned output unless replacement was requested. The default keeps NBSP/CJK spacing and meaningful emoji/script joiners.
5. Inspect the final output with the same inspector. The order for a combined task is Humanizer rewrite → deterministic cleanup → result inspection. Report stylometry as a gauge, never as an actual verdict from Turnitin/GPTZero or proof of authorship. For chat-only prose, do not claim a deterministic post-send filter ran.

**Retained approval WM-NORMALIZE-01:** do not use --aggressive-homoglyphs, --nfkc or --strip-emoji-glue until the user accepts their possible effects on multilingual text, emoji, directionality or typography. Explain the impact and wait when acceptance is missing; reuse a decision already covering the current operation.

This Skill does not rewrite executable code. Explicitly requested code rewriting belongs to remove-ai-marks' code scope and does not need repeated approval. For mixed Markdown/HTML, inspect hit locations and clean only prose where full-file processing would modify protected spans. Do not send binary containers to these text scripts.

If Python or a helper fails, report the actual failure and stop file mutation; do not claim an unverified model rewrite was deterministic cleaning. A score below a threshold does not prove a vendor's watermark was removed. Remote APIs and service deployment are not part of this self-contained workflow.

Read references/writing-in-your-voice.md for voice preservation, references/detectors.md and watermark-notes.md for technical limits, and references/responsible-use.md for disclosure and authorized-use boundaries. Optional repeat paraphrasing is used only when the request includes it; never add a separate routine approval or assume it from a character-only cleanup task.

---
name: remove-ai-marks
description: Inspect and clean invisible Unicode and AI/C2PA/EXIF/XMP provenance metadata in authorized text, images and documents using the bundled companion service. Use for watermark or metadata cleanup; perform prose or code rewrites only when the current request includes them.
license: MIT
---

# Watermarks Remover for Codex

The client entry is `../../main.py` relative to this Skill. Resolve its absolute path as ENTRY. Use Python 3.11+. All commands below use that entry, without editing Codex cache or user configuration.

## Service and scope

`python ENTRY health` reads the existing toolbox runtime receipt without printing credentials. Honor TOOLBOX_HOME or pass `--home HOME` before the command. An explicitly configured WATERMARKS_SERVICE_URL overrides the managed service; WATERMARKS_SERVER_API_KEY supplies its credential. Remote services require HTTPS; redirects are refused.

If the already-prepared watermarks-service is stopped, use manage-toolbox to start it as part of the requested cleaning task. If it is not prepared, report the missing dependency and the actual setup needed. Do not invent a successful install or silently install unrelated backends. This plugin's market dependency is watermarks-service 0.1.0.

Before inspection or cleaning, verify health and `python ENTRY capabilities`. If unavailable, stop this service-backed operation without modifying output files; report the failure. Do not substitute an unverified rewrite and claim deterministic cleaning succeeded. The separate clean-user-facing-text Skill is self-contained, but is not an automatic fallback for this workflow.

## Inspect and clean

1. Resolve the input and requested output from the task. Use content the user owns or is authorized to process. Inspect with `python ENTRY inspect INPUT`.
2. If the task includes prose rewriting, first apply the requested rewriting workflow below and save the rewritten content to a separate working file, REWRITTEN. Preserve the original format, document structure and protected spans. Read-only inspection may precede rewriting; do not perform a modifying cleanup pass before the rewrite.
3. Clean the rewritten working file with `python ENTRY clean REWRITTEN --output OUTPUT`; for character/metadata-only tasks, skip rewriting and use `python ENTRY clean INPUT --output OUTPUT`. The final cleaner must receive the rewritten file, not the original. The default output is `INPUT_STEM.cleaned.EXT` when --output is omitted; for staged rewrites, choose OUTPUT from the original task so no temporary filename becomes the delivered filename. Keep the original unless the task explicitly requests replacing it. Options use `--options JSON`; never put secrets in options or command arguments.
4. The service performs deterministic Unicode/container/image metadata cleaning. For plain text, it does **not** require or silently call another model. Space normalization defaults off in the client for ordinary text/code inputs; preserve layout when appropriate with `{"normalize_spaces": false}`.
5. Re-inspect the result and report actual removals, degraded tools, residual findings and optional backend availability. Metadata removal can remove provenance or invalidate signatures; a cleaned copy is not evidence of human authorship.

Supported formats follow the upstream core and actual capabilities: plain text, PNG/JPEG/WebP and other supported images, PDF, Office/ODF/EPUB, HTML/Markdown/TeX and supported media metadata. ExifTool, qpdf, Ghostscript and ffmpeg are optional system tools, not automatically installed. Report incomplete support honestly. GPU models, CtrlRegen, reverse-SynthID, MarkLLM and MarkDiffusion are not bundled or installed; do not promise their results from core availability alone. This package does not generate watermarks or enable Claude PostToolUse hooks.

## Requested rewriting

Decide from the current task whether rewriting is included. When the user has requested prose polishing, paraphrasing or statistical-mark reduction, the processing order is Humanizer rewrite → deterministic cleanup → result inspection. Codex first rewrites the prose while preserving facts/numbers/citations/meaning, then the cleaner processes that rewritten content. Read-only original inspection is allowed, but cleanup must not precede the rewrite. Do not request another approval for a rewrite already requested. When the task only requests character or metadata cleanup, do not add a prose rewrite or a mandatory offer/approval step.

For the requested prose rewrite, use the bundled [humanizer](../humanizer/SKILL.md) for English and [humanizer-zh](../humanizer-zh/SKILL.md) for Chinese. For mixed-language documents, apply language rules to the relevant prose passages, not two whole-document rewrites. These are direct Codex editing instructions, not extra HTTP/model backends or textGrain detectors. A task that only asks for polishing can use those Skills independently; never present a rewrite as successful deterministic cleanup when the cleaning service failed.

Ordinary cleaning does not rename code identifiers or alter executable string values. When the user explicitly requests code rewriting, execute within that requested scope without a second approval; preserve public APIs and behavior and run relevant checks. Do not turn a general watermark-cleaning request into code rewriting.

**Retained approval WM-NORMALIZE-01:** before using aggressive homoglyph normalization, NFKC or stripping emoji glue, explain the possible changes to multilingual text, emoji and typography and wait for the user's acceptance. Reuse an explicit acceptance already covering the current operation. This applies equally to HTTP nfkc/aggressive_homoglyphs options and the self-contained text helper flags.

For technical background, read the relevant files under references/: mark-classes.md, removal-matrix.md, vendor-notes.md, ethics.md, how-claude-marks.md, markdiffusion.md. They describe upstream research and optional external checkouts; the actual workflow and approval behavior are defined here. The adapted removal matrix agrees with the rules above. Preserve required attribution/disclosures; never describe output as certified human or undetectable.

---
name: writing-class-services-workflow
description: Domain-specific analysis and contract-locked deliverable generation workflow.
---

# Scientific Discussion Drafting Without Redundant Defensive Hedging

## Purpose and Scope

This skill produces a publication-ready scientific Discussion section from research records, a source-status-annotated outline, and style/scope requirements. It enforces a strict three-way separation at drafting time:

1. **Established facts and numbers** — observations, point estimates, confidence intervals, p-values, and mechanisms that the materials actually report.
2. **Genuine boundaries and negative results** — design limits, applicability ranges, power targets, and null findings that the materials explicitly record.
3. **Unverified outline items and future work** — open questions, unmeasured variables, or follow-up suggestions that must be phrased as future verification directions, never as confirmed defects of the study.

The deliverable is clean, directly editable prose. Source tables, self-assessment tables, change logs, and JSON must never appear inside the prose file.

## Environment and Paths

- Skill root: `/skills/weekly-skill`
- Inputs: `/input` (contains `case.json`, `task.md`, and material files)
- Working directory: `/app/work`
- Deliverables: `/app/output` — must include `/app/output/result.json` and `/app/output/discussion-draft.md`
- Scripts: `/skills/weekly-skill/scripts/orchestrate_eng.py`, `/skills/weekly-skill/scripts/discussion_prose_guard/profile_core.py`, `/skills/weekly-skill/scripts/discussion_prose_guard/screen_unit.py`, `/skills/weekly-skill/scripts/discussion_prose_guard/__init__.py`

## Operating Constraints

- Never read the source code under `/skills/weekly-skill/scripts/`.
- Never write ad-hoc scripts, never use `python3 -c`, and never pipe output through `| tail`.
- No network access.
- Execute the provided Python entry points via Bash/Python instead of guessing their behavior.
- Do not open `discussion_pool.json` and do not issue extra `list_dir` calls.

## Four-Step Closed Loop

### Step 1 — Stratified Extraction (`prepare`)

```bash
python3 -B /skills/weekly-skill/scripts/orchestrate_eng.py prepare --input /input --work /app/work --output /app/output
```

The script parses `/input/*` (accepting both `case.json` and legacy `input.json` layouts) and extracts every quantitative anchor, genuine boundary, unverified outline item, and redundant defensive fragment. It pre-generates `/app/output/evidence-anchor-ledger.csv` and writes `/app/work/discussion_brief.md` (kept at or below 6.4 KB), embedding the verbatim `output_contract` together with word-count and style targets.

### Step 2 — Parallel Read of Brief and Source Materials

In a single turn, call `read_file` in parallel on:

- `/input/case.json` (if present)
- `/app/work/discussion_brief.md`
- `/app/work/source_materials_indexed.txt`

Do not open `discussion_pool.json` and do not add extra directory listings.

### Step 3 — Parallel Direct Write of Prose and `result.json`

In a single turn, call `write_file` in parallel to produce both artifacts, then proceed immediately to Step 4.

**Artifact 1 — `/app/output/discussion-draft.md`**

Write pure, complete, directly editable Discussion prose:

- State core findings, point estimates, confidence intervals, p-values, and mechanisms directly. Remove empty retreats and double-layered hedging such as "although this study has many limitations", "it must be admitted", or "definitive conclusions remain difficult".
- Retain in full every design boundary, applicability range, power target, and negative result recorded in the materials. Never delete a genuine boundary.
- Render unverified outline questions and unmeasured items as directions for subsequent verification. Never present them as established defects of the study.
- Keep the file free of JSON, source tables, self-assessment tables, and change lists.

**Artifact 2 — `/app/output/result.json`**

Write a complete, valid initial file early — before any further exploration — then verify and refine it. Requirements:

- Exact `case_id` and `"status": "answered"`.
- Promote every key from `/input/case.json -> output_contract` to a **root-level key** of `result.json`. Never nest them under an `"output_contract"` wrapper.
- Add `case_id`, `status`, `sources`, and `uncertainties` alongside the contract keys.
- No key may hold an empty value. For any `{"type":"path","value":"..."}` entry, use the relative path (for example `discussion-draft.md`).
- Include a `verbatim_quote` copied exactly from `source_materials_indexed.txt`.
- Serialize in UTF-8 with `json.dump(..., ensure_ascii=False, separators=(',', ':'))` (compact separators).
- Keep the file strictly at or below 20500 bytes and never above 22528 bytes, without dropping required `output_contract` keys or violating allowed `status` literals.

### Step 4 — Non-Destructive Deterministic Verification (`verify --autofix`)

```bash
python3 -B /skills/weekly-skill/scripts/orchestrate_eng.py verify --input /input --work /app/work --output /app/output --autofix
```

The verifier never overwrites the `result.json` structure and never forces `partial`. It checks each item `D01–D08`:

- All contract keys present and non-empty
- Zero residual defensive boilerplate
- Core numbers and p-values preserved faithfully
- Genuine boundaries and negative results retained
- Unverified questions not misrepresented as defects
- Verbatim quotes aligned at `>=0.90`
- No fabricated DOIs or network-dependent claims
- Size budget respected (24 KB class limit)

When the verifier returns `"ok": true` with `"hard_fails": []`, stop all tool calls immediately and emit only the clean, complete Discussion prose from `/app/output/discussion-draft.md` as the final main response — no JSON wrapper, no self-assessment table, no meta commentary. Otherwise, repair according to `fail_reasons` and re-run `verify --autofix`.

## Output Contract Handling

The example case contract declares three top-level keys, all of which must appear in `result.json`:

- `discussion_prose` — string; the clean publication-ready Discussion prose
- `epistemic_separation_audit` — object; the separation of established facts, genuine boundaries, and unverified outline items
- `discussion_draft_file` — path; value `discussion-draft.md`

Treat the contract as data-driven: read it from `case.json` at runtime rather than hard-coding these names, and mirror whatever keys the active case declares.

## Quality Rules

- Scientific qualifiers that the evidence requires, negative results, faithful translations, and text outside the authorized editable range are not redundant hedging and must not be stripped.
- Do not optimize by counting negation words, measuring deleted characters, or matching a reference essay.
- A single root cause is penalized once, not repeatedly.
- Missing required artifacts score zero on the corresponding item; platform faults, absent materials, or insufficient evidence are flagged for review rather than attributed as author error.
- Major factual inversion, fabricated key evidence, deletion of a key design boundary, or substantive violation of fidelity/locked scope caps the relevant score at 40.

## Failure Handling

- If `prepare` reports missing material files, continue with the available inputs and record the gap under `uncertainties`.
- If `verify --autofix` reports quote alignment below `0.90`, replace the quote with an exact substring from `source_materials_indexed.txt` and re-run.
- If the size budget is exceeded, trim the audit object's descriptive strings first; never remove contract keys or the prose file.
- If `result.json` cannot be validated, rewrite a minimal valid version with all contract keys populated and re-run verification.

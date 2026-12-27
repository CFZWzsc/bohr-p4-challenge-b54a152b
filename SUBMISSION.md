# SUBMISSION

## 好任务

This skill addresses a recurring problem in scientific manuscript preparation: converting heterogeneous research records into a publication-ready Discussion section without either (a) inflating unverified outline items into claimed defects of the study, or (b) burying genuine findings under stacked defensive hedging. The domain object is a Discussion draft plus a machine-checkable epistemic audit of that draft.

Typical inputs live under `/input`: `case.json` (or a legacy `input.json`) carrying `case_id`, the task statement, and a data-driven `output_contract`; `task.md`; and one or more material files such as result tables, protocol notes, and a source-status-annotated outline. Expected deliverables are written to `/app/output`: `result.json`, whose root keys mirror every key declared in `output_contract` (for example `discussion_prose`, `epistemic_separation_audit`, `discussion_draft_file`) alongside `case_id`, `status`, `sources`, and `uncertainties`; and `discussion-draft.md`, the clean prose artifact referenced by the path-typed contract key.

Applicable scenarios include drafting or revising a Discussion from mixed-status evidence, auditing an existing draft for redundant defensive language, and enforcing a three-way separation between established facts and numbers, genuine boundaries and negative results, and unverified outline items phrased as future verification directions.

Explicit non-goals: the skill does not invent experiments, fabricate citations or DOIs, perform network retrieval, rewrite text outside the authorized editable range, or emit source tables, self-assessment tables, change logs, or JSON inside the prose file. It does not score by counting negation words, measuring deleted characters, or matching a reference essay. Cases with absent materials or insufficient evidence are flagged for review rather than treated as author error.

The task matters because epistemic misattribution in a Discussion is a substantive scientific error, not a stylistic one: a boundary deleted as "hedging" removes a real limitation, and an open question promoted to a defect misrepresents the study. Contract-locked, verifiable output makes that distinction auditable.

## 好作品

Division of labor is explicit. `SKILL.md` defines scope, the three-way separation rule, path conventions, operating constraints, and the four-step closed loop. The Python package under `/skills/weekly-skill/scripts/` does all deterministic work: `discussion_prose_guard/__init__.py` exposes the package surface; `discussion_prose_guard/profile_core.py` holds the extraction and profiling core that parses `/input/*` and classifies quantitative anchors, genuine boundaries, unverified outline items, and redundant defensive fragments; `discussion_prose_guard/screen_unit.py` implements the per-item screening and validation units used by the verifier; and `orchestrate_eng.py` is the single CLI entry point that sequences `prepare` and `verify`. No resource directories are shipped; the package is pure code plus the contract read at runtime from `case.json`.

Main pipeline stages:

1. `prepare` parses `/input/*` (accepting both `case.json` and legacy `input.json` layouts), extracts anchors and boundaries, pre-generates `/app/output/evidence-anchor-ledger.csv`, and writes `/app/work/discussion_brief.md` at or below 6.4 KB with the verbatim `output_contract` embedded.
2. The agent reads the brief, `case.json`, and `/app/work/source_materials_indexed.txt` in parallel, then writes `discussion-draft.md` and `result.json` in parallel.
3. `verify --autofix` runs non-destructive checks over items `D01–D08`: contract keys present and non-empty, zero residual defensive boilerplate, faithful preservation of core numbers and p-values, retention of genuine boundaries and negative results, unverified questions not misrepresented as defects, verbatim quote alignment at `>=0.90`, no fabricated DOIs or network-dependent claims, and the size budget.

Exact invocations:

```bash
python3 -B /skills/weekly-skill/scripts/orchestrate_eng.py prepare --input /input --work /app/work --output /app/output
python3 -B /skills/weekly-skill/scripts/orchestrate_eng.py verify --input /input --work /app/work --output /app/output --autofix
```

Runtime distinguishes three failure classes. Missing materials: `prepare` continues with available inputs and the gap is recorded under `uncertainties` in `result.json`, with `status` remaining `answered`. Insufficient evidence: the affected claim is rendered as a future verification direction and the limitation is surfaced in `uncertainties` and the audit object, never as a confirmed defect. Execution failure: a non-zero exit or `"ok": false` with populated `fail_reasons` triggers targeted repair — quote replacement from an exact substring of `source_materials_indexed.txt`, trimming of audit descriptive strings when over budget, or a minimal valid `result.json` rewrite — followed by a re-run of `verify --autofix`. The verifier never overwrites the `result.json` structure and never forces `partial`.

## 好效果

Quality is enforced by deterministic, locally reproducible controls rather than by prose heuristics. Schema validation confirms every key from `case.json -> output_contract` is promoted to a root-level key of `result.json` (never nested under an `output_contract` wrapper), that no key holds an empty value, and that path-typed entries use relative values such as `discussion-draft.md`. Allowed `status` literals are checked against the enum, and `case_id` must match the input exactly.

Fidelity is checked mechanically: `verbatim_quote` is verified as an exact substring of `source_materials_indexed.txt` with alignment at `>=0.90`, and core numbers, confidence intervals, and p-values are compared against the extracted anchors so that factual inversion or fabricated key evidence is caught. Boundary retention is validated separately from hedging removal, so a genuine design limit or negative result cannot be silently deleted as boilerplate.

Size is controlled by construction: `result.json` is serialized in UTF-8 with `json.dump(..., ensure_ascii=False, separators=(',', ':'))` and kept compact under the 20500-byte target with a hard ceiling of 22528 bytes, while `discussion_brief.md` stays at or below 6.4 KB. Over-budget conditions are resolved by trimming audit descriptive strings first, never by dropping contract keys or the prose file.

Execution is fully offline and deterministic: no network access, no ad-hoc scripts, no `python3 -c`, and no output piping, so repeated runs on the same inputs produce identical ledgers and identical verification verdicts. The local harness replays the provided sample inputs end to end and runs contract self-checks on the generated `result.json` and `discussion-draft.md`, confirming that the closed loop terminates with `"ok": true` and `"hard_fails": []` before the prose is emitted. Graceful fallback covers absent materials, quote misalignment, and budget overflow without masking a real failure.

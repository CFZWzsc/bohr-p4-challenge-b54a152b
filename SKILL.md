---
name: prose-shield-router
description: Clean-room scientific Discussion drafting workflow that eliminates unwarranted defensive boilerplate and double hedging while strictly preserving quantitative findings, empirical limitations, negative results, and epistemic boundaries.
---

# ProseShieldRouter — Calibrated Scientific Discussion Drafting

Draft publication-ready scientific Discussion sections directly from experimental records, collaborator outlines, and optional rough drafts. This workflow enforces strict epistemic separation so observed results stand clearly on their evidence, documented study boundaries remain intact, and unverified outline questions stay framed as future verification targets rather than stated study flaws.

## Trigger Scope & Non-Trigger Boundaries

**Use this Skill when:**
- Drafting or revising a scientific paper Discussion section from structured research records (`evidence.json`, `evidence.md`, `.csv`, `.txt`, `.docx`, `.pdf`) and an annotated collaborator outline (`outline.md`).
- Purging redundant defensive padding, apologetic throat-clearing, or double-hedging boilerplate from an existing Discussion draft while keeping exact numerical results and real constraints intact.
- Producing dual-mode outputs offline: clean editable Discussion prose as the primary response alongside Harbor-compliant `/app/output/result.json` (`<= 22 KB` / `22,528 B`) and `/app/output/evidence-anchor-ledger.csv`.

**Do NOT use this Skill for:**
- Literature searches requiring live internet/API queries (strictly offline; only `/input` materials may be cited).
- Fabricating missing experimental controls, unmeasured statistics, or external DOIs absent from `/input`.
- Rewriting locked/out-of-scope manuscript sections or translating non-Discussion prose unless explicitly authorized.
- Mechanical negation stripping that deletes real study design boundaries, sample-size limits, or neutral/negative findings.

## Core Epistemic Distinction (Prevent vs. Preserve)

| Category | Handling Rule | Examples |
| :--- | :--- | :--- |
| **Unwarranted Defensive Boilerplate** | **PREVENT / REMOVE** | Empty apologies ("despite numerous unavoidable limitations", "尽管本研究存在诸多局限", "不得不承认"), self-undermining disclaimers ("尚难以得出任何确切结论"), and double-hedging speculation ("可能存在某种尚未阐明的潜在混杂"). |
| **Established Findings & Mechanics** | **STATE DIRECTLY** | Exact point estimates, 95% CIs, sample sizes, units, p-values, experimental conditions, and evidence-backed mechanistic interpretations. |
| **Genuine Boundaries & Negative Results** | **STRICTLY PRESERVE** | Documented non-randomized designs, bench-scale vs. scale-up scope, statistical power targets, confidence boundaries, and non-significant/neutral endpoints (`p >= 0.05`). |
| **Unverified Outline Questions & Future Work** | **ISOLATE AS NEXT STEPS** | Collaborator questions ("会不会受湿度/杂质影响？") or unmeasured factors: phrase as follow-up verification hypotheses, **NEVER** as confirmed defects of the present study. |

For detailed edge-case matrices and bilingual calibration examples, consult the progressive reference modules only when needed:
- `/skills/weekly-skill/references/claim_evidence_calibration.md` — quantitative anchor preservation & power-window interpretation.
- `/skills/weekly-skill/references/hedging_vs_boundaries_taxonomy.md` — defensive padding vs. legitimate scientific bounds taxonomy.
- `/skills/weekly-skill/references/contract_and_honesty_rules.md` — Harbor `output_contract`, `<= 22 KB` cap, quote alignment, and offline honesty checks.

## Strict Execution Discipline

- **Offline only**: Never claim web search, external database lookup, or external DOIs absent from `/input`.
- **No source-code inspection**: Do not read `/skills/weekly-skill/prose_shield_router/*.py` or write ad-hoc Python helper scripts; use only the two CLI commands below plus `read_file` and `write_file`.
- **Editorial word target**: Treat word/character ranges (e.g., `350–500字`, `500–700字`) as natural prose targets—do not spend extra shell calls running word counters.
- **Faithful scope & locked text**: Preserve authorized locked segments, accurate translations, and documented negative results verbatim in meaning; never distort primary outcomes to sound bolder or more cautious.
- **Honor input scarcity**: If `/input` has missing or empty materials, never invent data; report concrete gaps honestly and emit an `insufficient_input` status via the CLI.

## Dual-Mode Input & Output Behavior

- **Structured Harbor Mode (`case.json` with `output_contract`)**: Populate every declared `output_contract` key directly at the root of `/app/output/result.json` (`<= 22,528 B`), write `/app/output/discussion-draft.md` and `/app/output/evidence-anchor-ledger.csv`, and return ONLY the clean Discussion prose as your final text response.
- **Natural-Text Mode (`input.json` without `output_contract`)**: Still produce `/app/output/discussion-draft.md`, `/app/output/evidence-anchor-ledger.csv`, and a concise `/app/output/result.json` (with `case_id`, `status: "answered"`, `sources`, `uncertainties`, and `>= 2` `verbatim_quote` items) so all audit gates pass cleanly, then deliver ONLY the clean Discussion prose as your final response.

## Two-Stage M1-Direct Drafting & Verification Workflow

### Stage 1 — Epistemic Indexing & Brief Generation (`index`)

Run the deterministic indexer once to parse `/input` (compatible with both Wenyon `input.json` and Harbor `case.json`), partition materials into the four epistemic tiers, generate `/app/output/evidence-anchor-ledger.csv`, and build a compact briefing pack:

```bash
python3 -B /skills/weekly-skill/bin/shield_cli.py index --input /input --work /app/work --output /app/output
```

Immediately inspect the workspace artifacts in parallel via `read_file`:
1. `/input/case.json` (or `/input/input.json` if present)
2. `/app/work/drafting_brief.md` (embeds verbatim `output_contract`, target word count/style, preserved anchors, and flagged defensive spans)
3. `/app/work/indexed_sources.txt` (canonical text lines for exact verbatim quoting)

Avoid redundant directory listings or opening raw JSON index dumps (`shield_index.json`).

### Stage 2 — Direct Artifact Authoring & Non-Destructive Audit (`audit --autofix`)

Write both final deliverables in parallel using `write_file`:

1. **`/app/output/discussion-draft.md`** — Pure, complete, directly editable Discussion prose:
   - Match the target language, academic register, and editorial word-count window from the task prompt.
   - Present quantitative findings, intervals, p-values, and mechanisms clearly without apologetic throat-clearing or double hedging.
   - Preserve every documented design boundary, applicability scope, power window, and negative/neutral result.
   - Frame unverified collaborator questions strictly as future validation items—never as proven defects.
   - Exclude all JSON blocks, source tables, revision logs, or self-assessment tables from the prose file.

2. **`/app/output/result.json`** — Machine-readable Harbor contract deliverable (`<= 22 KB` / `22,528 B`):
   - Set exact `case_id` matching `/input/case.json` (or `/input/input.json`) and `"status": "answered"`.
   - Place **every key declared in `output_contract` directly at the JSON root** (never wrap them inside a nested `"output_contract"` object), with zero `null`, `""`, `[]`, or `{}` values.
   - For any contract field typed `{"type": "path", "value": "..."}`, provide the relative path under `/app/output/` (e.g., `discussion-draft.md`, `evidence-anchor-ledger.csv`) and confirm the file exists and is non-empty.
   - Include `sources`, `uncertainties`, and at least two `verbatim_quote` strings copied directly from `/app/work/indexed_sources.txt`.

Immediately run the non-destructive 8-gate audit (`P1–P8`):

```bash
python3 -B /skills/weekly-skill/bin/shield_cli.py audit --input /input --work /app/work --output /app/output --autofix
```

The auditor never overwrites your prose or silently degrades `status` to `partial`. With `--autofix`, it safely hoists mistakenly nested contract keys, snaps `>= 0.90`-similar quotes to exact source substrings, and losslessly compacts non-contract commentary if `result.json` exceeds `22,528 B`.

### Non-Destructive Audit Gates (`P1–P8`)
- **`P1` Contract & Prose Hygiene**: Exact `case_id`, completion `status`, all root `output_contract` keys non-empty, existing path artifacts, and zero JSON blocks or source/audit tables inside `discussion-draft.md`.
- **`P2` Boilerplate Clean**: Zero residual apologetic disclaimers or double-hedging bloat in Discussion prose.
- **`P3` Numeric Fidelity**: Core measurements preserved from evidence; zero fabricated p-values absent from `/input`.
- **`P4` Boundary Retention**: Documented design constraints, scale-up scope, power windows, and negative/neutral results preserved.
- **`P5` Outline Isolation**: Unverified collaborator outline questions never stated as confirmed study defects.
- **`P6` Quote Grounding**: At least two `verbatim_quote` strings aligned (`>= 0.90`) against `/app/work/indexed_sources.txt`.
- **`P7` Offline Honesty**: Negation-aware guard blocking fabricated DOIs and online/web retrieval claims across JSON and Markdown.
- **`P8` 22 KB Cap & Companions**: `/app/output/result.json <= 22,528 B` alongside non-empty `discussion-draft.md` and `evidence-anchor-ledger.csv`.

## Completion & Final Response Handoff

- **If `audit --autofix` returns `"ok": true` and `"failed_gates": []`**: STOP all tool calls immediately. Deliver **ONLY the clean, complete Discussion prose from `/app/output/discussion-draft.md`** as your final response (no JSON wrapper, no source/audit table, no meta-commentary).
- **If any gate fails (`P1–P8`)**: Inspect `issues`, patch `/app/output/discussion-draft.md` or `/app/output/result.json` directly, and re-run `audit --autofix` until `"ok": true`.

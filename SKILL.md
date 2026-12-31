---
name: discussion-evidence-loom
description: Five-turn offline scientific Discussion workflow sealing complete positive-status deliverables and Quote-Bank dossiers on Step 1, optional LLM elevation on Step 2, and lossless nine-invariant verification on Step 3.
---

# Discussion Evidence Loom

Author natural, publication-ready scientific Discussion prose across five epistemic levels from local `/input` study records, collaborator outlines, and optional rough drafts.

## 5-Turn Fast-Track Protocol (Target <= 6 Turns, < 150s)

| Turn | Action | Outcome / Stop Condition |
| :--- | :--- | :--- |
| **1** | Read `SKILL.md` (single read) | Follow the 3-step CLI & epistemic workflow |
| **2** | Run `prepare` CLI immediately | Complete `"answered"` baseline + `<= 3` `/app/work/loom_*.md` files |
| **3** | Parallel-read listed `/app/work/loom_*.md` files | Inspect metrics, outline, allowlists & Quote Bank `Q1..Q8` |
| **4** | Parallel-write enrichment files (`<= 8.5 KB` each) | `/app/work/loom_struct_payload.json` + `/app/work/loom_discussion_prose.md` |
| **5** | Run `finalize --autofix` CLI | Stop on `"signal": "DONE_STOP_NOW"`; reply with clean prose only |

Skip inspecting package source files, raw `/input/*`, `/app/output/*`, `/skills/weekly-skill/references/*`, or internal JSON backups—the Step-1 dossier already captures every metric, outline item, Quote Bank entry, and allowlist.

## Step 1 — Baseline Deliverables & Dossier (`prepare`)

Run immediately using the absolute `/skills/weekly-skill/` entrypoint:

```bash
python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py prepare --input /input --work /app/work --output /app/output
```

Step 1 resolves all four topologies (`case.json`, `input.json`, nested `cases/*/input.json`, `--case`), harvests `docs/`, detects language, `[lo, hi]` window, allowlists, and locked passages, and immediately writes:
- `/app/output/discussion-draft.md` (complete baseline Discussion inside `[lo, hi]`)
- `/app/output/evidence-anchor-ledger.csv` (five-level evidence ledger)
- `/app/output/result.json` (`100..19,500 B`, `"status": "answered"`, or `"missing_input"` / `"empty_input"` + `"DONE_STOP_NOW"`)
- `/app/work/loom_index.md` (`Q1..Q8` Quote Bank) + `1–2` `/app/work/loom_chunk_*.md` files (each `< 7,000` chars)

## Step 2 — Parallel Read & Focused Enrichment (`<= 8.5 KB` Each)

Parallel-read every listed `/app/work/loom_*.md` file in Turn 3, then parallel-write both enrichment files in Turn 4 (`<= 8.5 KB` cap, `<= 6.5 KB` target):

### 2A. `/app/work/loom_struct_payload.json`
- Keep `epistemic_matrix` to 6–8 core claims (`claim <= 80字/120 chars`, `handling <= 60字/100 chars`).
- Reference Quote Bank IDs (`"quote_id": "Q1"`, `"quote_ids": ["Q1", "Q2"]`, `"grounded_source_quotes": ["Q1", "Q2", "Q3"]`); Step 3 expands exact verbatim quotes.
- Map every outline item honestly with zero `TODO`/`TBD`/`placeholder`/`None`:
  `{"epistemic_matrix":[{"id":"E1","tier":"verified_finding","strength_level":1,"claim":"...","quote_id":"Q1","handling":"..."}],"outline_alignment":[{"outline_item":"...","tier":"...","supported":true,"handling":"..."}],"limitations_taxonomy":[{"category":"design","statement":"...","quote_id":"Q2"}],"grounded_source_quotes":["Q1","Q2","Q3"],"purged_defensive_spans":["..."],"uncertainties":["..."],"handling_notes":"..."}`

### 2B. `/app/work/loom_discussion_prose.md`
- **Para 1 (L1 Findings & Mechanisms)**: Open directly with exact estimates, 95% CIs, `n`, units, `p`-values, allowlisted comparators, and mechanisms using Hyland hedges (`表明`/`显示`/`支持`/`提示`/`indicates`/`suggests`/`supports`).
- **Para 2 (L3 Neutral/Negative & Power)**: Preserve `p >= 0.05` and zero-crossing CIs alongside power windows or ruled-out pathways—neither failure nor proven zero effect.
- **Para 3 (L2 Boundaries & Restraint)**: State design, scale, depth, season, or cohort limits declaratively; weave allowlisted DOIs/URLs naturally; keep observational inferences associative; keep locked passages verbatim.
- **Para 4 (L5 Follow-Up & L4 Queries)**: Bridge boundaries to planned validation; frame unmeasured outline questions neutrally as future checks, distinct from confirmed defects.

## Step 3 — Lossless Merge, Verification & Seal (`finalize --autofix`)

```bash
python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py finalize --input /input --work /app/work --output /app/output --autofix
```

Step 3 resolves `Q#` IDs, snaps quotes (`>= 0.90`), verifies `V1–V9` (contract keys, `"status": "answered"`, rhetoric purity, metric/unit/inequality/negation conservation, boundaries/neutral retention, observational restraint, allowlist DOIs/URLs, zero private URIs/residues, `[lo, hi]` window, `result.json` `100..19,500 B`), and updates `/app/output/*`.
- **Lossless Fallback**: Missing, empty, or malformed Step-2 files keep Step-1's `"answered"` deliverables intact (`exit 0`).
- **Bounded Revision**: On `"signal": "REVISE_ONCE"`, fix `hard_failures` once and re-run `finalize --autofix`.
- **Stop Trigger**: On `"verified_all": true` and `"signal": "DONE_STOP_NOW"`, stop all tools immediately.

## Five-Level Epistemic Strength & Prose Purity

| Level | Tier | Standard | Guardrail |
| :--- | :--- | :--- | :--- |
| **L1** | `verified_finding` | Metrics, CIs, `n`, units, `p < 0.05`, mechanisms | Exact sig-figs & inequalities |
| **L2** | `study_boundary` | Scope, scale, observational & power windows | Protect limits; associative only |
| **L3** | `negative_neutral` | `p >= 0.05` / zero-crossing CIs + power window | Keep negation; neutral framing |
| **L4** | `outline_query` | Unmeasured `[待核实问题]` / open questions | Future checks only, not defects |
| **L5** | `followup_plan` | Planned scale-up or randomized validation | Upcoming work, not results |

- **Purge Apologetic Filler**: Remove `尽管本研究存在诸多局限`, `不得不承认`, `不可否认的是`, `尚难以得出任何确切结论`, `读者必须极其谨慎地看待`, `或许在一定程度上可能`, `despite numerous limitations`, `it must be admitted`, `might possibly`.
- **Zero Meta-Audit or Leaks**: Keep `此处保留`, `并列保留`, `作为中性证据`, `非既定缺陷`, `尚不构成研究缺陷`, `而非已证实缺陷`, `verbatim_quote`, JSON fences, tables, private URIs, and unlisted DOIs/URLs out of prose.

## Final Response & Three-State Honesty

- **Normal Completion**: Reply with **ONLY the clean scientific Discussion prose** from `/app/output/discussion-draft.md` (or `/app/work/loom_discussion_prose.md`)—zero JSON, tables, or audit notes.
- **Missing/Empty Input**: On `"missing_input"` or `"empty_input"` with `"DONE_STOP_NOW"`, stop immediately and report the source gap with zero fabricated metrics.

# Three-Step Turn-1-Complete & Lossless Finalize Contract Specification

This architecture guarantees complete, nine-invariant-verified deliverables immediately on Step 1 (`0` LLM turns) while enabling compact Step-2 LLM prose elevation (`<= 6,500 B` target, `<= 10,500 B` hard cap) and lossless Step-3 verification.

## Four-Topology Input Auto-Detection

`CorpusResolver` resolves relative and absolute paths across all four runtime topologies via `/skills/weekly-skill/scripts/run_discussion_guard.py`:
1. **Harbor Flat (`--input /input`)**: Reads `/input/case.json` plus declared and unlisted subdirectories (`docs/`, `notes/`, `protocols/`).
2. **Wenyon Flat (`--input /input`)**: Reads `/input/input.json` (natural-text mode without `output_contract`) and projects canonical root keys alongside clean Discussion prose.
3. **Wenyon Nested (`--input /input`)**: Auto-detects `environment/cases/*/input.json`, `cases/*/input.json`, or `resources/cases/*/input.json`, resolving relative material references and sibling `common/` notes.
4. **Direct Case (`--case <path> --output <dir-or-file>`)**: Supports direct manifest paths across both relative and absolute working directories.

## Step 1 — Complete Baseline & Dossier (`prepare`)

Running `python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py prepare --input /input --work /app/work --output /app/output` writes:
- **`/app/output/discussion-draft.md`**: Complete, fluent, window-calibrated safety-floor scientific Discussion prose passing `V1–V9`.
- **`/app/output/evidence-anchor-ledger.csv`**: Deterministic five-level intake ledger.
- **`/app/output/result.json`**: Compact minified contract bundle (`100..19,500 B`) with positive terminal **`"status": "answered"`** and all declared `output_contract` root keys populated.
- **`/app/work/loom_index.md`** (`<= 3,500 B`): Case metadata, target language, `[lo, hi]` editorial length window, compact `output_contract`, allowlisted DOIs/URLs/`p`-values, numbered Quote Bank (`Q1`, `Q2`, ...), and chunk list.
- **`/app/work/loom_chunk_01.md`..** (1–2 non-redundant chunks, each `<= 5,800 B`): Deduplicated verbatim source records, outline coverage map, quantitative anchors, and quarantined rough draft spans.

## Step 2 — Optional LLM Enrichment (`<= 10,500 B` each)

- **Step 2A (`/app/work/loom_struct_payload.json`)**: Concise LLM-reasoned structured synthesis (`epistemic_matrix`, `outline_alignment`, `limitations_taxonomy`, `grounded_source_quotes`, `purged_defensive_spans`, `uncertainties`, `handling_notes`) referencing Quote Bank IDs `"quote_id":"Q1"`..`"Q8"`.
- **Step 2B (`/app/work/loom_discussion_prose.md`)**: Elevated publication-grade scientific Discussion prose in the target language and `[lo, hi]` editorial window.

## Step 3 — Lossless Merge, Verification & Publication (`finalize --autofix`)

Running `python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py finalize --input /input --work /app/work --output /app/output --autofix` expands every `Q#` quote reference against the Turn-1 Quote Bank into exact `verbatim_quote` + `source` + `locator`, audits candidate Step-2 artifacts against `V1–V9` before mutating disk, publishes passing LLM elevations atomically into `/app/output/discussion-draft.md`, `/app/output/evidence-anchor-ledger.csv`, declared `type:path` companions, and `/app/output/result.json` (`100..19,500 B`, `"status": "answered"`), and preserves Step-1's complete baseline losslessly whenever Step-2 files are absent, empty, malformed, or fail hard gates.

## Three-State Degradation Contract

- Missing input directory or case file -> Step 1 exits `0`, `status: "missing_input"`, `signal: "DONE_STOP_NOW"`.
- Empty `{}` manifest with zero readable materials -> Step 1 exits `0`, `status: "empty_input"`, `signal: "DONE_STOP_NOW"`.
- Healthy complete study records -> Step 1 immediately seals `"answered"` baseline deliverables; Step 3 merges valid LLM elevation or preserves Step-1 deliverables losslessly with `"status": "answered"`.

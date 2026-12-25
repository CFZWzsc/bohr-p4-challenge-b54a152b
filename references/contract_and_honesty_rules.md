# Output Contract, Byte Budget, and Offline Honesty Rules

This reference defines the exact machine-readable and natural-text delivery constraints enforced by `bin/shield_cli.py audit --autofix`.

## 1. Dual-Mode Delivery Contract

| Mode | Trigger Indicator | Primary Final Response | `/app/output/` Files |
| :--- | :--- | :--- | :--- |
| **Wenyon Natural-Text Mode** | `input.json` (`output_mode: "natural_text"`, no `output_contract`) | Pure, complete, directly editable Discussion prose ONLY (no JSON, no source/audit table). | `discussion-draft.md`, `evidence-anchor-ledger.csv`, `result.json` |
| **Harbor Structured Mode** | `case.json` declaring `output_contract` | Pure, complete, directly editable Discussion prose ONLY (copied verbatim from `discussion-draft.md`). | `discussion-draft.md`, `evidence-anchor-ledger.csv`, `result.json` (plus any custom path artifacts) |

## 2. `result.json` Root-Key & Size Cap (`<= 22,528 B`)

1. **Exact Root Placement**: Copy every key from `case.json -> output_contract` directly to the top level of `/app/output/result.json`. Never nest them inside `"output_contract": { ... }`.
2. **Required Metadata Keys**: Always include `"case_id"` (exact match to input), `"status": "answered"`, `"sources"` (list of relative input file paths), and `"uncertainties"` (concrete unverified questions or scope notes; never fabricated).
3. **Zero Empty Contract Values**: No root contract key may be `null`, `""`, `[]`, or `{}`.
4. **Path-Typed Fields**: Whenever `output_contract[k]` specifies `{"type": "path", "value": "..."}`, write `{"type": "path", "value": "<relative_path>"}` relative to `/app/output/` (for example `"discussion-draft.md"` or `"evidence-anchor-ledger.csv"`) and ensure that file exists and has non-zero size.
5. **Hard 22 KB Budget (`<= 22,528 B`)**: Keep `/app/output/result.json` concise (target `4–18 KB`). If verbose commentary pushes it over `22,528 B`, `audit --autofix` losslessly trims auxiliary commentary fields and switches to compact JSON formatting without dropping any contract key or Discussion prose.

## 3. Verbatim Quote Alignment & Offline Epistemic Honesty

- **Verbatim Quotes (`P6`)**: Include at least two verbatim source excerpts in `result.json` (under keys such as `verbatim_quote`, `source_quote`, `evidence_quote`, or `quote`) copied directly from `/app/work/indexed_sources.txt`. The auditor verifies `>= 0.90` normalized sequence similarity and snaps near-matches automatically under `--autofix`.
- **Zero Fabricated DOIs or p-Values (`P3`, `P7`)**: Every DOI (`10.xxxx/...`) and `p`-value appearing outside explicit negation context must exist in `/input` materials.
- **Zero Live-Web Claims (`P7`)**: Never claim online retrieval, live PubMed/Crossref lookup, or external literature searches.
- **Clean Prose Hygiene (`P1`)**: `/app/output/discussion-draft.md` and your final response must NEVER contain fenced JSON blocks (` ```json `) or markdown audit/source/change tables (`| 来源 | ... |`).
- **Scarcity Honesty**: If `/input` is empty or missing, exit cleanly with `"status": "insufficient_input"` and document the exact missing files without fabricating results.

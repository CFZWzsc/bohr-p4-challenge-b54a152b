# Five-Level Epistemic Strength Lattice & Outline Coverage Rules

During Turn 1 (`prepare`), every sentence from `/input` records, protocol documents, quantitative tables, and collaborator outlines is clustered via union-find deduplication and classified into five epistemic strength levels before the LLM authors Turn-3A and Turn-3B deliverables.

## Five-Level Strength Taxonomy

| Level & Tier | Trigger Signals (ZH & EN) | Authoring Action | Forbidden Distortion |
| :--- | :--- | :--- | :--- |
| **L1 `verified_finding`** | Point estimates, 95% CIs, sample `n`, units, `p < 0.05`, mechanistic assay records (PALS, mcrA, carbon flux), quantitative comparators | Open directly with exact values, units, intervals, and evidence-backed mechanisms | Rounding away precision, softening verified findings with apologies, inverting inequalities |
| **L2 `study_boundary`** | Non-randomized/observational design, single-season or bench-scale limits, sampling depth limits, statistical power thresholds (`80%`/`85%`) | State applicability scope and pre-specified power windows declaratively | Deleting real design constraints as though they were defensive padding |
| **L3 `negative_neutral`** | `p >= 0.05`, zero-crossing 95% CIs, `未呈现统计学显著衰减`, `中性证据`, `中性结果`, `未见显著差异`, `no statistically significant`, `neutral evidence`, `null result` | Preserve exact neutral estimates and pair them with power windows or excluded competing mechanisms | Calling neutral findings a study failure, flipping negation, or claiming absolute zero effect |
| **L4 `outline_query`** | `[待核实问题]`, `当前记录未测定`, `本批次未测`, `会不会...?`, `是否因...?`, `unverified question`, `not measured` | Place neutrally in closing paragraph solely as unmeasured future verification targets | Promoting an unmeasured collaborator question into a confirmed defect or proven confounder |
| **L5 `followup_plan`** | `[后续工作]`, `下一阶段`, `中试放大`, `涡度协方差`, `pilot scale`, `next-stage monitoring` | Bridge naturally from L2 boundaries to planned upcoming validation campaigns | Presenting unexecuted future steps as completed findings |
| **L0 `defensive_noise`** | Legacy rough drafts containing empty apologies, double hedging, or self-undermining retreats | Quarantine in dossier chunks and log removed spans in Turn-3A `purged_defensive_spans` | Copying boilerplate apologies into Turn-3B Discussion prose |

## Outline Coverage & Unlisted Subdirectory Harvesting

All numbered or bulleted outline points are indexed with an explicit evidence-support status (`SUPPORTED_IN_RECORDS`, `UNMEASURED_OR_FUTURE`, or `CHECK_EVIDENCE_SUPPORT`) inside `/app/work/loom_chunk_*.md` so Turn-3A maps every outline point honestly without fabricating evidence for unsupported items. Materials in unlisted subdirectories (`docs/`, `protocols/`, `notes/`) are harvested recursively so protocol DOIs and URLs automatically enter the case allowlist.

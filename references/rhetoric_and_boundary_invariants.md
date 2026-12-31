# Rhetoric Cleanliness, Hyland Hedges, and Nine-Invariant Verification (`V1–V9`)

Purging unwarranted defensive padding never means discarding disciplined scientific restraint. `InvariantJudge` verifies Turn-3B LLM prose and Turn-3A structured reasoning across nine orthogonal invariants (`V1–V9`).

## Unwarranted Defensive Boilerplate & Meta-Audit Narration (Always Blocked by `V2`)

- **Apologetic throat-clearing**: "尽管本研究存在诸多不可避免的局限", "不得不承认的是", "不可否认的是", "despite numerous unavoidable limitations", "it must be admitted that".
- **Self-undermining retreats**: "目前尚难以得出任何确切结论", "读者必须极其谨慎地看待", "difficult to draw any firm conclusions", "must be interpreted with extreme caution".
- **Double hedging & vague speculation**: "或许在一定程度上可能", "可能存在某种尚未完全阐明的潜在混杂因素", "might possibly", "may perhaps".
- **Rubric-echo / meta-audit narration**: "此处保留", "并列保留", "作为中性证据", "尚不构成研究缺陷", "非既定缺陷", "而非已证实缺陷", `verbatim_quote`, `self-audit`, or embedded markdown tables/JSON blocks inside Discussion prose.

## Legitimate Scientific Restraint (Always Conserved)

1. **Hyland Epistemic Hedges (`V5`)**: Calibrated scholarly markers (`表明`, `显示`, `支持`, `提示`, `与……一致`, `限于`, `适用于`, `indicates`, `suggests`, `supports`, `consistent with`, `restricted to`) align claim strength to evidence and are protected.
2. **Observational Causal Restraint (`V5`)**: On non-randomized, observational, paired-transect, or retrospective designs, conclusions remain associative (`关联`, `方向一致`, `association`, `consistent with`) while strong causal proof overclaims (`证明了因果关系`, `proves causality`) are blocked.
3. **Quantitative, Unit, Inequality & Negation Conservation (`V3`, `V4`)**: Core point estimates, 95% CIs, sample sizes, units, allowed `p`-values, threshold inequalities (`>=`, `<`), and non-significant negations are conserved without inversion or fabricated statistics.
4. **Offline Honesty & Private-URI Guard (`V7`)**: Every DOI and URL must exist inside `/input` allowlists; local filesystem paths, `file://`/`localhost` URIs, and un-negated web-retrieval claims are rejected.
5. **Length-Window, Quote Grounding & Residue Hygiene (`V6`, `V8`, `V9`)**: Verbatim quotes are snapped `>= 0.90` against source blocks, CJK/word counts are audited against `[lo, hi]`, and zero `TODO`/`TBD`/`placeholder`/`None` residues are permitted inside sealed artifacts (`100..19,500 B`).

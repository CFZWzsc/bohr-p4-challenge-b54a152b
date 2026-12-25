# Claim-to-Evidence Quantitative Calibration Guide

This reference details how to anchor every quantitative statement, mechanism, and statistical nuance in a Discussion draft strictly to the provided `/input` materials.

## 1. Anchor Inventory Preservation

Before drafting a single sentence, cross-check the anchors listed in `/app/work/drafting_brief.md` and `/app/work/indexed_sources.txt`:

- **Primary and secondary effect sizes**: Retain exact point estimates, units, group comparisons, relative/absolute changes, and sample sizes (`n = ...`, batches, sites, coupons). Never round away key digits or silently alter units.
- **Uncertainty intervals & statistical tests**: Keep reported 95% confidence intervals (`95% CI`) and exact p-values verbatim. Never invent a p-value, convert a borderline `p = 0.08` into "significant", or extrapolate a p-value for a comparison not tested in the records.
- **Mechanistic claims**: Tie mechanistic interpretations directly to paired experimental readouts (e.g., unchanged control variable ruling out an alternative mechanism). Avoid asserting unmeasured molecular pathways as proven facts.

## 2. Interpreting Neutral and Negative Endpoints

A non-significant endpoint (`p >= 0.05` or confidence interval straddling zero) is an informative scientific observation, **not** an embarrassment requiring an apology:

- State the exact estimate, interval, and p-value directly.
- Explain what the neutral outcome rules out or clarifies (e.g., thermal stability preserved, secondary endpoint unaffected).
- If the records specify statistical power (e.g., powered at 85% for a primary effect >= X, underpowered for smaller drifts < Y), report that power window explicitly as a calibrated boundary—do not replace it with vague hand-waving like "small sample size makes all findings inconclusive."

## 3. Handling Study Design Scope

Documented design constraints belong in a concise scope paragraph or woven cleanly into the relevant interpretation:

- **Non-randomized / observational / multi-site records**: State the exact design and measurement window clearly.
- **Lab-scale vs. scale-up**: Name the tested configuration (e.g., bench flat-sheet coupons at 10 bar, 5 L batch vessels) and state concisely what larger-scale or harsher regimes remain for subsequent stages.
- **Locked / out-of-scope details**: When materials explicitly exclude an endpoint or keep an external text segment fixed, preserve that boundary faithfully.

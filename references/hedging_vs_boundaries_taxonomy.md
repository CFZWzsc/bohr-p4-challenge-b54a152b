# Defensive Boilerplate vs. Genuine Scientific Boundaries Taxonomy

Removing redundant defensive phrasing does **not** mean making a Discussion overconfident. The goal is surgical epistemic accuracy: strip unsupported self-undermining rhetoric while defending every real scientific boundary documented in `/input`.

## 1. Four-Bucket Classification Matrix

### Bucket A — Unwarranted Defensive Boilerplate (MUST REMOVE / PREVENT)
- **Apologetic throat-clearing**:
  - ZH: "尽管本研究存在诸多不可避免的局限……" / "不得不承认的是……" / "不可否认的是本研究存在明显不足……" / "必须极其谨慎地看待上述初步发现"
  - EN: "We must cautiously acknowledge numerous limitations..." / "Unfortunately, this study suffers from multiple flaws..." / "Admittedly, our findings are merely preliminary and inconclusive..."
- **Double hedging & empty retreat**:
  - ZH: "可能存在某种尚未完全阐明的潜在混杂因素……" / "尚难以得出任何确切结论" / "或将在一定程度上可能削弱本研究全部结论"
  - EN: "It cannot be ruled out that unknown confounders invalidate our conclusions..." / "It may possibly be somewhat difficult to draw any definite conclusion..."
- **Symptom**: Adds zero concrete experimental information, contradicts or dilutes solid primary data, and does not trace back to any record in `evidence.json` / `evidence.md`.

### Bucket B — Genuine Empirical Boundaries & Negative Results (MUST PRESERVE)
- Explicit design conditions documented in evidence: observational or non-randomized setup, batch/site count, temperature/pressure/duration window, single-stage laboratory geometry.
- Statistical power boundaries: what effect magnitude the sample size was powered to detect vs. smaller fluctuations below detection power.
- Negative or neutral results: non-significant secondary endpoints with exact point estimates, 95% CIs, and p-values.
- Faithful wording for authorized preserved text or translation constraints.

### Bucket C — Unverified Collaborator Outline Questions (ISOLATE AS FUTURE VERIFICATION)
- Outline entries marked `[待核实]` / `[待确认]` / `[open question]` or phrased as collaborator queries ("会不会还有别的因素影响……？", "未测定……").
- **Fatal error to avoid**: Rewriting an unmeasured question as "构成本研究已证实的缺陷" ("represents a confirmed flaw of this study").
- **Correct phrasing**: Explicitly label it as an unmeasured factor outside the current dataset and position it cleanly as a targeted verification item for the next experimental phase.

### Bucket D — Verified Future Work & Follow-up Design (CONCISE HANDOFF)
- Concrete next-stage milestones listed in the outline or records (e.g., pilot-scale module testing, humidified feed trials, longitudinal validation). Connect them logically to the documented scope boundary at the close of the Discussion.

## 2. Before / After Calibration Pattern

- **Bad (Defensive Bloat + Defect Fabrication)**: "尽管本研究存在诸多局限，不得不承认结果尚难以定论；进气水汽竞争吸附构成本研究确凿缺陷，严重削弱了选择性提升。"
- **Good (Calibrated Prose)**: "当前测定仅覆盖 35 °C、10 bar 干燥混合气下的平板膜单级评价，尚未涉及 40 bar 含酸气中空纤维组件工况；提纲中提及的微量水汽对自由体积竞争吸附的影响在本次批次中未测定，可作为下一阶段含湿工况中试的专项验证目标。"

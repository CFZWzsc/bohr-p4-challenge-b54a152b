"""Non-blocking fidelity inspector checking R1-R4 Discussion drafting rules without forcing hard blocks."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .epistemic_classifier import EpistemicLedger, _BOUNDARY_ANCHOR_VOCAB, _PVAL_RE
from .source_harvest import HarvestEnvelope

_SENT_BOUNDARY_RE = re.compile(r"(?<=[。！？!?；;\n])\s*")
_CLAUSE_BOUNDARY_RE = re.compile(r"[，,；;。！？!?\n]+")

_BOILERPLATE_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "apologetic_disclaimer",
        "high",
        re.compile(
            r"(?:尽管本研究存在诸多(?:不可避免的)?局限|不得不承认|尚难以得出任何确切结论|"
            r"结论仅供参考|despite\s+numerous\s+(?:unavoidable\s+)?limitations|"
            r"no\s+definitive\s+conclusions?\s+can\s+be\s+drawn)",
            re.IGNORECASE,
        ),
    ),
    (
        "double_hedging_stack",
        "high",
        re.compile(
            r"(?:或许可能|可能似乎|似乎在一定程度上可能|可能大致倾向于|"
            r"may\s+perhaps\s+tentatively|might\s+possibly\s+seem)",
            re.IGNORECASE,
        ),
    ),
    (
        "empty_future_cliche",
        "advisory",
        re.compile(
            r"(?:未来仍需大量(?:进一步|大规模)?研究加以证实|读者仍应保持高度谨慎|"
            r"more\s+research\s+is\s+desperately\s+needed|it\s+is\s+important\s+to\s+note\s+that)",
            re.IGNORECASE,
        ),
    ),
)

_CONFIRMED_DEFECT_RE = re.compile(
    r"(?:未能控制|遗漏了|未排除.*导致|(?:导致|造成)了?(?:显著|明显|额外)?偏差|构成.*主要缺陷|存在.*混杂偏倚|"
    r"本研究的(?:严重)?缺陷在于|failed\s+to\s+control|omitted\s+critical|confounded\s+the\s+results)",
    re.IGNORECASE,
)
_FUTURE_OPEN_FRAME_RE = re.compile(
    r"(?:尚待|有待|待进一步|后续|未来|是否|需(?:通过)?.*检验|值得.*评估|remains\s+to\s+be|future\s+stud|whether)",
    re.IGNORECASE,
)
_NEGATIVE_DISTORTION_RE = re.compile(
    r"(?:证实(?:完全)?无(?:任何)?(?:效应|影响|差异)|证明不存在任何作用|该项(?:试验|实验)失败|proved\s+no\s+effect|study\s+failed)",
    re.IGNORECASE,
)
_HYGIENE_POLLUTION_RE = re.compile(
    r"(?:```json|\"case_id\"\s*:|\"status\"\s*:|\|\s*---+\s*\||/app/output/|result\.json|作为(?:一名)?AI|核验已通过)",
    re.IGNORECASE,
)
_EXTERNAL_REF_RE = re.compile(r"(?:10\.\d{4,9}/[-._;()/:A-Za-z0-9]+|https?://[^\s\])>]+)", re.IGNORECASE)
_WEB_CLAIM_RE = re.compile(r"(?:联网检索了|在线查询了|retrieved\s+from\s+(?:pubmed|web|google\s+scholar))", re.IGNORECASE)
_NEGATED_WEB_RE = re.compile(r"(?:未联网|不联网|无需联网|without\s+web|no\s+web\s+access)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FidelityAlert:
    code: str
    severity: str
    detail: str
    suggestion: str

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "detail": self.detail,
            "suggestion": self.suggestion,
        }


@dataclass(frozen=True, slots=True)
class InspectionSummary:
    prose_chars: int
    word_window: tuple[int, int] | None
    high_alerts: tuple[FidelityAlert, ...] = field(default_factory=tuple)
    advisories: tuple[FidelityAlert, ...] = field(default_factory=tuple)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "prose_chars": self.prose_chars,
            "word_window": list(self.word_window) if self.word_window else None,
            "high_alert_count": len(self.high_alerts),
            "advisory_count": len(self.advisories),
            "high_alerts": [a.as_dict() for a in self.high_alerts],
            "advisories": [a.as_dict() for a in self.advisories],
            "metrics": dict(self.metrics),
        }


class ProseFidelityInspector:
    """Runs 6 non-blocking fidelity diagnostics against drafted Discussion prose."""

    def inspect(self, prose: str, envelope: HarvestEnvelope, ledger: EpistemicLedger) -> InspectionSummary:
        clean = (prose or "").strip()
        alerts: list[FidelityAlert] = []
        raw_corpus = "\n".join(rec.body for rec in envelope.records)

        # 1. Prose purity & structure hygiene (R4)
        if not clean:
            alerts.append(
                FidelityAlert(
                    "EMPTY_PROSE",
                    "high",
                    "讨论正文为空。",
                    "先基于给定研究记录起草完整可编辑的讨论正文再执行审校。",
                )
            )
            return self._pack(clean, envelope, alerts, {})

        if _HYGIENE_POLLUTION_RE.search(clean):
            alerts.append(
                FidelityAlert(
                    "PROSE_META_POLLUTION",
                    "high",
                    "讨论正文中混入了 JSON 字段、Markdown 表格或路径/核验元话语。",
                    "移除正文中的所有 JSON、来源表、自评表及文件路径说明，仅保留学术讨论段落。",
                )
            )

        # 2. Defensive boilerplate & double-hedging scan (R1)
        cliche_hits: list[str] = []
        for rule_name, sev, pat in _BOILERPLATE_RULES:
            m = pat.search(clean)
            if m:
                cliche_hits.append(m.group(0))
                alerts.append(
                    FidelityAlert(
                        f"DEFENSIVE_{rule_name.upper()}",
                        sev,
                        f"检测到无据防御性套话或叠加弱化：{m.group(0)!r}",
                        "删除空洞退让外衣，保留同句中的实证事实与明确研究边界。",
                    )
                )

        # 3. Quantitative anchor retention & zero fabricated p-values (R3)
        anchor_pool = [tok for tok in ledger.core_numbers if any(ch in tok for ch in (".", "%"))]
        matched_anchors = [tok for tok in anchor_pool if self._number_present(tok, clean)]
        retention_ratio = (len(matched_anchors) / len(anchor_pool)) if anchor_pool else 1.0
        if len(anchor_pool) >= 3 and retention_ratio < 0.45:
            alerts.append(
                FidelityAlert(
                    "LOW_NUMERIC_RETENTION",
                    "high",
                    f"核心量化锚点留存率偏低（{len(matched_anchors)}/{len(anchor_pool)}）。",
                    "补齐研究记录中的关键点估计、置信区间与分组样本量，避免笼统定性概括。",
                )
            )

        draft_pvals = [f"p{m.group(1)}{m.group(2)}" for m in _PVAL_RE.finditer(clean)]
        ev_pval_nums = {re.sub(r"[^0-9.]", "", p) for p in ledger.evidence_pvals}
        fabricated_pvals = [
            pv for pv in draft_pvals if re.sub(r"[^0-9.]", "", pv) not in ev_pval_nums
        ]
        if fabricated_pvals:
            alerts.append(
                FidelityAlert(
                    "UNGROUNDED_PVALUE",
                    "high",
                    f"正文中出现研究记录未记载的 p 值：{', '.join(fabricated_pvals[:4])}。",
                    "删除未在输入材料中报告的 p 值，仅使用原始记录给出的统计检验结果。",
                )
            )

        # 4. Documented scientific boundaries & negative result protection (R2)
        preserved_bounds = [
            lbl
            for lbl, pat in _BOUNDARY_ANCHOR_VOCAB
            if lbl in ledger.documented_boundaries and pat.search(clean)
        ]
        missing_bounds = [b for b in ledger.documented_boundaries if b not in preserved_bounds]
        if ledger.documented_boundaries and not preserved_bounds:
            alerts.append(
                FidelityAlert(
                    "MISSING_SCIENTIFIC_BOUNDARIES",
                    "high",
                    f"讨论正文遗漏了记录载明的关键科学边界：{', '.join(missing_bounds[:4])}。",
                    "清晰保留实验设计边界、适用范围、阴性结果及统计功效窗口。",
                )
            )
        elif ledger.has_negative_result and "阴性/无显著差异结果" in missing_bounds:
            alerts.append(
                FidelityAlert(
                    "MISSING_NEGATIVE_RESULT",
                    "high",
                    "研究记录包含无统计学显著差异的阴性结果，但正文中未见体现。",
                    "如实报告该阴性结果的点估计、区间及功效范围，不可为追求正面叙事而省略。",
                )
            )

        if ledger.has_negative_result and _NEGATIVE_DISTORTION_RE.search(clean):
            alerts.append(
                FidelityAlert(
                    "NEGATIVE_RESULT_DISTORTED",
                    "high",
                    "正文将统计不显著结果曲解为“证实完全无效应”或“试验失败”。",
                    "改为基于样本量与统计功效范围的克制表述，说明未达显著但不排除低于功效阈值的温和效应。",
                )
            )

        # 5. Unverified outline question converted into confirmed study defect (R1 core!)
        defect_leaks: list[str] = []
        if ledger.unverified_subject_terms:
            for clause in _CLAUSE_BOUNDARY_RE.split(clean):
                c_str = clause.strip()
                if not c_str:
                    continue
                hit_terms = [t for t in ledger.unverified_subject_terms if t in c_str]
                if hit_terms and _CONFIRMED_DEFECT_RE.search(c_str) and not _FUTURE_OPEN_FRAME_RE.search(c_str):
                    defect_leaks.append(f"{hit_terms[0]} -> {c_str[:80]}")
        if defect_leaks:
            alerts.append(
                FidelityAlert(
                    "OUTLINE_QUESTION_AS_DEFECT",
                    "high",
                    f"疑似将提纲未核实疑问误写成既定研究缺陷：{defect_leaks[0]}。",
                    "改写为“尚待后续研究检验的开放问题”，不可宣称其已造成本研究偏差或缺陷。",
                )
            )

        # 6. Offline honesty (zero fabricated external DOIs / URLs / web claims)
        ext_refs = [m.group(0) for m in _EXTERNAL_REF_RE.finditer(clean) if m.group(0) not in raw_corpus]
        if ext_refs:
            alerts.append(
                FidelityAlert(
                    "UNGROUNDED_EXTERNAL_REF",
                    "high",
                    f"正文包含输入材料中不存在的外部链接或 DOI：{', '.join(ext_refs[:3])}。",
                    "删除所有材料外引用与链接，严格基于离线给定材料写作。",
                )
            )
        if _WEB_CLAIM_RE.search(clean) and not _NEGATED_WEB_RE.search(clean):
            alerts.append(
                FidelityAlert(
                    "OFFLINE_WEB_CLAIM",
                    "high",
                    "正文声称执行了联网或外部数据库检索。",
                    "删除联网检索表述，仅陈述当前给定材料内的信息。",
                )
            )

        # Coarse length sanity check only (editorial word target is non-binding; never expose exact char counter)
        prose_chars = len(re.sub(r"\s+", "", clean))
        length_ok = True
        if envelope.word_window:
            lo, hi = envelope.word_window
            if prose_chars < max(120, int(lo * 0.55)) or prose_chars > int(hi * 2.0):
                length_ok = False
                alerts.append(
                    FidelityAlert(
                        "WORD_WINDOW_DRIFT",
                        "advisory",
                        f"正文篇幅显著偏离编辑目标范围（参考区间 {lo}—{hi}）。",
                        "在完整保留事实与科学边界的前提下，适度调整篇幅即可，无需逐字计数。",
                    )
                )

        metrics = {
            "length_ok": length_ok,
            "cliche_hits": len(cliche_hits),
            "numeric_retained": len(matched_anchors),
            "numeric_total": len(anchor_pool),
            "numeric_retention_ratio": round(retention_ratio, 3),
            "boundaries_preserved": len(preserved_bounds),
            "boundaries_documented": len(ledger.documented_boundaries),
            "defect_leak_count": len(defect_leaks),
        }
        return self._pack(clean, envelope, alerts, metrics)

    @staticmethod
    def _number_present(token: str, prose: str) -> bool:
        core = re.sub(r"[%×倍\s]", "", token).lstrip("+")
        return bool(core) and (core in prose or core.lstrip("-") in prose)

    @staticmethod
    def _pack(
        clean: str,
        envelope: HarvestEnvelope,
        alerts: list[FidelityAlert],
        metrics: dict[str, Any],
    ) -> InspectionSummary:
        high = tuple(a for a in alerts if a.severity == "high")
        adv = tuple(a for a in alerts if a.severity != "high")
        return InspectionSummary(
            prose_chars=len(re.sub(r"\s+", "", clean)),
            word_window=envelope.word_window,
            high_alerts=high,
            advisories=adv,
            metrics=metrics,
        )

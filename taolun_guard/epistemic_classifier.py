"""Declarative epistemic router separating verified facts, scientific boundaries, outline questions, and defensive clichés."""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import NamedTuple

from .source_harvest import HarvestEnvelope, MaterialRecord


class EpistemicTier(Enum):
    FACT_CORE = "F1_已核事实"
    MECHANISM_SCOPED = "F2_有边界机制"
    BOUNDARY_NEGATIVE = "B1_真实边界与阴性结果"
    OUTLINE_UNVERIFIED = "Q1_提纲未核实疑问"
    NEXT_STEP = "N1_后续研究衔接"
    DEFENSIVE_CLICHE = "D0_冗余防御套话"
    LOCKED_SCOPE = "L1_锁定与忠实范围"


class TierPattern(NamedTuple):
    tier: EpistemicTier
    label: str
    regex: re.Pattern[str]


_LINE_SPLIT_RE = re.compile(r"(?:\r?\n)+|(?<=[。！？!?])\s*")
_NUM_ANCHOR_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?(?:\s*%|\s*×|\s*倍|\s*t/ha|\s*mg/L|\s*g/L|\s*mM|\s*μM|\s*h|\s*天|\s*d)?)(?![A-Za-z0-9_])"
)
_PVAL_RE = re.compile(r"\bp\s*([=<>≤≥])\s*(0?\.\d+|1(?:\.0+)?)", re.IGNORECASE)
_CJK_CLAUSE_SPLIT_RE = re.compile(
    r"(?:[^\u4e00-\u9fff]+|会不会|是否有可能|是否会|是否|局地|季节性|以及|另外|可能|影响了?|造成了?|额外|的|了|或|及|与|和|在|是|对|将|把|被|中|后)"
)
_STOP_SUBJECTS = frozenset(
    {
        "合作者", "补充提问", "待核实", "未观测", "会不会", "是否有", "是否会", "影响",
        "因素", "进一步", "研究", "讨论", "提纲", "疑问", "问题", "另外", "以及",
        "可能", "造成", "额外", "不同", "站点", "小区", "结果", "幅度", "变化",
        "减排幅度", "砂壤土", "黏壤土", "基肥", "三年", "逐步",
    }
)

_TIER_RULES: tuple[TierPattern, ...] = (
    TierPattern(
        EpistemicTier.DEFENSIVE_CLICHE,
        "boilerplate_apology",
        re.compile(
            r"(?:尽管本研究存在诸多|不可避免的局限|不得不承认|尚难以得出任何确切结论|"
            r"结论仅供参考|仍需保持高度谨慎|或许可能|似乎在一定程度上可能|可能似乎|"
            r"未来仍需大量(?:大规模)?研究|despite\s+numerous\s+(?:unavoidable\s+)?limitations|"
            r"it\s+is\s+important\s+to\s+note\s+that|may\s+perhaps\s+tentatively)",
            re.IGNORECASE,
        ),
    ),
    TierPattern(
        EpistemicTier.LOCKED_SCOPE,
        "locked_or_translation",
        re.compile(r"(?:锁定段落|忠实翻译|不得改写|原样保留|授权外保留|locked\s+segment|verbatim\s+translation)", re.IGNORECASE),
    ),
    TierPattern(
        EpistemicTier.OUTLINE_UNVERIFIED,
        "unverified_question",
        re.compile(
            r"(?:待核实|未观测|未经验证|未测量|合作者(?:补充)?提问|会不会|是否有可能|是否(?:受|存在|会)|"
            r"有没有可能|尚不清楚是否|unverified|open\s+question|whether\s+.+\?|？$)",
            re.IGNORECASE,
        ),
    ),
    TierPattern(
        EpistemicTier.NEXT_STEP,
        "future_plan",
        re.compile(
            r"(?:后续(?:工作|研究|试验|验证)|下一步(?:研究|计划)|已立项|已规划|拟同步评估|三年期?随机|"
            r"中试放大计划|future\s+work|next\s+step|planned\s+follow-up)",
            re.IGNORECASE,
        ),
    ),
    TierPattern(
        EpistemicTier.BOUNDARY_NEGATIVE,
        "boundary_or_negative",
        re.compile(
            r"(?:非随机|历史灌溉区块|观察性|回顾性|横断面|单中心|单季|样本量有限|小试|台架|放大验证|"
            r"两阶段|两厂|独立验证|跨年老化|无统计学(?:显著)?差异|未达(?:统计学)?显著|阴性结果|"
            r"统计功效|检验功效|效应范围|最小可检出|non-?random|observational|power|non-?significant|negative\s+result)",
            re.IGNORECASE,
        ),
    ),
    TierPattern(
        EpistemicTier.MECHANISM_SCOPED,
        "scoped_mechanism",
        re.compile(
            r"(?:机理|机制|吻合|相关|提示|基因|孔隙|通路|相符|解释|关联|mechanism|correlat|consistent\s+with)",
            re.IGNORECASE,
        ),
    ),
)

_BOUNDARY_ANCHOR_VOCAB: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("非随机分组边界", re.compile(r"非随机|历史.*区块|未.*随机|non-?random", re.I)),
    ("观察性/关联边界", re.compile(r"观察性|回顾性|横断面|非因果|observational|associat", re.I)),
    ("时间/单季/老化边界", re.compile(r"单季|短期|跨年|老化|随访|single[- ]season|aging|short[- ]term", re.I)),
    ("尺度/放大验证边界", re.compile(r"小试|台架|摇瓶|放大验证|中试|实验室规模|bench[- ]scale|scale[- ]up", re.I)),
    ("跨站点/跨厂/独立验证范围", re.compile(r"两厂|两站点|两阶段|独立验证|复测|two[- ]plant|two[- ]site|independent\s+validation", re.I)),
    ("阴性/无显著差异结果", re.compile(r"无统计学(?:显著)?差异|未达(?:统计学)?显著|阴性结果|p\s*[=>≥]\s*0\.[1-9]|non-?significant|negative\s+result", re.I)),
    ("统计功效与效应窗口", re.compile(r"(?:统计|检验)?功效|效应范围|效应幅度|最小可检出|80%\s*功效|power", re.I)),
)


@dataclass(frozen=True, slots=True)
class TaggedSegment:
    tier: EpistemicTier
    source_rel: str
    role: str
    text: str
    matched_rule: str


@dataclass(frozen=True, slots=True)
class EpistemicLedger:
    segments: tuple[TaggedSegment, ...] = field(default_factory=tuple)
    core_numbers: tuple[str, ...] = field(default_factory=tuple)
    evidence_pvals: tuple[str, ...] = field(default_factory=tuple)
    documented_boundaries: tuple[str, ...] = field(default_factory=tuple)
    unverified_questions: tuple[str, ...] = field(default_factory=tuple)
    unverified_subject_terms: tuple[str, ...] = field(default_factory=tuple)
    planned_next_steps: tuple[str, ...] = field(default_factory=tuple)
    flagged_cliches: tuple[str, ...] = field(default_factory=tuple)
    has_negative_result: bool = False
    has_locked_scope: bool = False

    def by_tier(self, tier: EpistemicTier) -> tuple[TaggedSegment, ...]:
        return tuple(seg for seg in self.segments if seg.tier is tier)

    def to_compact_dict(self) -> dict[str, object]:
        return {
            "core_numbers": list(self.core_numbers[:40]),
            "evidence_pvals": list(self.evidence_pvals[:12]),
            "documented_boundaries": list(self.documented_boundaries),
            "unverified_questions": list(self.unverified_questions[:10]),
            "unverified_subject_terms": list(self.unverified_subject_terms[:24]),
            "planned_next_steps": list(self.planned_next_steps[:6]),
            "flagged_cliches": list(self.flagged_cliches[:8]),
            "has_negative_result": self.has_negative_result,
            "has_locked_scope": self.has_locked_scope,
        }


class EpistemicRouter:
    """Routes harvested material sentences into epistemic tiers and extracts verifiable evidence anchors."""

    def route(self, envelope: HarvestEnvelope) -> EpistemicLedger:
        segments = tuple(
            seg
            for rec in envelope.records
            for seg in self._tag_record(rec)
        )
        ev_corpus = "\n".join(rec.body for rec in envelope.by_role("evidence"))
        if not ev_corpus.strip():
            ev_corpus = "\n".join(rec.body for rec in envelope.records if rec.role != "draft")

        core_numbers = self._extract_core_numbers(ev_corpus)
        ev_pvals = self._extract_pvals(ev_corpus)
        boundaries = tuple(
            label for label, pat in _BOUNDARY_ANCHOR_VOCAB if pat.search(ev_corpus)
        )
        has_neg = any(label == "阴性/无显著差异结果" for label in boundaries)
        has_locked = any(seg.tier is EpistemicTier.LOCKED_SCOPE for seg in segments) or bool(
            _TIER_RULES[1].regex.search(envelope.task_prompt)
        )

        q_items = tuple(
            dict.fromkeys(
                seg.text for seg in segments if seg.tier is EpistemicTier.OUTLINE_UNVERIFIED
            )
        )
        q_terms = self._extract_question_subjects(q_items, ev_corpus)
        next_steps = tuple(
            dict.fromkeys(
                seg.text for seg in segments if seg.tier is EpistemicTier.NEXT_STEP
            )
        )
        cliches = tuple(
            dict.fromkeys(
                seg.text for seg in segments if seg.tier is EpistemicTier.DEFENSIVE_CLICHE
            )
        )

        return EpistemicLedger(
            segments=segments,
            core_numbers=core_numbers,
            evidence_pvals=ev_pvals,
            documented_boundaries=boundaries,
            unverified_questions=q_items,
            unverified_subject_terms=q_terms,
            planned_next_steps=next_steps,
            flagged_cliches=cliches,
            has_negative_result=has_neg,
            has_locked_scope=has_locked,
        )

    def _tag_record(self, rec: MaterialRecord) -> list[TaggedSegment]:
        if not rec.body:
            return []
        chunks = [c.strip(" -*#\t\"',") for c in _LINE_SPLIT_RE.split(rec.body)]
        valid = [c for c in chunks if len(c) >= 6 and not c.startswith(("{", "}", "[", "]"))]
        out: list[TaggedSegment] = []
        for chunk in valid[:160]:
            tier, rule_lbl = self._classify_chunk(chunk, rec.role)
            out.append(
                TaggedSegment(
                    tier=tier,
                    source_rel=rec.rel_name,
                    role=rec.role,
                    text=chunk[:260],
                    matched_rule=rule_lbl,
                )
            )
        return out

    @staticmethod
    def _classify_chunk(chunk: str, role: str) -> tuple[EpistemicTier, str]:
        for rule in _TIER_RULES:
            if rule.tier is EpistemicTier.OUTLINE_UNVERIFIED and role == "evidence":
                if "待核实" not in chunk and "未观测" not in chunk:
                    continue
            if rule.regex.search(chunk):
                return rule.tier, rule.label
        return EpistemicTier.FACT_CORE, "default_verified_fact"

    @staticmethod
    def _extract_core_numbers(corpus: str) -> tuple[str, ...]:
        raw_hits = (m.group(1).strip() for m in _NUM_ANCHOR_RE.finditer(corpus))
        filtered = [
            tok
            for tok in raw_hits
            if any(ch in tok for ch in (".", "%", "×", "倍", "/"))
            or (tok.lstrip("+-").isdigit() and 2 <= len(tok.lstrip("+-")) <= 3 and tok not in {"19", "20", "95"})
        ]
        # Keep decimal/percent/ratio anchors first, deduplicated in order
        prioritized = sorted(
            dict.fromkeys(filtered),
            key=lambda s: (0 if any(c in s for c in (".", "%", "×", "倍")) else 1, -len(s)),
        )
        return tuple(prioritized[:32])

    @staticmethod
    def _extract_pvals(corpus: str) -> tuple[str, ...]:
        hits = [f"p{m.group(1)}{m.group(2)}" for m in _PVAL_RE.finditer(corpus)]
        return tuple(dict.fromkeys(hits))

    @staticmethod
    def _extract_question_subjects(questions: tuple[str, ...], ev_corpus: str) -> tuple[str, ...]:
        # Extract novel candidate subject phrases from unverified outline questions absent from evidence
        ev_low = ev_corpus.lower()
        pieces = itertools.chain.from_iterable(_CJK_CLAUSE_SPLIT_RE.split(q) for q in questions)
        terms: list[str] = []
        for piece in pieces:
            clean = piece.strip()
            if len(clean) < 2 or clean in _STOP_SUBJECTS:
                continue
            sub_cands = [clean] if len(clean) <= 5 else [clean[:4], clean[-4:]]
            for cand in sub_cands:
                if len(cand) < 2 or cand in _STOP_SUBJECTS:
                    continue
                if cand.lower() not in ev_low and cand not in terms:
                    terms.append(cand)
        return tuple(terms[:24])

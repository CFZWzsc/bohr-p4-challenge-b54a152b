"""Declarative 5-level epistemic strength lattice, union-find deduplication, outline coverage, and allowlist harvester."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from itertools import chain
from typing import Iterator

from .corpus_resolver import ResolvedCorpus, SourceKind, TextBlock


class EpistemicTier(Enum):
    VERIFIED_FINDING = "verified_finding"
    STUDY_BOUNDARY = "study_boundary"
    NEGATIVE_NEUTRAL = "negative_neutral"
    OUTLINE_QUERY = "outline_query"
    FOLLOWUP_PLAN = "followup_plan"
    DEFENSIVE_NOISE = "defensive_noise"


TIER_STRENGTH_LEVEL: dict[EpistemicTier, int] = {
    EpistemicTier.VERIFIED_FINDING: 1,
    EpistemicTier.STUDY_BOUNDARY: 2,
    EpistemicTier.NEGATIVE_NEUTRAL: 3,
    EpistemicTier.OUTLINE_QUERY: 4,
    EpistemicTier.FOLLOWUP_PLAN: 5,
    EpistemicTier.DEFENSIVE_NOISE: 0,
}


@dataclass(frozen=True, slots=True)
class StratifiedUnit:
    tier: EpistemicTier
    strength_level: int
    source: str
    locator: str
    source_kind: SourceKind
    text: str
    matched_rule: str
    cluster_id: int = 0
    is_power_window: bool = False
    is_mechanism: bool = False


@dataclass(frozen=True, slots=True)
class QuantAnchor:
    token: str
    numeric_core: str
    unit: str
    inequality: str
    source: str
    locator: str
    context: str


@dataclass(frozen=True, slots=True)
class OutlineItem:
    index: int
    source: str
    locator: str
    tier: EpistemicTier
    strength_level: int
    raw_text: str
    cleaned_text: str
    supported_in_evidence: bool


@dataclass(frozen=True, slots=True)
class RuleSpec:
    name: str
    tier: EpistemicTier
    pattern: re.Pattern[str]
    priority: int


@dataclass(frozen=True, slots=True)
class EpistemicLattice:
    units: tuple[StratifiedUnit, ...]
    quant_anchors: tuple[QuantAnchor, ...]
    outline_items: tuple[OutlineItem, ...]
    allowed_p_values: frozenset[str]
    allowed_dois: frozenset[str]
    allowed_urls: frozenset[str]
    is_observational: bool
    unverified_focus_terms: tuple[str, ...]
    purged_defensive_phrases: tuple[str, ...]

    def by_tier(self, tier: EpistemicTier) -> tuple[StratifiedUnit, ...]:
        return tuple(u for u in self.units if u.tier is tier)

    @property
    def tier_counts(self) -> dict[str, int]:
        return {t.value: sum(1 for u in self.units if u.tier is t) for t in EpistemicTier}


DEFENSIVE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("zh_apology_limits", re.compile(r"尽管本研究存在诸多(?:不可避免的|明显的)?局限")),
    ("zh_must_admit", re.compile(r"不得不承认(?:的是)?")),
    ("zh_undeniable", re.compile(r"不可否认的是")),
    ("zh_extreme_caution", re.compile(r"(?:读者)?必须极其谨慎地看待")),
    ("zh_no_firm_conclusion", re.compile(r"尚难以得出(?:任何)?确切结论")),
    ("zh_double_hedge_zh", re.compile(r"(?:或许|可能)在一定程度上(?:可能|似乎|难以完全排除)")),
    ("zh_vague_confounder", re.compile(r"可能存在某种尚未完全阐明的潜在混杂(?:因素)?")),
    ("zh_weaken_all", re.compile(r"或将在一定程度上(?:可能)?削弱本研究全部结论")),
    ("zh_regrettable_fail", re.compile(r"令人遗憾的是本研究未能")),
    ("zh_various_unknowns", re.compile(r"难以完全排除各种未知因素的干扰")),
    ("zh_only_prelim", re.compile(r"仅初步观察到[^，。；]{0,30}似乎有所")),
    ("en_many_limits", re.compile(r"despite\s+numerous\s+(?:unavoidable\s+)?limitations", re.I)),
    ("en_must_admit", re.compile(r"it\s+must\s+be\s+admitted\s+that", re.I)),
    ("en_extreme_caution", re.compile(r"must\s+be\s+interpreted\s+with\s+extreme\s+caution", re.I)),
    ("en_no_firm", re.compile(r"difficult\s+to\s+draw\s+any\s+firm\s+conclusions?", re.I)),
    ("en_double_hedge", re.compile(r"\bmight\s+possibly\b|\bmay\s+perhaps\b|\bseemingly\s+potentially\b", re.I)),
    ("en_undermine_all", re.compile(r"undermine\s+(?:all|the\s+entire)\s+(?:findings|conclusions)", re.I)),
)

TIER_RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        "outline_unverified_tag",
        EpistemicTier.OUTLINE_QUERY,
        re.compile(
            r"\[待核实[^\]]*\]|待核实问题|当前记录未测定|本批次未测|未测定|勿写成(?:既定|已证实)|严禁写成(?:已证实|既定)|合作者提问|会不会[^。！？?]{2,40}[？?]|是否(?:因|受|会)[^。！？?]{2,40}[？?]|unverified\s+(?:question|query|item)|not\s+measured\s+in\s+this\s+batch|do\s+not\s+state\s+as\s+(?:a\s+)?confirmed\s+defect",
            re.I,
        ),
        100,
    ),
    RuleSpec(
        "negative_neutral_zh_en",
        EpistemicTier.NEGATIVE_NEUTRAL,
        re.compile(
            r"未呈现统计学显著衰减|中性证据|中性结果|未见(?:统计学)?显著(?:差异|下降|变化|衰减)|未达到统计学显著性|无统计学显著(?:差异|变化)|零效应|阴性(?:生物量)?结果|\[真实阴性[^\]]*\]|no\s+statistically\s+significant|not\s+statistically\s+significant|non[- ]significant|neutral\s+(?:evidence|result|outcome)|null\s+(?:result|effect|finding)",
            re.I,
        ),
        90,
    ),
    RuleSpec(
        "power_window",
        EpistemicTier.STUDY_BOUNDARY,
        re.compile(
            r"统计功效|检出功效(?:有限|不足)|按\s*\d+%\s*(?:统计)?功效|不具备高检出功效|powered\s+to\s+detect|statistical\s+power|limited\s+power\s+to\s+detect",
            re.I,
        ),
        85,
    ),
    RuleSpec(
        "study_boundary_scope",
        EpistemicTier.STUDY_BOUNDARY,
        re.compile(
            r"真实适用边界|真实设计边界|\[真实设计边界\]|仅完成|仅在[^。；]{1,40}(?:完成|体系|条件|覆盖)|限于[^。；]{1,40}(?:体系|条件|窗口|范围|表层|观测)|尚未(?:开展|检验|涵盖|验证|覆盖)|未纳入|未验证|未覆盖|未检验|放大验证范围|非随机|观察性(?:研究|设计|配对)|不外推至?|适用(?:边界|范围)|受限于|设计局限|restricted\s+to|limited\s+to\s+(?:bench|laboratory|single)|not\s+yet\s+(?:tested|evaluated|validated)|non[- ]randomized|observational\s+(?:design|study)",
            re.I,
        ),
        80,
    ),
    RuleSpec(
        "followup_milestone",
        EpistemicTier.FOLLOWUP_PLAN,
        re.compile(
            r"\[(?:后续|未来)工作\]|\[follow[- ]up[^\]]*\]|衔接下[一]?[步阶段]|下一阶段(?:将|拟|推进|开展)?|中试放大验证|阶梯随机化|长期运行考核|长期观测|follow[- ]up\s+(?:study|work|validation|monitoring|plan)|next[- ]stage\s+pilot|pragmatic\s+cluster[- ]randomized|cluster[- ]randomized\s+validation",
            re.I,
        ),
        75,
    ),
    RuleSpec(
        "verified_quant_finding",
        EpistemicTier.VERIFIED_FINDING,
        re.compile(
            r"95%\s*CI|p\s*[=<>≤≥]\s*0?\.\d+|\bn\s*=\s*\d+|\d+(?:\.\d+)?\s*(?:%|g/L|mg/L|Barrer|kWh/m3|mg/m2/d|g/m2/d|kPa/week|mmol|μmol|mA/cm2|°C|bar|h\b|L\b|cm\b|m\b)|机理|正电子湮没|自由体积|碳通量|PALS|mechanism|pathway",
            re.I,
        ),
        60,
    ),
)

_P_VAL_RE = re.compile(r"\bp\s*([=<>≤≥])\s*(0?\.\d+(?:e-?\d+)?)", re.IGNORECASE)
_CI_ZERO_CROSS_RE = re.compile(r"95%\s*CI\s*[\[\(（]?\s*(-\d+(?:\.\d+)?)\s*[,，–—\-~至]\s*(\+?\d+(?:\.\d+)?)")
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[A-Za-z0-9._;()/:+-]+)")
_URL_RE = re.compile(r"\b(https?://[^\s<>\"'\]）】》,，;；]+)", re.IGNORECASE)
_OBSERVATIONAL_RE = re.compile(
    r"非随机|观察性|回顾性|横断面|顺序设计|自然对照|配对样带(?:观测)?|历史对照|non[- ]randomized|observational|retrospective|cross[- ]sectional|quasi[- ]experimental",
    re.IGNORECASE,
)
_MECHANISM_RE = re.compile(
    r"机理|机制|正电子湮没|PALS|自由体积|微孔|碳通量|内源代谢|水力冲刷|产甲烷|厌氧微环境|mechanism|pathway|free[- ]volume|carbon\s+flux|methanogen",
    re.IGNORECASE,
)
_POWER_RE = re.compile(r"统计功效|检出功效|统计检验力|statistical\s+power|powered\s+to\s+detect", re.IGNORECASE)

_UNIT_ALT = r"(?:%|mg/m2/d|g/m2/d|g/L|mg/L|Barrer|kWh/m3|kPa/week|mA/cm2|mmol/L|μmol/L|mmol|μmol|°C|bar|cm\b|m\b|h\b|L\b|倍)"
_QUANT_EXTRACT_RE = re.compile(
    rf"(?:"
    rf"95%\s*CI\s*[\[\(（]?\s*[-+]?\d+(?:\.\d+)?\s*(?:[,，–—\-~至]\s*[-+]?\d+(?:\.\d+)?)\s*(?:{_UNIT_ALT})?\s*[\]\)）]?"
    rf"|\bp\s*[=<>≤≥]\s*0?\.\d+"
    rf"|\bn\s*=\s*\d+"
    rf"|(?:>=|<=|≥|≤|>|<|低于|小于|高于|大于|超过|至少|不少于|不超过)?\s*[-+]?\d+(?:\.\d+)?\s*{_UNIT_ALT}"
    rf"|(?:选择性|浓度|通量|渗透率|变化量?|增幅|降幅|增益)\s*(?:达|为|达到|至|提升至|上升至|降至|提高)?\s*[-+]?\d+(?:\.\d+)?"
    rf")",
    re.IGNORECASE,
)
_INEQ_PREFIX_RE = re.compile(r"^(>=|<=|≥|≤|>|<|低于|小于|高于|大于|超过|至少|不少于|不超过)")
_UNIT_EXTRACT_RE = re.compile(rf"({_UNIT_ALT})\s*$", re.IGNORECASE)

_BARE_ID_VALUE_RE = re.compile(r"^(?:doi[:：\s]*)?10\.\d{4,9}/\S+$|^https?://\S+$", re.I)
_PROMPT_TAG_PREFIX_RE = re.compile(
    r"^(?:(?:\d+[.)、]\s+|[-*•]\s+)*)(?:\[[^\]]+\]\s*)*(?:合作者提问[:：]\s*|真实适用边界[:：]\s*|真实设计边界[:：]\s*|研究边界[:：]\s*|说明[:：]?\s*|阐明[:：]?\s*|清晰交代[:：]?\s*|先阐明\s*|(?:衔接)?下一(?:阶段|步)\s*|衔接\s*)?"
)
_PROMPT_META_PAREN_RE = re.compile(
    r"[（(][^）)]*(?:勿写成|严禁写成|切勿写成|勿升格|仅作(?:未来|后续)核[查实]|属待核实问题|合成样例|示例|当前记录未测定|本批次未测|现有.{0,8}记录未测定|本项目未开展|无实测证据|not\s+assayed|not\s+collected|not\s+measured|do\s+not\s+(?:state|present)\s+as|frame\s+strictly\s+as|never\s+as\s+an?\s+established|confirmed\s+(?:study\s+)?(?:defect|bias)|not\s+a\s+defect)[^）)]*[）)]",
    re.IGNORECASE,
)
_TOK_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")
_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def strip_prompt_scaffolding(text: str) -> str:
    """Removes outline numbering, bracket tags, and meta-prompt parentheticals for clean display."""
    cleaned = re.sub(r"^#+\s*", "", text.strip())
    cleaned = _PROMPT_TAG_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _PROMPT_META_PAREN_RE.sub("", cleaned).strip()
    return re.sub(r"\s{2,}", " ", cleaned).strip(" ；;，,")


def _clean_doi(raw: str) -> str:
    return raw.rstrip(".,;:)]】）》\"'").lower()


def _clean_url(raw: str) -> str:
    return raw.rstrip(".,;:)]】）》\"'")


def _split_sentences(text: str) -> list[str]:
    """Splits text into sentences while respecting parenthetical/bracket depth so notes stay intact."""
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return []
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    n = len(compact)
    for idx, ch in enumerate(compact):
        buf.append(ch)
        if ch in "（([【":
            depth += 1
        elif ch in "）)]】":
            depth = max(0, depth - 1)
        if depth > 0:
            continue
        if ch in "。！？":
            nxt = compact[idx + 1] if idx + 1 < n else ""
            if nxt in "”’」』）)]】":
                continue
            rest = compact[idx + 1 :].lstrip()
            if rest and rest[0] in "（([【":
                continue
            seg = "".join(buf).strip()
            if seg:
                parts.append(seg)
            buf = []
        elif ch == "." and idx + 2 < n and compact[idx + 1] == " ":
            after = compact[idx + 2]
            if after.isupper() or after.isdigit() or ("\u4e00" <= after <= "\u9fff"):
                # Avoid splitting on abbreviations like 'e.g.' or 'et al.' or 'Dr.'
                tail = "".join(buf[-8:]).lower()
                if not re.search(r"(?:\b(?:e\.g|i\.e|al|vs|dr|fig|no|st|prof)\.$)", tail):
                    seg = "".join(buf).strip()
                    if seg:
                        parts.append(seg)
                    buf = []
    tail_seg = "".join(buf).strip()
    if tail_seg:
        parts.append(tail_seg)
    return parts or [compact]


def _has_nonsignificant_p(text: str) -> bool:
    for m in _P_VAL_RE.finditer(text):
        op, num_s = m.group(1), m.group(2)
        try:
            val = float(num_s)
        except ValueError:
            continue
        if (op in {"=", ">", "≥"} and val >= 0.05) or (op in {">", "≥"} and val >= 0.049):
            return True
    if (cm := _CI_ZERO_CROSS_RE.search(text)) is not None:
        try:
            lo, hi = float(cm.group(1)), float(cm.group(2))
            if lo < 0 < hi:
                return True
        except ValueError:
            pass
    return False


def _extract_focus_terms(query_text: str) -> list[str]:
    cleaned = re.sub(r"\[[^\]]+\]", " ", query_text)
    cleaned = re.sub(r"（[^）]*未测[^）]*）|\([^)]*not measured[^)]*\)", " ", cleaned, flags=re.I)
    candidates: list[str] = []
    explicit_pats = (
        r"微量金属批次波动|微量金属",
        r"副产物丙酸|丙酸比例",
        r"相对湿度|水汽|水分子|竞争吸附",
        r"冬季冻融脉冲|冻融脉冲|冬季冻融|冻融",
        r"铁离子杂质|铁离子|地下水位|施氮|温度波动|pH\s*漂移",
    )
    for ep in explicit_pats:
        for m in re.finditer(ep, cleaned):
            candidates.append(m.group(0).strip())
    stop_parts = ("合作者", "提问", "待核实", "研究缺陷", "已证实", "本批次", "当前记录", "会不会", "是否会", "是否")
    for seg in re.split(r"[，,。！？?：:；;的与和或在因由对而\s]+|会不会|是否会|是否|显著抬高|影响|降低|提高", cleaned):
        s = seg.strip()
        if 2 <= len(s) <= 10 and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]+", s):
            if not any(st in s for st in stop_parts):
                candidates.append(s)
    for m in re.finditer(
        r"\b(?:winter\s+freeze[- ]thaw|trace\s+metal|water\s+vapor|moisture\s+competition|iron\s+impurity|[a-z]{4,}\s+[a-z]{4,})\b",
        cleaned,
        re.I,
    ):
        t = m.group(0).strip().lower()
        if t not in {"collaborator question", "future work", "study defect", "confirmed defect", "current batch"}:
            candidates.append(t)
    return list(dict.fromkeys(candidates))[:10]


class _UnionFind:
    """Disjoint-set structure for deterministic cross-file claim deduplication."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, x: int) -> int:
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]
            x = self._parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self._parent[rb] = ra
            else:
                self._parent[ra] = rb


def _bigrams(text: str) -> set[str]:
    toks = _TOK_RE.findall(text.lower())
    if len(toks) < 2:
        return set(toks)
    return {f"{toks[i]}{toks[i + 1]}" for i in range(len(toks) - 1)}


class EpistemicLatticeBuilder:
    """Builds a 5-level EpistemicLattice with union-find deduplication and outline verification."""

    def __call__(self, corpus: ResolvedCorpus) -> EpistemicLattice:
        raw_units: list[StratifiedUnit] = []
        quant_anchors: list[QuantAnchor] = []
        p_vals: set[str] = set()
        dois: set[str] = set()
        urls: set[str] = set()
        purged: list[str] = []
        focus_terms: list[str] = []

        manifest_blob = corpus.task_prompt + "\n" + str(corpus.manifest)
        for blob in chain((manifest_blob,), (d.raw_text for d in corpus.documents)):
            for m in _DOI_RE.finditer(blob):
                dois.add(_clean_doi(m.group(1)))
            for m in _URL_RE.finditer(blob):
                urls.add(_clean_url(m.group(1)))

        evidence_blob = "\n".join(
            d.raw_text for d in corpus.documents if d.kind in {SourceKind.EVIDENCE, SourceKind.PROTOCOL_DOC}
        )
        is_obs = bool(_OBSERVATIONAL_RE.search(corpus.task_prompt + "\n" + evidence_blob))

        for blk in corpus.all_blocks:
            if blk.kind is SourceKind.TASK_NOTE:
                continue
            if blk.kind is SourceKind.ROUGH_DRAFT:
                for phrase in self._harvest_defensive_phrases(blk):
                    purged.append(phrase)
                    raw_units.append(
                        StratifiedUnit(
                            tier=EpistemicTier.DEFENSIVE_NOISE,
                            strength_level=0,
                            source=blk.source,
                            locator=blk.locator,
                            source_kind=blk.kind,
                            text=phrase,
                            matched_rule="rough_draft_defensive_span",
                        )
                    )
                continue

            for pm in _P_VAL_RE.finditer(blk.text):
                p_vals.add(pm.group(2).lstrip("0") if pm.group(2).startswith("0.") else pm.group(2))
                p_vals.add(pm.group(2))

            for sent in _split_sentences(blk.text):
                if len(sent) < 6 or _BARE_ID_VALUE_RE.match(sent.strip()):
                    continue
                if any(pat.search(sent) for _, pat in DEFENSIVE_RULES):
                    for _, pat in DEFENSIVE_RULES:
                        for dm in pat.finditer(sent):
                            purged.append(dm.group(0))
                    raw_units.append(
                        StratifiedUnit(
                            tier=EpistemicTier.DEFENSIVE_NOISE,
                            strength_level=0,
                            source=blk.source,
                            locator=blk.locator,
                            source_kind=blk.kind,
                            text=sent,
                            matched_rule="inline_defensive_span",
                        )
                    )
                    continue

                unit = self._classify_sentence(blk=blk, sentence=sent)
                if unit is not None:
                    raw_units.append(unit)
                    if unit.tier is EpistemicTier.OUTLINE_QUERY:
                        focus_terms.extend(_extract_focus_terms(sent))

            if blk.kind in {SourceKind.EVIDENCE, SourceKind.PROTOCOL_DOC}:
                quant_anchors.extend(self._extract_quant_anchors(blk))

        clustered_units = self._cluster_units_union_find(raw_units)
        outline_items = self._extract_outline_items(corpus=corpus, evidence_blob=evidence_blob)
        dedup_anchors = self._dedup_anchors(quant_anchors)
        dedup_purged = tuple(dict.fromkeys(purged))
        dedup_focus = tuple(dict.fromkeys(focus_terms))

        return EpistemicLattice(
            units=clustered_units,
            quant_anchors=dedup_anchors,
            outline_items=outline_items,
            allowed_p_values=frozenset(p_vals),
            allowed_dois=frozenset(dois),
            allowed_urls=frozenset(urls),
            is_observational=is_obs,
            unverified_focus_terms=dedup_focus,
            purged_defensive_phrases=dedup_purged,
        )

    @staticmethod
    def _cluster_units_union_find(units: list[StratifiedUnit]) -> tuple[StratifiedUnit, ...]:
        if not units:
            return ()
        uf = _UnionFind(len(units))
        signatures = [(_bigrams(strip_prompt_scaffolding(u.text)), set(_NUM_RE.findall(u.text))) for u in units]
        for i in range(len(units)):
            if units[i].tier is EpistemicTier.DEFENSIVE_NOISE:
                continue
            bg_i, num_i = signatures[i]
            if not bg_i:
                continue
            for j in range(i + 1, len(units)):
                if units[j].tier is not units[i].tier:
                    continue
                if (units[i].source_kind is SourceKind.OUTLINE) != (units[j].source_kind is SourceKind.OUTLINE):
                    continue
                bg_j, num_j = signatures[j]
                if not bg_j:
                    continue
                inter = len(bg_i & bg_j)
                denom = min(len(bg_i), len(bg_j))
                sim = inter / max(denom, 1)
                shared_nums = len(num_i & num_j)
                if sim >= 0.58 or (shared_nums >= 2 and sim >= 0.35):
                    uf.union(i, j)
        root_map: dict[int, int] = {}
        out: list[StratifiedUnit] = []
        for idx, u in enumerate(units):
            root = uf.find(idx)
            cid = root_map.setdefault(root, len(root_map) + 1)
            out.append(
                StratifiedUnit(
                    tier=u.tier,
                    strength_level=u.strength_level,
                    source=u.source,
                    locator=u.locator,
                    source_kind=u.source_kind,
                    text=u.text,
                    matched_rule=u.matched_rule,
                    cluster_id=cid,
                    is_power_window=u.is_power_window,
                    is_mechanism=u.is_mechanism,
                )
            )
        return tuple(out)

    def _extract_outline_items(self, *, corpus: ResolvedCorpus, evidence_blob: str) -> tuple[OutlineItem, ...]:
        ev_lower = evidence_blob.lower()
        ev_nums = set(_NUM_RE.findall(evidence_blob))
        ev_bigrams = _bigrams(evidence_blob)
        items: list[OutlineItem] = []
        idx = 0
        for blk in corpus.all_blocks:
            if blk.kind is not SourceKind.OUTLINE:
                continue
            txt = blk.text.strip()
            if len(txt) < 6:
                continue
            unit = self._classify_sentence(blk=blk, sentence=txt)
            tier = unit.tier if unit is not None else EpistemicTier.FOLLOWUP_PLAN
            cleaned = strip_prompt_scaffolding(txt)
            if tier in {EpistemicTier.OUTLINE_QUERY, EpistemicTier.FOLLOWUP_PLAN}:
                supported = False
            else:
                item_nums = set(_NUM_RE.findall(cleaned))
                item_bg = _bigrams(cleaned)
                num_hit = bool(item_nums and (item_nums & ev_nums))
                bg_ratio = (len(item_bg & ev_bigrams) / max(len(item_bg), 1)) if item_bg else 0.0
                supported = num_hit or bg_ratio >= 0.22 or (cleaned[:16].lower() in ev_lower)
            idx += 1
            items.append(
                OutlineItem(
                    index=idx,
                    source=blk.source,
                    locator=blk.locator,
                    tier=tier,
                    strength_level=TIER_STRENGTH_LEVEL[tier],
                    raw_text=txt,
                    cleaned_text=cleaned,
                    supported_in_evidence=supported,
                )
            )
        return tuple(items)

    @staticmethod
    def _harvest_defensive_phrases(blk: TextBlock) -> Iterator[str]:
        matched_any = False
        for _, pat in DEFENSIVE_RULES:
            for m in pat.finditer(blk.text):
                matched_any = True
                yield m.group(0).strip()
        if not matched_any and blk.text.strip():
            yield blk.text.strip()[:96]

    @staticmethod
    def _classify_sentence(*, blk: TextBlock, sentence: str) -> StratifiedUnit | None:
        is_pow = bool(_POWER_RE.search(sentence))
        is_mech = bool(_MECHANISM_RE.search(sentence))

        matched: list[RuleSpec] = [r for r in TIER_RULES if r.pattern.search(sentence)]
        if matched:
            best = max(matched, key=lambda r: r.priority)
            has_sig_p = any(
                (m.group(1) in {"=", "<", "≤"} and float(m.group(2)) < 0.05)
                for m in _P_VAL_RE.finditer(sentence)
            )
            has_scope_verb = bool(
                re.search(
                    r"真实适用边界|真实设计边界|仅完成|仅在|限于|尚未|不外推|restricted\s+to|limited\s+to|not\s+yet",
                    sentence,
                    re.I,
                )
            )
            if (
                best.tier is EpistemicTier.STUDY_BOUNDARY
                and not is_pow
                and has_sig_p
                and not _has_nonsignificant_p(sentence)
                and not has_scope_verb
            ):
                return StratifiedUnit(
                    tier=EpistemicTier.VERIFIED_FINDING,
                    strength_level=1,
                    source=blk.source,
                    locator=blk.locator,
                    source_kind=blk.kind,
                    text=sentence,
                    matched_rule="primary_sig_finding_with_setting",
                    is_power_window=False,
                    is_mechanism=is_mech,
                )
            if best.tier is EpistemicTier.VERIFIED_FINDING and _has_nonsignificant_p(sentence) and not is_pow:
                return StratifiedUnit(
                    tier=EpistemicTier.NEGATIVE_NEUTRAL,
                    strength_level=3,
                    source=blk.source,
                    locator=blk.locator,
                    source_kind=blk.kind,
                    text=sentence,
                    matched_rule="nonsignificant_p_or_zero_ci",
                    is_power_window=is_pow,
                    is_mechanism=is_mech,
                )
            return StratifiedUnit(
                tier=best.tier,
                strength_level=TIER_STRENGTH_LEVEL[best.tier],
                source=blk.source,
                locator=blk.locator,
                source_kind=blk.kind,
                text=sentence,
                matched_rule=best.name,
                is_power_window=is_pow,
                is_mechanism=is_mech,
            )

        if _has_nonsignificant_p(sentence):
            return StratifiedUnit(
                tier=EpistemicTier.NEGATIVE_NEUTRAL,
                strength_level=3,
                source=blk.source,
                locator=blk.locator,
                source_kind=blk.kind,
                text=sentence,
                matched_rule="nonsignificant_p_fallback",
                is_power_window=is_pow,
                is_mechanism=is_mech,
            )

        match blk.kind:
            case SourceKind.OUTLINE:
                if "?" in sentence or "？" in sentence:
                    return StratifiedUnit(
                        tier=EpistemicTier.OUTLINE_QUERY,
                        strength_level=4,
                        source=blk.source,
                        locator=blk.locator,
                        source_kind=blk.kind,
                        text=sentence,
                        matched_rule="outline_question_mark",
                    )
                return StratifiedUnit(
                    tier=EpistemicTier.FOLLOWUP_PLAN,
                    strength_level=5,
                    source=blk.source,
                    locator=blk.locator,
                    source_kind=blk.kind,
                    text=sentence,
                    matched_rule="outline_guidance_item",
                )
            case SourceKind.PROTOCOL_DOC:
                return StratifiedUnit(
                    tier=EpistemicTier.STUDY_BOUNDARY,
                    strength_level=2,
                    source=blk.source,
                    locator=blk.locator,
                    source_kind=blk.kind,
                    text=sentence,
                    matched_rule="protocol_scope_record",
                    is_power_window=is_pow,
                    is_mechanism=is_mech,
                )
            case SourceKind.EVIDENCE:
                return StratifiedUnit(
                    tier=EpistemicTier.VERIFIED_FINDING,
                    strength_level=1,
                    source=blk.source,
                    locator=blk.locator,
                    source_kind=blk.kind,
                    text=sentence,
                    matched_rule="evidence_prose_statement",
                    is_power_window=is_pow,
                    is_mechanism=is_mech,
                )
            case _:
                return None

    @staticmethod
    def _extract_quant_anchors(blk: TextBlock) -> Iterator[QuantAnchor]:
        for m in _QUANT_EXTRACT_RE.finditer(blk.text):
            tok = m.group(0).strip()
            num_m = re.search(r"[-+]?\d+(?:\.\d+)?", tok)
            if num_m is None:
                continue
            ineq_m = _INEQ_PREFIX_RE.match(tok)
            unit_m = _UNIT_EXTRACT_RE.search(tok)
            yield QuantAnchor(
                token=tok,
                numeric_core=num_m.group(0),
                unit=unit_m.group(1) if unit_m else "",
                inequality=ineq_m.group(1) if ineq_m else "",
                source=blk.source,
                locator=blk.locator,
                context=blk.text[:160],
            )

    @staticmethod
    def _dedup_anchors(raw: list[QuantAnchor]) -> tuple[QuantAnchor, ...]:
        seen: set[str] = set()
        kept: list[QuantAnchor] = []
        for item in raw:
            key = re.sub(r"\s+", "", item.token.lower())
            if key not in seen:
                seen.add(key)
                kept.append(item)
        return tuple(kept)

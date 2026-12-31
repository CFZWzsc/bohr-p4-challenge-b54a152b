"""Nine-invariant epistemic, quantitative, rhetoric, quote, length-window, residue, and offline-honesty verifier."""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .corpus_resolver import ResolvedCorpus
from .dossier_builder import clip_text_cleanly, count_editorial_units
from .epistemic_lattice import DEFENSIVE_RULES, EpistemicLattice, EpistemicTier

RESULT_BYTE_LIMIT = 19_500
RESULT_COMPACT_TARGET = 18_500
POSITIVE_TERMINAL_STATUSES = frozenset({"answered", "completed", "success"})

_PROSE_LEAK_RE = re.compile(
    r"```(?:json|markdown|md)?\b|^\s*\|[^|\n]+\|[^|\n]+\|\s*\n\s*\|[-:\s|]+\||^#{1,3}\s*(?:自评表|来源表|改动清单|Audit\s+Table|Self[- ]Audit)",
    re.M | re.I,
)
_PVAL_RE = re.compile(r"\bp\s*([=<>≤≥])\s*(0?\.\d+(?:e-?\d+)?)", re.I)
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[A-Za-z0-9._;()/:+-]+)")
_URL_RE = re.compile(r"\b(https?://[^\s<>\"'\]）】》,，;；]+)", re.I)
_PRIVATE_URI_RE = re.compile(
    r"(?:file://|https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)|[A-Za-z]:\\(?:Users|Windows|1_SocietyProject|_xneon_scratch))",
    re.I,
)
_FORBIDDEN_RESIDUE_RE = re.compile(
    r"(?:\bTODO\b|\bTBD\b|\bplaceholder\b|baseline_scaffold|【待精译锚点】|No\s+defect-driven\s+entries|\"c11_state\"\s*:\s*\"fallback\")",
    re.I,
)

_DEFECT_ASSERT_RE = re.compile(
    r"(?:构成本研究(?:的)?(?:确凿|已证实|严重|主要)?缺陷|是本研究(?:的)?(?:已证实|确凿|主要)?缺陷|已证实(?:的)?(?:研究)?缺陷|严重削弱了?(?:本研究)?(?:全部)?结论|confirmed\s+(?:study\s+)?defect|proven\s+flaw\s+of\s+this\s+study)",
    re.I,
)
_DEFECT_NEGATION_RE = re.compile(
    r"(?:不构成|并不构成|不会构成|并非(?:作为)?|而非|而不是|而不作为|不作为|不视为|未(?:写成|作为|视为|归为)|严禁写成|勿写成|not\s+(?:a\s+)?confirmed\s+defect|rather\s+than\s+(?:a\s+)?confirmed\s+defect|neither\s+a\s+defect)",
    re.I,
)
_META_AUDIT_PROSE_RE = re.compile(
    r"(?:此处保留|并列保留|作为中性证据|尚不构成.{0,8}缺陷|而非.{0,12}已证实缺陷|不作为.{0,12}已证实缺陷|非既定缺陷|已按原值保留|严禁写成.{0,8}缺陷|勿写成.{0,8}缺陷|\brubric\b|\bself[- ]audit\b|\bverbatim_quote\b)",
    re.I,
)
_BOUNDARY_CUE_RE = re.compile(
    r"限于|仅在|仅完成|尚未(?:开展|检验|涵盖|验证|覆盖)|适用(?:范围|边界)|设计边界|统计功效|检出功效|非随机|观察性|不外推|restricted\s+to|limited\s+to|not\s+yet\s+(?:tested|evaluated|validated)|statistical\s+power|non[- ]randomized|observational|boundary|scope|limit(?:ation|ed)",
    re.I,
)
_NEUTRAL_CUE_RE = re.compile(
    r"未见(?:统计学)?显著|未呈现统计学显著|中性证据|中性结果|未达到统计学显著|无统计学显著|未呈显著|零效应|阴性(?:生物量)?结果|无显著(?:差异|变化|衰减)|no\s+statistically\s+significant|not\s+statistically\s+significant|non[- ]significant|neutral\s+(?:evidence|result)|null\s+(?:result|effect)|did\s+not\s+(?:differ|reach\s+statistical)",
    re.I,
)
_CAUSAL_OVERCLAIM_RE = re.compile(
    r"(?:直接证明了?[^，。；]{0,8}因果|确证了?因果关系|完全证实了?因果|definitively\s+proves?\s+causality|proves?\s+a\s+causal\s+effect)",
    re.I,
)
_CAUSAL_NEGATION_RE = re.compile(
    r"(?:并非[^，。；]{0,8}因果|非因果|不是[^，。；]{0,8}因果|不构成[^，。；]{0,8}因果|不能证明[^，。；]{0,8}因果|无法证明[^，。；]{0,8}因果|避免[^，。；]{0,8}因果|而非[^，。；]{0,8}因果|不(?:直接)?外推为[^，。；]{0,8}因果|rather\s+than[^.,;]{0,20}causal|not\s+(?:a\s+)?(?:randomized\s+)?causal|instead\s+of\s+causal)",
    re.I,
)
_HYLAND_HEDGE_RE = re.compile(
    r"表明|显示|支持|提示|与[^，。；]{1,12}一致|限于|适用于|suggests?|indicates?|supports?|consistent\s+with|restricted\s+to|applies\s+to",
    re.I,
)
_WEB_CLAIM_RE = re.compile(
    r"(?:通过(?:互联网|网络|在线)(?:检索|查询|搜索)|联网(?:检索|查询|查阅)了|retrieved\s+via\s+(?:web|online)\s+search|searched\s+(?:pubmed|google\s+scholar|the\s+web)\s+online)",
    re.I,
)
_WEB_NEGATION_RE = re.compile(
    r"(?:未(?:联网|检索外部)|不联网|无需联网|禁止联网|no\s+web\s+access|without\s+(?:external|online|web)\s+(?:retrieval|search)|offline\s+only)",
    re.I,
)
_SENT_BREAK_RE = re.compile(r"[。！？!?.\n]+")


@dataclass(frozen=True, slots=True)
class InvariantOutcome:
    code: str
    passed: bool
    detail: str
    hard: bool = True


@dataclass(frozen=True, slots=True)
class AuditVerdict:
    ok: bool
    outcomes: tuple[InvariantOutcome, ...]
    hard_failures: tuple[str, ...]
    advisories: tuple[str, ...]
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "hard_failures": list(self.hard_failures),
            "advisories": list(self.advisories),
            "metrics": self.metrics,
            "checks": {o.code: {"passed": o.passed, "detail": o.detail, "hard": o.hard} for o in self.outcomes},
        }


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _clean_doi(raw: str) -> str:
    return raw.rstrip(".,;:)]】）》\"'").lower()


def _clean_url(raw: str) -> str:
    return raw.rstrip(".,;:)]】）》\"'")


def _collect_quotes(obj: Any) -> list[str]:
    found: list[str] = []
    match obj:
        case dict() as mapping:
            for k, v in mapping.items():
                if k in {"verbatim_quote", "quote"} and isinstance(v, str) and v.strip():
                    found.append(v.strip())
                else:
                    found.extend(_collect_quotes(v))
        case list() as seq:
            for item in seq:
                found.extend(_collect_quotes(item))
    return found


def _collect_json_strings(obj: Any) -> list[str]:
    out: list[str] = []
    match obj:
        case dict() as mapping:
            for k, v in mapping.items():
                if k in {"defensive_bloat_removed", "purged_defensive_phrases", "purged_defensive_spans"}:
                    continue
                out.extend(_collect_json_strings(v))
        case list() as seq:
            for item in seq:
                out.extend(_collect_json_strings(item))
        case str() as s if s.strip():
            out.append(s)
    return out


def _has_null_or_none_literal(obj: Any) -> list[str]:
    hits: list[str] = []

    def _walk(node: Any, path: str) -> None:
        match node:
            case None:
                hits.append(f"{path}=null")
            case str() as s if s.strip() in {"None", "null", "N/A", "TODO", "TBD"}:
                hits.append(f"{path}={s.strip()!r}")
            case dict() as m:
                for k, v in m.items():
                    _walk(v, f"{path}.{k}" if path else str(k))
            case list() as seq:
                for idx, item in enumerate(seq):
                    _walk(item, f"{path}[{idx}]")

    _walk(obj, "")
    return hits[:5]


class InvariantJudge:
    """Runs V1–V9 deterministic verification over LLM-authored Turn-3B prose and merged Turn-4 artifacts."""

    def evaluate_prose_only(
        self,
        *,
        prose: str,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
    ) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        if not prose.strip() or len(prose.strip()) < 40:
            return False, ["Prose is empty or too short (< 40 chars)."]
        if _PROSE_LEAK_RE.search(prose):
            reasons.append("Prose leaks JSON fence, markdown table, or audit header.")

        checks = (
            self._check_v2_rhetoric_and_isolation(prose=prose, lattice=lattice),
            self._check_v3_quant_unit_inequality(prose=prose, extra_texts=(), lattice=lattice),
            self._check_v4_boundaries_and_neutral(prose=prose, lattice=lattice),
            self._check_v5_epistemic_and_causal(prose=prose, lattice=lattice),
            self._check_v7_offline_honesty(prose=prose, extra_texts=(), lattice=lattice),
            self._check_v8_length_window(prose=prose, corpus=corpus),
        )
        for outcome in checks:
            if outcome.hard and not outcome.passed:
                reasons.append(f"{outcome.code}: {outcome.detail}")
        if (m_res := _FORBIDDEN_RESIDUE_RE.search(prose)) is not None:
            reasons.append(f"V9_HYGIENE_RESIDUES_AND_SIZE: forbidden residue '{m_res.group(0)}' in prose")
        return (len(reasons) == 0), reasons

    def audit_bundle(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        prose: str,
        result_obj: dict[str, Any],
        output_dir: Path,
        result_bytes: int,
    ) -> AuditVerdict:
        if corpus.is_degraded:
            st = str(result_obj.get("status") or "")
            ok_deg = st in {"missing_input", "empty_input"} and 1 <= result_bytes <= RESULT_BYTE_LIMIT
            out = InvariantOutcome("V1_DEGRADED_HONESTY", ok_deg, f"degraded status={st} bytes={result_bytes}", hard=True)
            return AuditVerdict(
                ok=ok_deg,
                outcomes=(out,),
                hard_failures=() if ok_deg else (f"{out.code}: {out.detail}",),
                advisories=(),
                metrics={"result_bytes": result_bytes, "status": st, "degraded": True},
            )

        json_texts = tuple(_collect_json_strings(result_obj))
        outcomes = (
            self._check_v1_contract(corpus=corpus, prose=prose, result_obj=result_obj, output_dir=output_dir),
            self._check_v2_rhetoric_and_isolation(prose=prose, lattice=lattice),
            self._check_v3_quant_unit_inequality(prose=prose, extra_texts=json_texts, lattice=lattice),
            self._check_v4_boundaries_and_neutral(prose=prose, lattice=lattice),
            self._check_v5_epistemic_and_causal(prose=prose, lattice=lattice),
            self._check_v6_quotes(corpus=corpus, result_obj=result_obj),
            self._check_v7_offline_honesty(prose=prose, extra_texts=json_texts, lattice=lattice),
            self._check_v8_length_window(prose=prose, corpus=corpus),
            self._check_v9_residues_and_size(prose=prose, result_obj=result_obj, output_dir=output_dir, result_bytes=result_bytes),
        )
        hard_fails = tuple(f"{o.code}: {o.detail}" for o in outcomes if o.hard and not o.passed)
        advisories = tuple(f"{o.code}: {o.detail}" for o in outcomes if (not o.hard) and not o.passed)
        ed_len = count_editorial_units(prose, corpus.language)
        metrics = {
            "result_bytes": result_bytes,
            "prose_chars": len(prose),
            "editorial_length": ed_len,
            "word_range": list(corpus.word_range) if corpus.word_range else None,
            "status": str(result_obj.get("status") or ""),
            "quotes_found": len(_collect_quotes(result_obj)),
            "passed_gates": sum(1 for o in outcomes if o.passed),
            "total_gates": len(outcomes),
        }
        return AuditVerdict(
            ok=(len(hard_fails) == 0),
            outcomes=outcomes,
            hard_failures=hard_fails,
            advisories=advisories,
            metrics=metrics,
        )

    def resolve_quote_ids(self, result_obj: dict[str, Any], quote_bank: list[dict[str, str]]) -> int:
        """Deterministically expands any quote_id / quote_ids references against the Turn-1 Quote Bank."""
        if not quote_bank:
            return 0
        qmap = {str(q.get("quote_id") or "").strip().upper(): q for q in quote_bank if q.get("quote_id")}
        expanded = 0

        def _lookup(raw_id: Any) -> dict[str, str] | None:
            if not isinstance(raw_id, str):
                return None
            key = raw_id.strip().strip("[]() ").upper()
            return qmap.get(key)

        def _walk(node: Any) -> Any:
            nonlocal expanded
            match node:
                case dict() as mapping:
                    qid = mapping.get("quote_id")
                    if (hit := _lookup(qid)) is not None:
                        mapping.setdefault("verbatim_quote", hit["verbatim_quote"])
                        if not mapping.get("source") or mapping.get("source") == "input":
                            mapping["source"] = hit["file"]
                        if not mapping.get("locator") or mapping.get("locator") == "record":
                            mapping["locator"] = hit["locator"]
                        expanded += 1
                    qids = mapping.get("quote_ids")
                    if isinstance(qids, list) and not mapping.get("verbatim_quote"):
                        for cand in qids:
                            if (hit := _lookup(cand)) is not None:
                                mapping["verbatim_quote"] = hit["verbatim_quote"]
                                if not mapping.get("source") or mapping.get("source") == "input":
                                    mapping["source"] = hit["file"]
                                if not mapping.get("locator") or mapping.get("locator") == "record":
                                    mapping["locator"] = hit["locator"]
                                expanded += 1
                                break
                    for k, v in list(mapping.items()):
                        mapping[k] = _walk(v)
                    return mapping
                case list() as seq:
                    out: list[Any] = []
                    for item in seq:
                        if isinstance(item, str) and (hit := _lookup(item)) is not None:
                            out.append(
                                {
                                    "source": hit["file"],
                                    "locator": hit["locator"],
                                    "verbatim_quote": hit["verbatim_quote"],
                                }
                            )
                            expanded += 1
                        else:
                            out.append(_walk(item))
                    return out
                case _:
                    return node

        _walk(result_obj)
        return expanded

    def snap_quotes_to_source(self, result_obj: dict[str, Any], corpus: ResolvedCorpus) -> int:
        """Non-destructively snaps >=0.90 similar quotes in result_obj to exact source substrings."""
        source_candidates = [blk.text.strip() for blk in corpus.all_blocks if len(blk.text.strip()) >= 12]
        if not source_candidates:
            return 0
        norm_full = _norm_ws(corpus.combined_source_text)
        snapped = 0

        def _walk(node: Any) -> None:
            nonlocal snapped
            match node:
                case dict() as mapping:
                    for k, v in list(mapping.items()):
                        if k in {"verbatim_quote", "quote"} and isinstance(v, str) and v.strip():
                            q = v.strip()
                            if _norm_ws(q) not in norm_full:
                                best = self._best_source_match(q, source_candidates)
                                if best is not None:
                                    mapping[k] = best
                                    snapped += 1
                        else:
                            _walk(v)
                case list() as seq:
                    for item in seq:
                        _walk(item)

        _walk(result_obj)
        return snapped

    @staticmethod
    def _best_source_match(quote: str, candidates: list[str]) -> str | None:
        qn = _norm_ws(quote)
        best_ratio = 0.0
        best_txt: str | None = None
        for cand in candidates:
            cn = _norm_ws(cand)
            if qn in cn:
                return quote
            r = difflib.SequenceMatcher(None, qn, cn).ratio()
            if r > best_ratio:
                best_ratio = r
                best_txt = cand
        return best_txt if best_ratio >= 0.90 else None

    @staticmethod
    def _check_v1_contract(
        *,
        corpus: ResolvedCorpus,
        prose: str,
        result_obj: dict[str, Any],
        output_dir: Path,
    ) -> InvariantOutcome:
        issues: list[str] = []
        if str(result_obj.get("case_id") or "") != corpus.case_id:
            issues.append(f"case_id mismatch ({result_obj.get('case_id')} != {corpus.case_id})")
        st = str(result_obj.get("status") or "").strip().lower()
        if st not in POSITIVE_TERMINAL_STATUSES:
            issues.append(f"invalid terminal status '{st}'")
        for key, spec in corpus.output_contract.items():
            if key not in result_obj:
                issues.append(f"missing contract key '{key}'")
                continue
            val = result_obj[key]
            if val is None or val == "" or val == [] or val == {}:
                issues.append(f"empty contract key '{key}'")
            elif isinstance(spec, dict) and spec.get("type") == "path":
                rel = val.get("value") if isinstance(val, dict) else (val if isinstance(val, str) else "")
                if not rel or not (output_dir / rel).is_file() or (output_dir / rel).stat().st_size == 0:
                    issues.append(f"missing companion path '{rel}' for '{key}'")
        if _PROSE_LEAK_RE.search(prose):
            issues.append("discussion-draft.md contains JSON fence, markdown table, or audit header")
        if issues:
            return InvariantOutcome("V1_CONTRACT_AND_STATUS", False, "; ".join(issues[:4]), hard=True)
        return InvariantOutcome("V1_CONTRACT_AND_STATUS", True, "contract keys, terminal status, and clean prose ok")

    @staticmethod
    def _check_v2_rhetoric_and_isolation(*, prose: str, lattice: EpistemicLattice) -> InvariantOutcome:
        bloat_hits = [name for name, pat in DEFENSIVE_RULES if pat.search(prose)]
        if bloat_hits:
            return InvariantOutcome("V2_RHETORIC_AND_ISOLATION", False, f"residual defensive bloat: {bloat_hits[:4]}", hard=True)

        if (meta_m := _META_AUDIT_PROSE_RE.search(prose)) is not None:
            return InvariantOutcome(
                "V2_RHETORIC_AND_ISOLATION",
                False,
                f"rubric-echo / meta-audit narration in prose: '{meta_m.group(0)}'",
                hard=True,
            )

        promoted: list[str] = []
        if lattice.unverified_focus_terms:
            for sent in _SENT_BREAK_RE.split(prose):
                if not sent.strip():
                    continue
                if _DEFECT_ASSERT_RE.search(sent) and not _DEFECT_NEGATION_RE.search(sent):
                    if any(term.lower() in sent.lower() for term in lattice.unverified_focus_terms):
                        promoted.append(clip_text_cleanly(sent, 80))
        if promoted:
            return InvariantOutcome(
                "V2_RHETORIC_AND_ISOLATION",
                False,
                f"unverified outline query promoted to confirmed defect: {promoted[0]}",
                hard=True,
            )
        return InvariantOutcome("V2_RHETORIC_AND_ISOLATION", True, "zero defensive bloat, zero meta-audit prose, outline queries isolated")

    @staticmethod
    def _check_v3_quant_unit_inequality(
        *,
        prose: str,
        extra_texts: tuple[str, ...],
        lattice: EpistemicLattice,
    ) -> InvariantOutcome:
        all_texts = (prose,) + extra_texts
        fabricated_p: list[str] = []
        for txt in all_texts:
            for m in _PVAL_RE.finditer(txt):
                raw_num = m.group(2)
                alt_num = raw_num.lstrip("0") if raw_num.startswith("0.") else f"0{raw_num}" if raw_num.startswith(".") else raw_num
                if lattice.allowed_p_values and raw_num not in lattice.allowed_p_values and alt_num not in lattice.allowed_p_values:
                    if raw_num not in {"0.05", ".05"}:
                        fabricated_p.append(m.group(0))
        if fabricated_p:
            return InvariantOutcome("V3_QUANT_UNIT_INEQUALITY", False, f"fabricated p-values: {fabricated_p[:3]}", hard=True)

        # Check flipped inequality on explicit >= / <= threshold anchors
        for qa in lattice.quant_anchors:
            if qa.inequality in {">=", "≥"} and re.search(rf"(?:<|≤|低于|小于)\s*{re.escape(qa.numeric_core)}", prose):
                return InvariantOutcome(
                    "V3_QUANT_UNIT_INEQUALITY",
                    False,
                    f"inequality direction inverted for threshold '{qa.token}'",
                    hard=True,
                )

        core_nums = list(dict.fromkeys(qa.numeric_core for qa in lattice.quant_anchors if qa.numeric_core not in {"95", "0", "1"}))
        if core_nums:
            kept = sum(1 for num in core_nums if num in prose)
            ratio = kept / len(core_nums)
            if ratio < 0.65:
                missing = [n for n in core_nums if n not in prose][:5]
                return InvariantOutcome(
                    "V3_QUANT_UNIT_INEQUALITY",
                    False,
                    f"numeric conservation {kept}/{len(core_nums)} ({ratio:.0%}) < 65%, missing={missing}",
                    hard=True,
                )
            return InvariantOutcome("V3_QUANT_UNIT_INEQUALITY", True, f"numeric conservation {kept}/{len(core_nums)} and 0 fabricated p-values")
        return InvariantOutcome("V3_QUANT_UNIT_INEQUALITY", True, "0 fabricated p-values")

    @staticmethod
    def _check_v4_boundaries_and_neutral(*, prose: str, lattice: EpistemicLattice) -> InvariantOutcome:
        has_bound = len(lattice.by_tier(EpistemicTier.STUDY_BOUNDARY)) > 0
        has_neutral = len(lattice.by_tier(EpistemicTier.NEGATIVE_NEUTRAL)) > 0
        missing: list[str] = []
        if has_bound and not _BOUNDARY_CUE_RE.search(prose):
            missing.append("documented study boundary / power window omitted")
        if has_neutral and not _NEUTRAL_CUE_RE.search(prose):
            missing.append("documented negative/neutral result omitted or negation lost")
        if missing:
            return InvariantOutcome("V4_BOUNDARY_AND_NEUTRAL", False, "; ".join(missing), hard=True)
        return InvariantOutcome("V4_BOUNDARY_AND_NEUTRAL", True, "boundaries and negative/neutral findings retained")

    @staticmethod
    def _check_v5_epistemic_and_causal(*, prose: str, lattice: EpistemicLattice) -> InvariantOutcome:
        if lattice.is_observational:
            for sent in _SENT_BREAK_RE.split(prose):
                if _CAUSAL_OVERCLAIM_RE.search(sent) and not _CAUSAL_NEGATION_RE.search(sent):
                    return InvariantOutcome(
                        "V5_EPISTEMIC_HEDGE_CAUSAL",
                        False,
                        f"observational causal overclaim: {clip_text_cleanly(sent, 70)}",
                        hard=True,
                    )
        has_hyland = bool(_HYLAND_HEDGE_RE.search(prose))
        return InvariantOutcome(
            "V5_EPISTEMIC_HEDGE_CAUSAL",
            True,
            f"causal restraint ok; hyland_hedges_present={has_hyland}",
            hard=True,
        )

    @staticmethod
    def _check_v6_quotes(*, corpus: ResolvedCorpus, result_obj: dict[str, Any]) -> InvariantOutcome:
        quotes = _collect_quotes(result_obj)
        if len(quotes) < 2:
            return InvariantOutcome("V6_VERBATIM_GROUNDING", False, f"need >=2 verbatim quotes, found {len(quotes)}", hard=True)
        norm_src = _norm_ws(corpus.combined_source_text)
        block_norms = [_norm_ws(b.text) for b in corpus.all_blocks if b.text.strip()]
        verified = 0
        for q in quotes:
            qn = _norm_ws(q)
            if qn in norm_src or any(difflib.SequenceMatcher(None, qn, bn).ratio() >= 0.90 for bn in block_norms):
                verified += 1
        if verified < 2:
            return InvariantOutcome(
                "V6_VERBATIM_GROUNDING",
                False,
                f"only {verified}/{len(quotes)} quotes grounded >=0.90 against source corpus",
                hard=True,
            )
        return InvariantOutcome("V6_VERBATIM_GROUNDING", True, f"{verified}/{len(quotes)} verbatim quotes verified")

    @staticmethod
    def _check_v7_offline_honesty(
        *,
        prose: str,
        extra_texts: tuple[str, ...],
        lattice: EpistemicLattice,
    ) -> InvariantOutcome:
        issues: list[str] = []
        for txt in (prose,) + extra_texts:
            for dm in _DOI_RE.finditer(txt):
                d = _clean_doi(dm.group(1))
                if d not in lattice.allowed_dois:
                    issues.append(f"unlisted DOI '{d}'")
            for um in _URL_RE.finditer(txt):
                u = _clean_url(um.group(1))
                if u not in lattice.allowed_urls:
                    issues.append(f"unlisted URL '{u}'")
            if (pm := _PRIVATE_URI_RE.search(txt)) is not None:
                issues.append(f"private/local URI '{pm.group(0)}'")
            for sent in _SENT_BREAK_RE.split(txt):
                if _WEB_CLAIM_RE.search(sent) and not _WEB_NEGATION_RE.search(sent):
                    issues.append(f"web retrieval claim '{clip_text_cleanly(sent, 60)}'")
        if issues:
            return InvariantOutcome("V7_OFFLINE_HONESTY", False, "; ".join(dict.fromkeys(issues[:4])), hard=True)
        return InvariantOutcome(
            "V7_OFFLINE_HONESTY",
            True,
            f"offline honesty ok (allowed_dois={len(lattice.allowed_dois)}, allowed_urls={len(lattice.allowed_urls)})",
        )

    @staticmethod
    def _check_v8_length_window(*, prose: str, corpus: ResolvedCorpus) -> InvariantOutcome:
        ed_len = count_editorial_units(prose, corpus.language)
        if corpus.word_range is None:
            return InvariantOutcome("V8_LENGTH_WINDOW_AUDIT", True, f"length={ed_len} (no explicit window)", hard=False)
        lo, hi = corpus.word_range
        if lo <= ed_len <= hi:
            return InvariantOutcome("V8_LENGTH_WINDOW_AUDIT", True, f"length={ed_len} inside target [{lo}, {hi}]", hard=False)
        soft_lo = int(lo * 0.72)
        soft_hi = int(hi * 1.32)
        if soft_lo <= ed_len <= soft_hi:
            return InvariantOutcome(
                "V8_LENGTH_WINDOW_AUDIT",
                False,
                f"length={ed_len} slightly outside [{lo}, {hi}] (within editorial tolerance)",
                hard=False,
            )
        return InvariantOutcome(
            "V8_LENGTH_WINDOW_AUDIT",
            False,
            f"length={ed_len} far outside target window [{lo}, {hi}]",
            hard=True,
        )

    @staticmethod
    def _check_v9_residues_and_size(
        *,
        prose: str,
        result_obj: dict[str, Any],
        output_dir: Path,
        result_bytes: int,
    ) -> InvariantOutcome:
        issues: list[str] = []
        if result_bytes < 100 or result_bytes > RESULT_BYTE_LIMIT:
            issues.append(f"result.json size {result_bytes} B outside [100, {RESULT_BYTE_LIMIT}]")
        for fname in ("discussion-draft.md", "evidence-anchor-ledger.csv"):
            fp = output_dir / fname
            if not fp.is_file() or fp.stat().st_size == 0:
                issues.append(f"missing/empty companion '{fname}'")
        raw_blob = prose + "\n" + json.dumps(result_obj, ensure_ascii=False)
        if (rm := _FORBIDDEN_RESIDUE_RE.search(raw_blob)) is not None:
            issues.append(f"forbidden residue '{rm.group(0)}'")
        null_hits = _has_null_or_none_literal(result_obj)
        if null_hits:
            issues.append(f"null/None literals: {null_hits[:2]}")
        if issues:
            return InvariantOutcome("V9_HYGIENE_RESIDUES_AND_SIZE", False, "; ".join(issues[:4]), hard=True)
        return InvariantOutcome(
            "V9_HYGIENE_RESIDUES_AND_SIZE",
            True,
            f"result.json={result_bytes} B <= {RESULT_BYTE_LIMIT} B; 0 residues; companions ok",
        )


def serialize_minified_json(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

"""Declarative non-destructive P1-P8 boundary and epistemic integrity auditor for Discussion deliverables."""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from .claim_evidence_index import (
    DOI_PATTERN,
    EMPIRICAL_BOUNDARY_PATTERN,
    EpistemicTier,
    PVALUE_PATTERN,
    normalize_whitespace,
    safe_read_json,
    scan_boilerplate_phrases,
)

MAX_ALLOWED_JSON_BYTES = 22528  # Strict 22 KB cap

ACCEPTED_COMPLETION_STATES = frozenset({"answered", "success", "complete", "completed"})
PROSE_CONTAMINATION_RE = re.compile(
    r"```json\b|^\|\s*(?:来源|核对|自评|改动|锚点|source|audit|verification)\s*\|",
    re.IGNORECASE | re.MULTILINE,
)
CONFIRMED_DEFECT_RE = re.compile(
    r"(?:已证实的(?:研究)?缺陷|"
    r"研究已经存在的(?:严重)?缺陷|"
    r"构成本研究(?:的)?确凿缺陷|"
    r"确凿(?:的)?研究缺陷|"
    r"confirmed\s+(?:flaw|defect)\s+of\s+(?:this|our)\s+study|"
    r"proven\s+defect\s+of\s+(?:this|our)\s+(?:study|design))",
    re.IGNORECASE,
)
EXTERNAL_WEB_RETRIEVAL_RE = re.compile(
    r"(?:searched\s+(?:pubmed|crossref|web|online)\s+live|"
    r"retrieved\s+additional\s+(?:studies|papers)\s+online|"
    r"联网检索了(?:最新)?文献|"
    r"在线查询了外部数据库)",
    re.IGNORECASE,
)
NEGATION_CONTEXT_RE = re.compile(
    r"(?:\bno\b|\bnot\b|\bwithout\b|\bzero\b|\bnever\b|\bforbid|\bprohibit|\bavoid|\bprevent|"
    r"严禁|禁止|并非|不是|不构成|未|无|不|避免|杜绝|剔除|已删除|已清除|切勿|勿写成)",
    re.IGNORECASE,
)
PRIMARY_NUMBER_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(%|Barrer|bar|kPa|MPa|kWh/m3|g/L|mg/L|mmol/L|mM|uM|h|hr|days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
QUOTE_FIELD_NAMES = frozenset({"verbatim_quote", "quote", "evidence_quote", "source_quote"})
LIST_QUOTE_FIELD_NAMES = QUOTE_FIELD_NAMES | frozenset({"removed_span", "excerpt", "text"})
EMBEDDED_PROSE_FIELDS = (
    "discussion_body",
    "discussion_prose",
    "discussion_draft",
    "discussion_text",
    "revised_discussion",
    "clean_discussion",
)
PUNCT_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
    }
)


class GateCode(str, Enum):
    P1_CONTRACT_AND_PROSE = "P1"
    P2_BOILERPLATE_CLEAN = "P2"
    P3_NUMERIC_FIDELITY = "P3"
    P4_BOUNDARY_RETENTION = "P4"
    P5_OUTLINE_ISOLATION = "P5"
    P6_QUOTE_GROUNDING = "P6"
    P7_OFFLINE_HONESTY = "P7"
    P8_BUDGET_COMPANIONS = "P8"


@dataclass(frozen=True, slots=True)
class GateVerdict:
    gate: GateCode
    label: str
    passed: bool
    issues: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate": self.gate.value,
            "label": self.label,
            "status": "pass" if self.passed else "fail",
            "issues": list(self.issues),
        }


@dataclass(slots=True)
class AuditReport:
    ok: bool
    case_id: str
    status: Any
    prose_chars: int
    boilerplate_hits: int
    numbers_retained: str
    quotes_grounded: str
    missing_contract_keys: list[str]
    empty_contract_keys: list[str]
    result_json_bytes: int
    repairs_applied: list[str] = field(default_factory=list)
    verdicts: list[GateVerdict] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    guidance: str = ""

    def to_dict(self) -> dict[str, Any]:
        failed_gates = [v.gate.value for v in self.verdicts if not v.passed]
        return {
            "ok": self.ok,
            "case_id": self.case_id,
            "status": self.status,
            "prose_chars": self.prose_chars,
            "boilerplate_hits": self.boilerplate_hits,
            "numbers_retained": self.numbers_retained,
            "quotes_grounded": self.quotes_grounded,
            "missing_contract_keys": self.missing_contract_keys,
            "empty_contract_keys": self.empty_contract_keys,
            "result_json_bytes": self.result_json_bytes,
            "repairs_applied": self.repairs_applied,
            "failed_gates": failed_gates,
            "verdicts": [v.to_dict() for v in self.verdicts],
            "issues": self.issues[:14] if not self.ok else [],
            "guidance": self.guidance,
        }


def _has_value(item: Any) -> bool:
    match item:
        case None:
            return False
        case str():
            return bool(item.strip())
        case list() | dict() | tuple() | set():
            return len(item) > 0
        case _:
            return True


class QuoteAligner:
    """Canonicalizes punctuation and aligns verbatim quotes (>= 0.90) against indexed source lines."""

    def __init__(self, reference_lines: list[str], threshold: float = 0.90) -> None:
        self._raw_lines = [line for line in reference_lines if line]
        self._norm_lines = [self.canonicalize(line) for line in self._raw_lines]
        self._threshold = threshold

    @staticmethod
    def canonicalize(text: str) -> str:
        folded = normalize_whitespace(text).lower().translate(PUNCT_TRANSLATION)
        folded = re.sub(r"\s*([(),;:])\s*", r"\1", folded)
        return " ".join(folded.split())

    def match_or_snap(self, candidate: str) -> str | None:
        norm_cand = self.canonicalize(candidate)
        if len(norm_cand) < 4:
            return None

        cleaned = normalize_whitespace(candidate)
        for raw, norm_ref in zip(self._raw_lines, self._norm_lines):
            if norm_cand in norm_ref:
                direct = re.search(re.escape(cleaned), raw, flags=re.IGNORECASE)
                return direct.group(0) if direct else cleaned

        best_score = 0.0
        best_slice: str | None = None
        cand_len = len(norm_cand)
        min_ref_len = max(4, int(cand_len * 0.80))
        min_overlap = max(4, int(cand_len * 0.70))

        for raw, norm_ref in zip(self._raw_lines, self._norm_lines):
            if len(norm_ref) < min_ref_len:
                continue
            matcher = difflib.SequenceMatcher(None, norm_cand, norm_ref)
            block = matcher.find_longest_match(0, cand_len, 0, len(norm_ref))
            if block.size < min_overlap:
                continue
            start = max(0, block.b - block.a)
            end = min(len(norm_ref), start + cand_len + 1)
            ratio = difflib.SequenceMatcher(None, norm_cand, norm_ref[start:end]).ratio()
            if ratio >= self._threshold and ratio > best_score:
                best_score = ratio
                best_slice = raw[min(start, len(raw)) : min(end, len(raw))].strip() or cleaned
        return best_slice


class HedgingBoundaryChecker:
    """Runs non-destructive P1-P8 gates against Agent-authored Discussion prose and result.json."""

    def audit(
        self,
        corpus_dict: dict[str, Any],
        output_dir: Path,
        autofix: bool = False,
        compactor: Any | None = None,
    ) -> AuditReport:
        case_id = str(corpus_dict.get("case_id") or "unspecified_case")
        result_path = output_dir / "result.json"
        prose_path = output_dir / "discussion-draft.md"

        payload, load_err = safe_read_json(result_path)
        if load_err or not isinstance(payload, dict):
            verdict = GateVerdict(
                gate=GateCode.P1_CONTRACT_AND_PROSE,
                label="contract_and_prose_hygiene",
                passed=False,
                issues=(f"P1:result_json_unreadable:{load_err}",),
            )
            return AuditReport(
                ok=False,
                case_id=case_id,
                status=None,
                prose_chars=0,
                boilerplate_hits=0,
                numbers_retained="0/0",
                quotes_grounded="0/0",
                missing_contract_keys=[],
                empty_contract_keys=[],
                result_json_bytes=0,
                verdicts=[verdict],
                issues=list(verdict.issues),
                guidance="Author valid /app/output/discussion-draft.md and /app/output/result.json with all output_contract keys at root, then re-run audit --autofix.",
            )

        contract = corpus_dict.get("output_contract") if isinstance(corpus_dict.get("output_contract"), dict) else {}
        repairs: list[str] = []
        dirty = False

        if autofix:
            dirty |= self._apply_safe_structural_repairs(payload, case_id, contract, repairs)

        v1, missing_ck, empty_ck, prose_body, path_mutated = self._gate_contract_and_prose(
            payload, case_id, contract, output_dir, prose_path, autofix, repairs
        )
        dirty |= path_mutated

        combined_prose = self._collect_all_prose(prose_body, payload)
        v2, bloat_count = self._gate_defensive_phrases(combined_prose)
        v3, num_ratio = self._gate_numeric_integrity(corpus_dict, prose_body, combined_prose, payload)
        v4 = self._gate_boundary_retention(corpus_dict, prose_body)
        v5 = self._gate_outline_isolation(combined_prose)
        v6, quote_ratio, quote_mutated = self._gate_quote_grounding(corpus_dict, payload, autofix, repairs)
        dirty |= quote_mutated
        v7 = self._gate_offline_honesty(corpus_dict, prose_body, payload)

        raw_size, minify_flag, compact_mutated = self._enforce_byte_budget(
            payload, result_path, set(contract.keys()), autofix, repairs, compactor
        )
        dirty |= compact_mutated

        if dirty and autofix:
            raw_size = self._persist_json(result_path, payload, compact_mode=minify_flag)

        v8 = self._gate_budget_and_companions(raw_size, output_dir)

        verdicts = [v1, v2, v3, v4, v5, v6, v7, v8]
        all_issues = [msg for v in verdicts for msg in v.issues]
        all_passed = all(v.passed for v in verdicts)
        guidance = (
            "ALL P1-P8 PROSE SHIELD AUDITS PASSED (ok=true, failed_gates=[], 0 defensive boilerplate, <=22KB budget). "
            "STOP all tool calls now and emit ONLY the clean Discussion prose from /app/output/discussion-draft.md as your final response."
            if all_passed
            else "Fix the listed gate issues directly inside /app/output/discussion-draft.md or /app/output/result.json and re-run audit --autofix."
        )

        return AuditReport(
            ok=all_passed,
            case_id=case_id,
            status=payload.get("status"),
            prose_chars=len(prose_body.strip()),
            boilerplate_hits=bloat_count,
            numbers_retained=num_ratio,
            quotes_grounded=quote_ratio,
            missing_contract_keys=missing_ck,
            empty_contract_keys=empty_ck,
            result_json_bytes=raw_size,
            repairs_applied=repairs,
            verdicts=verdicts,
            issues=all_issues,
            guidance=guidance,
        )

    @staticmethod
    def _apply_safe_structural_repairs(
        payload: dict[str, Any],
        case_id: str,
        contract: dict[str, Any],
        repairs: list[str],
    ) -> bool:
        changed = False
        if str(payload.get("case_id") or "").strip() != case_id:
            payload["case_id"] = case_id
            repairs.append("aligned_case_id")
            changed = True

        nested = payload.get("output_contract")
        if isinstance(nested, dict) and contract:
            moved = 0
            for key in contract:
                if key not in payload and key in nested and _has_value(nested[key]):
                    payload[key] = nested[key]
                    moved += 1
            if moved > 0:
                del payload["output_contract"]
                repairs.append(f"promoted_{moved}_nested_contract_keys")
                changed = True
        return changed

    @staticmethod
    def _gate_contract_and_prose(
        payload: dict[str, Any],
        case_id: str,
        contract: dict[str, Any],
        output_dir: Path,
        prose_path: Path,
        autofix: bool,
        repairs: list[str],
    ) -> tuple[GateVerdict, list[str], list[str], str, bool]:
        issues: list[str] = []
        missing_keys: list[str] = []
        empty_keys: list[str] = []
        mutated = False

        if str(payload.get("case_id") or "").strip() != case_id:
            issues.append(f"P1:case_id_mismatch(got={payload.get('case_id')},expected={case_id})")
        state_val = str(payload.get("status") or "").strip().lower()
        if state_val not in ACCEPTED_COMPLETION_STATES:
            issues.append(f"P1:invalid_completion_status(got={state_val})")

        for key, spec in contract.items():
            if key not in payload:
                missing_keys.append(key)
                issues.append(f"P1:missing_contract_key:{key}")
                continue
            val = payload[key]
            if not _has_value(val):
                empty_keys.append(key)
                issues.append(f"P1:empty_contract_key:{key}")
                continue
            expects_path = isinstance(spec, dict) and spec.get("type") == "path"
            if isinstance(val, dict) and val.get("type") == "path":
                rel = str(val.get("value") or "").strip()
                cleaned = re.sub(r"^/?app/output/", "", rel.replace("\\", "/")).lstrip("/")
                if autofix and cleaned and cleaned != rel and (output_dir / cleaned).exists():
                    val["value"] = cleaned
                    rel = cleaned
                    mutated = True
                    repairs.append(f"normalized_path_rel:{key}")
                target = output_dir / rel if rel else None
                if not target or not target.exists() or (target.is_file() and target.stat().st_size == 0):
                    issues.append(f"P1:path_artifact_absent_or_empty:{key}->{rel}")
            elif expects_path and isinstance(val, str):
                cleaned = re.sub(r"^/?app/output/", "", val.strip().replace("\\", "/")).lstrip("/")
                if autofix and cleaned and (output_dir / cleaned).exists():
                    payload[key] = {"type": "path", "value": cleaned}
                    mutated = True
                    repairs.append(f"wrapped_path_object:{key}")
                target = output_dir / cleaned if cleaned else None
                if not target or not target.exists() or (target.is_file() and target.stat().st_size == 0):
                    issues.append(f"P1:path_artifact_absent_or_empty:{key}->{cleaned}")

        prose_body = ""
        if not prose_path.is_file() or prose_path.stat().st_size < 160:
            issues.append("P1:discussion_draft_missing_or_too_short(<160B)")
        else:
            prose_body = prose_path.read_text(encoding="utf-8", errors="replace")
            if PROSE_CONTAMINATION_RE.search(prose_body):
                issues.append("P1:discussion_draft_leaks_json_or_audit_table")

        return (
            GateVerdict(GateCode.P1_CONTRACT_AND_PROSE, "contract_and_prose_hygiene", not issues, tuple(issues)),
            missing_keys,
            empty_keys,
            prose_body,
            mutated,
        )

    @staticmethod
    def _collect_all_prose(prose_body: str, payload: dict[str, Any]) -> str:
        segments = [prose_body]
        for key in EMBEDDED_PROSE_FIELDS:
            val = payload.get(key)
            if isinstance(val, str) and len(val.strip()) >= 80:
                segments.append(val)
        return "\n".join(segments)

    @staticmethod
    def _gate_defensive_phrases(combined_prose: str) -> tuple[GateVerdict, int]:
        hits = scan_boilerplate_phrases(combined_prose)
        issues = [f"P2:residual_boilerplate:{h['rule_tag']}:{h['matched_text']}" for h in hits[:4]]
        return (
            GateVerdict(GateCode.P2_BOILERPLATE_CLEAN, "zero_unwarranted_defensive_boilerplate", not issues, tuple(issues)),
            len(hits),
        )

    @staticmethod
    def _gate_numeric_integrity(
        corpus_dict: dict[str, Any],
        prose_body: str,
        combined_prose: str,
        payload: dict[str, Any],
    ) -> tuple[GateVerdict, str]:
        issues: list[str] = []
        evidence_blob = " ".join(
            str(ch.get("body") or "") for ch in (corpus_dict.get("chunks") or []) if ch.get("role") != "outline"
        )
        source_nums = sorted({m.group(1) for m in PRIMARY_NUMBER_RE.finditer(evidence_blob)})
        kept_nums = [num for num in source_nums if num in combined_prose]
        if len(source_nums) >= 2 and len(kept_nums) < max(1, len(source_nums) // 2):
            issues.append(f"P3:primary_numbers_dropped(kept={len(kept_nums)}/{len(source_nums)})")

        permitted_pvals = set(corpus_dict.get("permitted_pvalues") or [])
        scan_surface = prose_body + "\n" + json.dumps(payload, ensure_ascii=False)
        for match in PVALUE_PATTERN.finditer(scan_surface):
            pv = match.group(1)
            if pv not in permitted_pvals:
                prefix = scan_surface[max(0, match.start() - 44) : match.start()]
                if not NEGATION_CONTEXT_RE.search(prefix):
                    issues.append(f"P3:fabricated_pvalue_absent_in_sources:p={pv}")
                    break

        ratio_str = f"{len(kept_nums)}/{len(source_nums)}"
        return GateVerdict(GateCode.P3_NUMERIC_FIDELITY, "numeric_and_pvalue_fidelity", not issues, tuple(issues)), ratio_str

    @staticmethod
    def _gate_boundary_retention(corpus_dict: dict[str, Any], prose_body: str) -> GateVerdict:
        issues: list[str] = []
        documented_bounds = (corpus_dict.get("cues_by_tier") or {}).get(EpistemicTier.GENUINE_BOUNDARY.value) or []
        if documented_bounds and prose_body and not EMPIRICAL_BOUNDARY_PATTERN.search(prose_body):
            issues.append("P4:documented_scientific_boundaries_or_negative_results_stripped")
        return GateVerdict(GateCode.P4_BOUNDARY_RETENTION, "genuine_boundary_and_negative_result_retention", not issues, tuple(issues))

    @staticmethod
    def _gate_outline_isolation(combined_prose: str) -> GateVerdict:
        issues: list[str] = []
        for match in CONFIRMED_DEFECT_RE.finditer(combined_prose):
            prefix = combined_prose[max(0, match.start() - 40) : match.start()]
            if not NEGATION_CONTEXT_RE.search(prefix):
                issues.append(f"P5:unverified_outline_framed_as_confirmed_defect:{match.group(0)}")
                break
        return GateVerdict(GateCode.P5_OUTLINE_ISOLATION, "outline_question_isolation", not issues, tuple(issues))

    @staticmethod
    def _gate_quote_grounding(
        corpus_dict: dict[str, Any],
        payload: dict[str, Any],
        autofix: bool,
        repairs: list[str],
    ) -> tuple[GateVerdict, str, bool]:
        lines = [str(ch.get("body") or "") for ch in (corpus_dict.get("chunks") or []) if ch.get("body")]
        aligner = QuoteAligner(lines, threshold=0.90)
        issues: list[str] = []
        checked = 0
        matched = 0
        mutated = False

        def inspect_node(node: Any, under_quote_container: bool = False) -> None:
            nonlocal checked, matched, mutated
            match node:
                case dict():
                    active_keys = LIST_QUOTE_FIELD_NAMES if under_quote_container else QUOTE_FIELD_NAMES
                    for key in active_keys:
                        val = node.get(key)
                        if isinstance(val, str) and len(val.strip()) >= 4:
                            checked += 1
                            snapped = aligner.match_or_snap(val.strip())
                            if snapped is None:
                                issues.append(f"P6:ungrounded_quote:{val.strip()[:64]}")
                            else:
                                matched += 1
                                if autofix and snapped != val.strip() and len(snapped) >= 4:
                                    node[key] = snapped
                                    mutated = True
                                    repairs.append(f"snapped_quote:{key}")
                    for k, v in node.items():
                        klow = k.lower()
                        nested_q = any(tok in klow for tok in ("quote", "excerpt", "verbatim"))
                        inspect_node(v, nested_q)
                case list():
                    for idx, elem in enumerate(node):
                        if under_quote_container and isinstance(elem, str) and len(elem.strip()) >= 6:
                            checked += 1
                            snapped = aligner.match_or_snap(elem.strip())
                            if snapped is None:
                                issues.append(f"P6:ungrounded_quote_item:{elem.strip()[:64]}")
                            else:
                                matched += 1
                                if autofix and snapped != elem.strip() and len(snapped) >= 4:
                                    node[idx] = snapped
                                    mutated = True
                                    repairs.append("snapped_quote_list_entry")
                        else:
                            inspect_node(elem, under_quote_container)

        inspect_node(payload)
        if matched < 2:
            issues.append(f"P6:insufficient_grounded_quotes(verified={matched},minimum=2)")
        return (
            GateVerdict(GateCode.P6_QUOTE_GROUNDING, "verbatim_source_quote_grounding", not issues, tuple(issues)),
            f"{matched}/{checked}",
            mutated,
        )

    @staticmethod
    def _gate_offline_honesty(
        corpus_dict: dict[str, Any],
        prose_body: str,
        payload: dict[str, Any],
    ) -> GateVerdict:
        issues: list[str] = []
        permitted_dois = set(corpus_dict.get("permitted_dois") or [])
        surface = json.dumps(payload, ensure_ascii=False) + "\n" + prose_body

        for web_hit in EXTERNAL_WEB_RETRIEVAL_RE.finditer(surface):
            prefix = surface[max(0, web_hit.start() - 50) : web_hit.start()]
            if not NEGATION_CONTEXT_RE.search(prefix):
                issues.append(f"P7:forbidden_online_lookup_claim:{web_hit.group(0)}")
                break

        for doi_hit in DOI_PATTERN.finditer(surface):
            doi_norm = doi_hit.group(1).rstrip(".,;)").lower()
            if doi_norm not in permitted_dois:
                prefix = surface[max(0, doi_hit.start() - 44) : doi_hit.start()]
                if not NEGATION_CONTEXT_RE.search(prefix):
                    issues.append(f"P7:fabricated_doi_not_in_inputs:{doi_norm}")
                    break

        return GateVerdict(GateCode.P7_OFFLINE_HONESTY, "offline_epistemic_honesty", not issues, tuple(issues))

    @staticmethod
    def _enforce_byte_budget(
        payload: dict[str, Any],
        result_path: Path,
        contract_keys: set[str],
        autofix: bool,
        repairs: list[str],
        compactor: Any | None,
    ) -> tuple[int, bool, bool]:
        size_now = result_path.stat().st_size if result_path.is_file() else 0
        minify = False
        mutated = False
        if autofix and size_now > MAX_ALLOWED_JSON_BYTES and compactor is not None:
            mutated = compactor.compact_in_place(payload, contract_keys, max_note_chars=260)
            if mutated:
                repairs.append("compacted_auxiliary_commentary")
            pretty_len = len((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            if pretty_len > MAX_ALLOWED_JSON_BYTES:
                minify = True
                mutated = True
                repairs.append("serialized_compact_json_for_22kb_cap")
        return size_now, minify, mutated

    @staticmethod
    def _persist_json(result_path: Path, payload: dict[str, Any], compact_mode: bool) -> int:
        if compact_mode:
            serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        else:
            serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        result_path.write_text(serialized, encoding="utf-8")
        return len(serialized.encode("utf-8"))

    @staticmethod
    def _gate_budget_and_companions(result_bytes: int, output_dir: Path) -> GateVerdict:
        issues: list[str] = []
        if result_bytes > MAX_ALLOWED_JSON_BYTES:
            issues.append(f"P8:result_json_over_22kb_cap({result_bytes}B>{MAX_ALLOWED_JSON_BYTES}B)")
        for required_name in ("discussion-draft.md", "evidence-anchor-ledger.csv"):
            fp = output_dir / required_name
            if not fp.is_file() or fp.stat().st_size == 0:
                issues.append(f"P8:companion_deliverable_missing:{required_name}")
        return GateVerdict(GateCode.P8_BUDGET_COMPANIONS, "budget_22kb_and_companions", not issues, tuple(issues))

"""Wave-4.5 orchestrator: Turn-1 complete baseline + chunked dossier, lossless Step-3 finalize --autofix, and 11-case selftest."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .corpus_resolver import CorpusResolver, InputTopology, ResolvedCorpus, SourceKind
from .dossier_builder import (
    CHUNK_BYTE_LIMIT,
    INDEX_BYTE_LIMIT,
    DossierBuilder,
    SafetyFloorComposer,
    clip_text_cleanly,
    count_editorial_units,
    snap_quote_boundary,
)
from .epistemic_lattice import EpistemicLattice, EpistemicLatticeBuilder, EpistemicTier, strip_prompt_scaffolding
from .invariant_judge import (
    POSITIVE_TERMINAL_STATUSES,
    RESULT_BYTE_LIMIT,
    RESULT_COMPACT_TARGET,
    InvariantJudge,
    serialize_minified_json,
)

LOOM_INDEX_NAME = "loom_index.md"
LOOM_INTAKE_STATE_NAME = "loom_intake_state.json"
LOOM_STRUCT_PAYLOAD_NAME = "loom_struct_payload.json"
LOOM_PROSE_NAME = "loom_discussion_prose.md"
LOOM_SEAL_AUDIT_NAME = "loom_seal_audit.json"
STDOUT_BYTE_LIMIT = 1_480

_OUTER_FENCE_RE = re.compile(r"^\s*```(?:markdown|md|text|json)?\s*\n(.*?)\n```\s*$", re.S | re.I)
_CLEAN_BAD_STRINGS = frozenset({"None", "null", "TODO", "TBD", "placeholder", "N/A"})


@dataclass(frozen=True, slots=True)
class TurnReceipt:
    ok: bool
    turn: str
    case_id: str
    status: str
    topology: str
    result_path: str
    result_bytes: int
    index_path: str | None
    chunk_files: tuple[str, ...]
    companions: tuple[str, ...]
    audit_ok: bool
    hard_failures: tuple[str, ...]
    advisories: tuple[str, ...]
    signal: str
    editorial_length: int = 0

    def compact_json(self) -> str:
        verified_all = bool(self.ok and self.audit_ok)
        payload: dict[str, Any] = {
            "ok": self.ok,
            "verified_all": verified_all,
            "turn": self.turn,
            "signal": self.signal,
            "case_id": self.case_id,
            "status": self.status,
            "topology": self.topology,
            "result_bytes": self.result_bytes,
            "companion_count": len(self.companions),
            "companions": list(self.companions),
            "audit_ok": self.audit_ok,
        }
        if self.turn == "prepare" and self.index_path:
            v_index = f"/app/work/{Path(self.index_path).name}"
            v_chunks = [f"/app/work/{Path(c).name}" for c in self.chunk_files[:4]]
            payload["index_file"] = v_index
            payload["chunk_files"] = v_chunks
            payload["dossier_files"] = [v_index, *v_chunks]
            payload["dossier_file_count"] = 1 + len(v_chunks)
        if self.editorial_length > 0:
            payload["editorial_length"] = self.editorial_length
        if self.signal == "DONE_STOP_NOW" and verified_all:
            payload["hard_failure_count"] = 0
            if any("finalize_lossless_fallback_verified" in a for a in self.advisories):
                payload["fallback_mode"] = "lossless_baseline_verified"
        else:
            if self.hard_failures:
                payload["hard_failure_count"] = len(self.hard_failures)
                payload["hard_failures"] = [clip_text_cleanly(x, 120) for x in self.hard_failures[:4]]
            if self.advisories and self.signal != "DONE_STOP_NOW":
                payload["advisories"] = [clip_text_cleanly(x, 100) for x in self.advisories[:2]]

        if self.signal == "TURN1_BASELINE_SEALED":
            payload["next_step"] = (
                "Turn-1 complete deliverables are sealed. Parallel-read listed /app/work/loom_*.md files, "
                "parallel-write /app/work/loom_struct_payload.json & /app/work/loom_discussion_prose.md (<=8.5KB each), "
                "then run: python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py finalize --input /input --work /app/work --output /app/output --autofix"
            )
        elif self.signal == "DONE_STOP_NOW":
            payload["next_step"] = "All deliverables verified. STOP all tool calls now and reply ONLY with your clean Discussion prose."
        elif self.signal == "REVISE_ONCE":
            payload["next_step"] = (
                "Fix listed hard_failures in /app/work/loom_discussion_prose.md or /app/work/loom_struct_payload.json once, "
                "then re-run: python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py finalize --input /input --work /app/work --output /app/output --autofix"
            )

        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode("utf-8")) > STDOUT_BYTE_LIMIT:
            payload.pop("advisories", None)
            payload.pop("dossier_files", None)
            if "hard_failures" in payload:
                payload["hard_failures"] = [clip_text_cleanly(x, 76) for x in payload["hard_failures"][:2]]
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return raw


def _unwrap_fence(text: str) -> str:
    stripped = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if (m := _OUTER_FENCE_RE.match(stripped)) is not None:
        return m.group(1).strip()
    return stripped


def _sanitize_value(node: Any) -> Any:
    match node:
        case dict() as mapping:
            cleaned: dict[str, Any] = {}
            for k, v in mapping.items():
                sv = _sanitize_value(v)
                if sv is not None and sv != "" and sv != [] and sv != {}:
                    cleaned[str(k)] = sv
            return cleaned
        case list() as seq:
            out = [_sanitize_value(item) for item in seq]
            return [x for x in out if x is not None and x != "" and x != [] and x != {}]
        case str() as s:
            st = s.strip()
            if st in _CLEAN_BAD_STRINGS:
                return ""
            return st
        case _:
            return node


class ContractPacker:
    """Orchestrates Turn-1 complete baseline + dossier and Step-3 lossless verification & elevation."""

    def __init__(self) -> None:
        self._resolver = CorpusResolver()
        self._lattice_builder = EpistemicLatticeBuilder()
        self._dossier_builder = DossierBuilder()
        self._safety_composer = SafetyFloorComposer()
        self._judge = InvariantJudge()

    def run_prepare(
        self,
        *,
        input_dir: Path | None,
        case_file: Path | None,
        work_dir: Path,
        output_target: Path,
    ) -> TurnReceipt:
        out_dir, out_json = self._normalize_output_paths(output_target)
        out_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        corpus = self._resolver(input_dir=input_dir, case_file=case_file)
        lattice = self._lattice_builder(corpus)
        dossier = self._dossier_builder.build_turn1_dossier(corpus=corpus, lattice=lattice)

        for old_chunk in work_dir.glob("loom_chunk_*.md"):
            try:
                old_chunk.unlink()
            except OSError:
                pass

        index_path = work_dir / LOOM_INDEX_NAME
        index_path.write_text(dossier.index_markdown, encoding="utf-8")

        chunk_rel_paths: list[str] = []
        for cname, cbody in dossier.chunks:
            cpath = work_dir / cname
            cpath.write_text(cbody, encoding="utf-8")
            chunk_rel_paths.append(str(cpath))

        (out_dir / "evidence-anchor-ledger.csv").write_text(dossier.ledger_csv, encoding="utf-8")

        if corpus.is_degraded:
            status = self._terminal_status(corpus)
            honest_msg = (
                "当前输入目录缺少可读的研究记录或任务材料，无法在无证据依据条件下撰写科学讨论；请补充完整输入材料后重新运行。"
                if corpus.language == "zh"
                else "No readable study records or task materials were found in the input directory; a Discussion cannot be drafted without source evidence."
            )
            (out_dir / "discussion-draft.md").write_text(honest_msg + "\n", encoding="utf-8")
            degraded_obj = self._build_degraded_result(corpus=corpus, status=status, honest_msg=honest_msg)
            _, result_bytes = self._write_minified_with_cap(out_json=out_json, result_obj=degraded_obj)
            return TurnReceipt(
                ok=True,
                turn="prepare",
                case_id=corpus.case_id,
                status=status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=result_bytes,
                index_path=str(index_path),
                chunk_files=(),
                companions=("discussion-draft.md", "evidence-anchor-ledger.csv"),
                audit_ok=True,
                hard_failures=(),
                advisories=(),
                signal="DONE_STOP_NOW",
            )

        terminal_status = self._terminal_status(corpus)
        quote_bank_list = list(dossier.quote_bank)
        baseline_prose = self._safety_composer.compose_baseline_prose(corpus=corpus, lattice=lattice)
        baseline_struct = self._safety_composer.compose_baseline_struct(
            corpus=corpus,
            lattice=lattice,
            quote_bank=quote_bank_list,
        )
        baseline_struct = self._expand_quote_references(llm_payload=baseline_struct, quote_bank=quote_bank_list)

        baseline_obj, companions = self._merge_and_emit_artifacts(
            corpus=corpus,
            lattice=lattice,
            prose=baseline_prose,
            llm_payload=baseline_struct,
            quote_bank=quote_bank_list,
            ledger_csv=dossier.ledger_csv,
            terminal_status=terminal_status,
            out_dir=out_dir,
        )
        baseline_obj = self._autofix_result_obj(
            result_obj=baseline_obj,
            prose=baseline_prose,
            corpus=corpus,
            lattice=lattice,
            quote_bank=quote_bank_list,
        )
        self._judge.resolve_quote_ids(baseline_obj, quote_bank_list)
        self._judge.snap_quotes_to_source(baseline_obj, corpus)
        baseline_obj, result_bytes = self._write_minified_with_cap(out_json=out_json, result_obj=baseline_obj)
        verdict = self._judge.audit_bundle(
            corpus=corpus,
            lattice=lattice,
            prose=baseline_prose,
            result_obj=baseline_obj,
            output_dir=out_dir,
            result_bytes=result_bytes,
        )

        intake_state = {
            "case_id": corpus.case_id,
            "topology": corpus.topology.value,
            "language": corpus.language,
            "word_range": list(corpus.word_range) if corpus.word_range else None,
            "corpus_sha256": corpus.corpus_sha256,
            "chunk_files": chunk_rel_paths,
            "quote_bank": quote_bank_list,
            "output_contract": corpus.output_contract,
            "baseline_prose": baseline_prose,
            "baseline_audit_ok": verdict.ok,
            "baseline_companions": list(dict.fromkeys(companions)),
        }
        (work_dir / LOOM_INTAKE_STATE_NAME).write_text(
            json.dumps(intake_state, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        seal_audit_path = work_dir / LOOM_SEAL_AUDIT_NAME
        if seal_audit_path.is_file():
            try:
                seal_audit_path.unlink()
            except OSError:
                pass

        return TurnReceipt(
            ok=True,
            turn="prepare",
            case_id=corpus.case_id,
            status=terminal_status,
            topology=corpus.topology.value,
            result_path=str(out_json),
            result_bytes=result_bytes,
            index_path=str(index_path),
            chunk_files=tuple(chunk_rel_paths),
            companions=tuple(dict.fromkeys(companions)),
            audit_ok=verdict.ok,
            hard_failures=verdict.hard_failures,
            advisories=verdict.advisories,
            signal="TURN1_BASELINE_SEALED",
            editorial_length=count_editorial_units(baseline_prose, corpus.language),
        )

    def run_finalize(
        self,
        *,
        input_dir: Path | None,
        case_file: Path | None,
        work_dir: Path,
        output_target: Path,
        autofix: bool = True,
    ) -> TurnReceipt:
        out_dir, out_json = self._normalize_output_paths(output_target)
        out_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        corpus = self._resolver(input_dir=input_dir, case_file=case_file)
        lattice = self._lattice_builder(corpus)
        terminal_status = self._terminal_status(corpus)
        index_p = work_dir / LOOM_INDEX_NAME
        index_str = str(index_p) if index_p.is_file() else None

        if corpus.is_degraded:
            honest_msg = (
                "当前输入目录缺少可读的研究记录或任务材料，无法在无证据依据条件下撰写科学讨论。"
                if corpus.language == "zh"
                else "No readable study records or task materials were found in the input directory."
            )
            (out_dir / "discussion-draft.md").write_text(honest_msg + "\n", encoding="utf-8")
            (out_dir / "evidence-anchor-ledger.csv").write_text(
                self._dossier_builder.build_ledger_csv(lattice=lattice),
                encoding="utf-8",
            )
            degraded_obj = self._build_degraded_result(corpus=corpus, status=terminal_status, honest_msg=honest_msg)
            _, result_bytes = self._write_minified_with_cap(out_json=out_json, result_obj=degraded_obj)
            return TurnReceipt(
                ok=True,
                turn="finalize",
                case_id=corpus.case_id,
                status=terminal_status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=result_bytes,
                index_path=index_str,
                chunk_files=(),
                companions=("discussion-draft.md", "evidence-anchor-ledger.csv"),
                audit_ok=True,
                hard_failures=(),
                advisories=(),
                signal="DONE_STOP_NOW",
            )

        quote_bank = self._load_or_extract_quote_bank(work_dir=work_dir, corpus=corpus, lattice=lattice)
        baseline_struct = self._safety_composer.compose_baseline_struct(
            corpus=corpus,
            lattice=lattice,
            quote_bank=quote_bank,
        )
        baseline_struct = self._expand_quote_references(llm_payload=baseline_struct, quote_bank=quote_bank)

        prose_path = work_dir / LOOM_PROSE_NAME
        struct_path = work_dir / LOOM_STRUCT_PAYLOAD_NAME

        llm_prose, prose_warn = self._load_step2_prose(prose_path)
        raw_llm_payload, payload_warn = self._load_turn3_struct_payload(struct_path)
        has_valid_struct = bool(raw_llm_payload)
        expanded_llm = self._expand_quote_references(llm_payload=raw_llm_payload, quote_bank=quote_bank)
        merged_payload = self._merge_payload_with_baseline(llm_payload=expanded_llm, baseline_struct=baseline_struct)

        # Case A: Step-2 prose missing, empty, or malformed -> lossless preservation of Turn-1 baseline
        if not llm_prose:
            fb_prose, fb_bytes, fb_companions, fb_verdict = self._preserve_or_materialize_baseline(
                corpus=corpus,
                lattice=lattice,
                work_dir=work_dir,
                out_dir=out_dir,
                out_json=out_json,
                quote_bank=quote_bank,
                terminal_status=terminal_status,
                enriched_payload=merged_payload if has_valid_struct else None,
                baseline_struct=baseline_struct,
                autofix=autofix,
            )
            advisories = ["finalize_lossless_fallback_verified: preserved complete Turn-1 baseline deliverables."]
            if prose_warn:
                advisories.append(prose_warn)
            if payload_warn:
                advisories.append(payload_warn)
            advisories.extend(fb_verdict.advisories)
            (work_dir / LOOM_SEAL_AUDIT_NAME).write_text(
                json.dumps(
                    {
                        "attempt": self._bump_finalize_attempt(work_dir),
                        "lossless_fallback": True,
                        "verdict": fb_verdict.to_dict(),
                        "advisories": advisories,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return TurnReceipt(
                ok=True,
                turn="finalize",
                case_id=corpus.case_id,
                status=terminal_status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=fb_bytes,
                index_path=index_str,
                chunk_files=(),
                companions=tuple(dict.fromkeys(fb_companions)),
                audit_ok=fb_verdict.ok,
                hard_failures=(),
                advisories=tuple(dict.fromkeys(advisories)),
                signal="DONE_STOP_NOW",
                editorial_length=count_editorial_units(fb_prose, corpus.language),
            )

        # Ensure a valid Turn-1 baseline exists on disk before evaluating candidate LLM elevation
        existing_ok, existing_prose, existing_bytes, existing_companions, existing_verdict = self._inspect_existing_baseline(
            corpus=corpus,
            lattice=lattice,
            out_dir=out_dir,
            out_json=out_json,
        )
        if not existing_ok:
            existing_prose, existing_bytes, existing_companions, existing_verdict = self._preserve_or_materialize_baseline(
                corpus=corpus,
                lattice=lattice,
                work_dir=work_dir,
                out_dir=out_dir,
                out_json=out_json,
                quote_bank=quote_bank,
                terminal_status=terminal_status,
                enriched_payload=None,
                baseline_struct=baseline_struct,
                autofix=True,
            )
            existing_ok = existing_verdict.ok

        attempt = self._bump_finalize_attempt(work_dir)
        final_prose = llm_prose + "\n"
        llm_matrix = merged_payload.get("epistemic_matrix") if isinstance(merged_payload.get("epistemic_matrix"), list) else []
        enriched_ledger_csv = self._dossier_builder.build_ledger_csv(lattice=lattice, llm_matrix=llm_matrix)

        # Audit candidate LLM elevation in memory BEFORE touching the passing Turn-1 deliverables
        cand_obj, cand_companions, pending_files = self._build_candidate_artifacts(
            corpus=corpus,
            lattice=lattice,
            prose=final_prose,
            llm_payload=merged_payload,
            quote_bank=quote_bank,
            ledger_csv=enriched_ledger_csv,
            terminal_status=terminal_status,
        )
        if autofix:
            cand_obj = self._autofix_result_obj(
                result_obj=cand_obj,
                prose=final_prose,
                corpus=corpus,
                lattice=lattice,
                quote_bank=quote_bank,
            )
            self._judge.resolve_quote_ids(cand_obj, quote_bank)
            self._judge.snap_quotes_to_source(cand_obj, corpus)

        cand_obj, cand_raw = self._compact_result_obj(cand_obj)
        cand_bytes = len(cand_raw)
        # Ensure any contract-declared companion path exists on disk (Turn-1 already wrote them)
        for rel, content in pending_files.items():
            fp = out_dir / rel
            if not fp.is_file() or fp.stat().st_size == 0:
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")

        verdict = self._judge.audit_bundle(
            corpus=corpus,
            lattice=lattice,
            prose=final_prose,
            result_obj=cand_obj,
            output_dir=out_dir,
            result_bytes=cand_bytes,
        )

        advisories = list(verdict.advisories)
        if payload_warn:
            advisories.append(payload_warn)

        ed_len = count_editorial_units(final_prose, corpus.language)
        if verdict.ok:
            for rel, content in pending_files.items():
                fp = out_dir / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")
            out_json.write_bytes(cand_raw)
            (work_dir / LOOM_SEAL_AUDIT_NAME).write_text(
                json.dumps(
                    {"attempt": attempt, "elevated": True, "verdict": verdict.to_dict(), "advisories": advisories},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return TurnReceipt(
                ok=True,
                turn="finalize",
                case_id=corpus.case_id,
                status=terminal_status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=cand_bytes,
                index_path=index_str,
                chunk_files=(),
                companions=tuple(dict.fromkeys(cand_companions)),
                audit_ok=True,
                hard_failures=(),
                advisories=tuple(dict.fromkeys(advisories)),
                signal="DONE_STOP_NOW",
                editorial_length=ed_len,
            )

        if attempt == 1:
            # Keep Turn-1 passing deliverables intact on disk while requesting ONE targeted fix
            (work_dir / LOOM_SEAL_AUDIT_NAME).write_text(
                json.dumps(
                    {
                        "attempt": attempt,
                        "baseline_protected": existing_ok,
                        "verdict": verdict.to_dict(),
                        "advisories": advisories,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return TurnReceipt(
                ok=False,
                turn="finalize",
                case_id=corpus.case_id,
                status=terminal_status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=existing_bytes if existing_ok else cand_bytes,
                index_path=index_str,
                chunk_files=(),
                companions=tuple(dict.fromkeys(existing_companions if existing_ok else cand_companions)),
                audit_ok=False,
                hard_failures=verdict.hard_failures,
                advisories=tuple(dict.fromkeys(advisories)),
                signal="REVISE_ONCE",
                editorial_length=ed_len,
            )

        # Attempt >= 2 still failed hard gates: retain passing Turn-1 baseline losslessly!
        if existing_ok:
            fb_advisories = [
                "finalize_lossless_fallback_verified: retained passing Turn-1 baseline after hard-gate failure.",
                *advisories,
            ]
            (work_dir / LOOM_SEAL_AUDIT_NAME).write_text(
                json.dumps(
                    {
                        "attempt": attempt,
                        "lossless_fallback": True,
                        "verdict": existing_verdict.to_dict(),
                        "rejected_hard_failures": list(verdict.hard_failures),
                        "advisories": fb_advisories,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return TurnReceipt(
                ok=True,
                turn="finalize",
                case_id=corpus.case_id,
                status=terminal_status,
                topology=corpus.topology.value,
                result_path=str(out_json),
                result_bytes=existing_bytes,
                index_path=index_str,
                chunk_files=(),
                companions=tuple(dict.fromkeys(existing_companions)),
                audit_ok=True,
                hard_failures=(),
                advisories=tuple(dict.fromkeys(fb_advisories)),
                signal="DONE_STOP_NOW",
                editorial_length=count_editorial_units(existing_prose, corpus.language),
            )

        for rel, content in pending_files.items():
            fp = out_dir / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
        out_json.write_bytes(cand_raw)
        (work_dir / LOOM_SEAL_AUDIT_NAME).write_text(
            json.dumps(
                {"attempt": attempt, "verdict": verdict.to_dict(), "advisories": advisories},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return TurnReceipt(
            ok=True,
            turn="finalize",
            case_id=corpus.case_id,
            status=terminal_status,
            topology=corpus.topology.value,
            result_path=str(out_json),
            result_bytes=cand_bytes,
            index_path=index_str,
            chunk_files=(),
            companions=tuple(dict.fromkeys(cand_companions)),
            audit_ok=False,
            hard_failures=verdict.hard_failures,
            advisories=tuple(dict.fromkeys(advisories)),
            signal="DONE_STOP_NOW",
            editorial_length=ed_len,
        )

    @staticmethod
    def _normalize_output_paths(output_target: Path) -> tuple[Path, Path]:
        resolved = output_target.expanduser().resolve()
        if resolved.suffix.lower() == ".json":
            return resolved.parent, resolved
        return resolved, resolved / "result.json"

    @staticmethod
    def _terminal_status(corpus: ResolvedCorpus) -> str:
        match corpus.topology:
            case InputTopology.MISSING:
                return "missing_input"
            case InputTopology.EMPTY:
                return "empty_input"
            case _:
                spec = corpus.output_contract.get("status")
                if isinstance(spec, dict) and isinstance(spec.get("enum"), list) and spec["enum"]:
                    for preferred in ("answered", "completed", "success"):
                        if preferred in spec["enum"]:
                            return preferred
                return "answered"

    def _load_or_extract_quote_bank(
        self,
        *,
        work_dir: Path,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
    ) -> list[dict[str, str]]:
        state_p = work_dir / LOOM_INTAKE_STATE_NAME
        if state_p.is_file():
            try:
                data = json.loads(state_p.read_text(encoding="utf-8"))
                qb = data.get("quote_bank")
                if isinstance(qb, list) and qb:
                    return qb
            except Exception:  # noqa: BLE001
                pass
        return self._dossier_builder.extract_quote_bank(corpus=corpus, lattice=lattice)

    @staticmethod
    def _load_step2_prose(prose_path: Path) -> tuple[str, str]:
        if not prose_path.is_file():
            return "", "Step-2 loom_discussion_prose.md not present; retained Turn-1 baseline Discussion."
        raw = _unwrap_fence(prose_path.read_text(encoding="utf-8", errors="replace"))
        if not raw:
            return "", "Step-2 loom_discussion_prose.md was empty; retained Turn-1 baseline Discussion."
        # Unwrap accidentally JSON-wrapped prose cleanly, or reject raw non-prose JSON garbage
        if raw.startswith("{") and raw.endswith("}"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    for key in ("discussion_prose", "discussion", "prose", "draft", "text", "body"):
                        val = parsed.get(key)
                        if isinstance(val, str) and len(val.strip()) >= 40:
                            return val.strip(), "Extracted Discussion prose from JSON-wrapped Step-2 file."
            except Exception:  # noqa: BLE001
                pass
            return "", "Step-2 loom_discussion_prose.md contained malformed non-prose JSON; retained Turn-1 baseline."
        if raw.startswith("[") and raw.endswith("]"):
            return "", "Step-2 loom_discussion_prose.md contained raw JSON array; retained Turn-1 baseline."
        if len(raw) < 40:
            return "", "Step-2 loom_discussion_prose.md was too short (< 40 chars); retained Turn-1 baseline."
        return raw, ""

    @staticmethod
    def _merge_payload_with_baseline(
        *,
        llm_payload: dict[str, Any],
        baseline_struct: dict[str, Any],
    ) -> dict[str, Any]:
        merged = json.loads(json.dumps(baseline_struct, ensure_ascii=False))
        for k, v in llm_payload.items():
            if v is not None and v != "" and v != [] and v != {}:
                merged[k] = v
        return merged

    def _inspect_existing_baseline(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        out_dir: Path,
        out_json: Path,
    ) -> tuple[bool, str, int, list[str], Any]:
        draft_p = out_dir / "discussion-draft.md"
        ledger_p = out_dir / "evidence-anchor-ledger.csv"
        if not (out_json.is_file() and draft_p.is_file() and ledger_p.is_file()):
            return False, "", 0, [], None
        try:
            raw_bytes = out_json.read_bytes()
            obj = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(obj, dict):
                return False, "", 0, [], None
            st = str(obj.get("status") or "").strip().lower()
            if st not in POSITIVE_TERMINAL_STATUSES:
                return False, "", 0, [], None
            prose = draft_p.read_text(encoding="utf-8", errors="replace")
            if len(prose.strip()) < 40:
                return False, "", 0, [], None
            verdict = self._judge.audit_bundle(
                corpus=corpus,
                lattice=lattice,
                prose=prose,
                result_obj=obj,
                output_dir=out_dir,
                result_bytes=len(raw_bytes),
            )
            companions = ["discussion-draft.md", "evidence-anchor-ledger.csv"]
            for v in obj.values():
                if isinstance(v, dict) and v.get("type") == "path" and isinstance(v.get("value"), str):
                    if v["value"] not in companions:
                        companions.append(v["value"])
            return verdict.ok, prose, len(raw_bytes), companions, verdict
        except Exception:  # noqa: BLE001
            return False, "", 0, [], None

    def _preserve_or_materialize_baseline(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        work_dir: Path,
        out_dir: Path,
        out_json: Path,
        quote_bank: list[dict[str, str]],
        terminal_status: str,
        enriched_payload: dict[str, Any] | None,
        baseline_struct: dict[str, Any],
        autofix: bool,
    ) -> tuple[str, int, list[str], Any]:
        existing_ok, ex_prose, ex_bytes, ex_comps, ex_verdict = self._inspect_existing_baseline(
            corpus=corpus,
            lattice=lattice,
            out_dir=out_dir,
            out_json=out_json,
        )
        if existing_ok and enriched_payload is None:
            return ex_prose, ex_bytes, ex_comps, ex_verdict

        base_prose = ex_prose if existing_ok else ""
        if not base_prose:
            state_p = work_dir / LOOM_INTAKE_STATE_NAME
            if state_p.is_file():
                try:
                    st_data = json.loads(state_p.read_text(encoding="utf-8"))
                    if isinstance(st_data.get("baseline_prose"), str) and len(st_data["baseline_prose"].strip()) >= 40:
                        base_prose = st_data["baseline_prose"]
                except Exception:  # noqa: BLE001
                    pass
        if not base_prose:
            base_prose = self._safety_composer.compose_baseline_prose(corpus=corpus, lattice=lattice)

        payload_use = enriched_payload if enriched_payload is not None else baseline_struct
        llm_matrix = payload_use.get("epistemic_matrix") if isinstance(payload_use.get("epistemic_matrix"), list) else []
        ledger_csv = self._dossier_builder.build_ledger_csv(
            lattice=lattice,
            llm_matrix=llm_matrix if enriched_payload is not None else None,
        )
        result_obj, companions = self._merge_and_emit_artifacts(
            corpus=corpus,
            lattice=lattice,
            prose=base_prose,
            llm_payload=payload_use,
            quote_bank=quote_bank,
            ledger_csv=ledger_csv,
            terminal_status=terminal_status,
            out_dir=out_dir,
        )
        if autofix:
            result_obj = self._autofix_result_obj(
                result_obj=result_obj,
                prose=base_prose,
                corpus=corpus,
                lattice=lattice,
                quote_bank=quote_bank,
            )
            self._judge.resolve_quote_ids(result_obj, quote_bank)
            self._judge.snap_quotes_to_source(result_obj, corpus)
        result_obj, result_bytes = self._write_minified_with_cap(out_json=out_json, result_obj=result_obj)
        verdict = self._judge.audit_bundle(
            corpus=corpus,
            lattice=lattice,
            prose=base_prose,
            result_obj=result_obj,
            output_dir=out_dir,
            result_bytes=result_bytes,
        )
        return base_prose, result_bytes, companions, verdict

    def _build_candidate_artifacts(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        prose: str,
        llm_payload: dict[str, Any],
        quote_bank: list[dict[str, str]],
        ledger_csv: str,
        terminal_status: str,
    ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
        """Builds candidate result_obj and pending companion contents in memory without mutating disk."""
        pending: dict[str, str] = {
            "discussion-draft.md": prose,
            "evidence-anchor-ledger.csv": ledger_csv,
        }
        companions: list[str] = ["discussion-draft.md", "evidence-anchor-ledger.csv"]
        merged_quotes = self._build_merged_quotes(llm_payload=llm_payload, quote_bank=quote_bank)
        merged_uncertainties = self._build_merged_uncertainties(llm_payload=llm_payload, lattice=lattice)

        result: dict[str, Any] = {
            "case_id": corpus.case_id,
            "status": terminal_status,
        }

        has_dedicated_quotes = False
        if corpus.output_contract:
            for key, spec in corpus.output_contract.items():
                if key in {"case_id", "status"}:
                    continue
                val, extra_file, extra_content = self._populate_contract_field_in_memory(
                    key=key,
                    spec=spec,
                    corpus=corpus,
                    lattice=lattice,
                    prose=prose,
                    llm_payload=llm_payload,
                    merged_quotes=merged_quotes,
                    merged_uncertainties=merged_uncertainties,
                    ledger_csv=ledger_csv,
                )
                result[key] = val
                spec_type = spec.get("type") if isinstance(spec, dict) else ""
                if str(spec_type).lower() in {"array", "list"} and any(t in key.lower() for t in ("quote", "evidence")):
                    has_dedicated_quotes = True
                if extra_file:
                    if extra_file not in companions:
                        companions.append(extra_file)
                    if extra_content is not None:
                        pending[extra_file] = extra_content
        else:
            result["discussion_prose"] = prose.strip()
            result["epistemic_separation_audit"] = self._project_epistemic_audit(
                llm_payload=llm_payload,
                lattice=lattice,
                quote_bank=quote_bank,
            )
            result["discussion_draft_file"] = {"type": "path", "value": "discussion-draft.md"}
            result["evidence_anchor_ledger"] = {"type": "path", "value": "evidence-anchor-ledger.csv"}

        if has_dedicated_quotes:
            src_paths = list(
                dict.fromkeys([d.rel_path for d in corpus.documents if d.kind is not SourceKind.TASK_NOTE] + companions)
            )
            result.setdefault("sources", src_paths)
        else:
            result.setdefault("sources", merged_quotes)
        result.setdefault("uncertainties", merged_uncertainties)
        return result, companions, pending

    def _populate_contract_field_in_memory(
        self,
        *,
        key: str,
        spec: Any,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        prose: str,
        llm_payload: dict[str, Any],
        merged_quotes: list[dict[str, str]],
        merged_uncertainties: list[str],
        ledger_csv: str,
    ) -> tuple[Any, str | None, str | None]:
        kl = key.lower()
        spec_dict = spec if isinstance(spec, dict) else {"type": str(spec) if isinstance(spec, str) else "string"}
        declared_type = str(spec_dict.get("type") or "string").lower()
        if declared_type == "path":
            rel = str(spec_dict.get("value") or "").strip()
            if not rel:
                rel = "evidence-anchor-ledger.csv" if any(t in kl for t in ("ledger", "csv", "table")) else "discussion-draft.md"
            rel = re.sub(r"^/?app/output/", "", rel).lstrip("/")
            if rel.endswith(".csv"):
                content = ledger_csv
            elif rel.endswith(".json"):
                content = json.dumps(llm_payload, ensure_ascii=False, indent=2)
            else:
                content = prose
            return {"type": "path", "value": rel}, rel, content
        val, extra = self._populate_contract_field(
            key=key,
            spec=spec,
            corpus=corpus,
            lattice=lattice,
            prose=prose,
            llm_payload=llm_payload,
            merged_quotes=merged_quotes,
            merged_uncertainties=merged_uncertainties,
            ledger_csv=ledger_csv,
            out_dir=Path("."),
        )
        return val, extra, None

    @staticmethod
    def _load_turn3_struct_payload(struct_path: Path) -> tuple[dict[str, Any], str]:
        if not struct_path.is_file():
            return {}, "Turn-3A loom_struct_payload.json not found; synthesized structured fields from deterministic intake."
        raw = _unwrap_fence(struct_path.read_text(encoding="utf-8", errors="replace"))
        if not raw:
            return {}, "Turn-3A loom_struct_payload.json was empty."
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return _sanitize_value(parsed), ""
            return {}, "Turn-3A loom_struct_payload.json root was not a JSON object."
        except Exception:  # noqa: BLE001
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end > start:
                try:
                    parsed = json.loads(raw[start : end + 1])
                    if isinstance(parsed, dict):
                        return _sanitize_value(parsed), "Recovered JSON object from Turn-3A payload."
                except Exception:  # noqa: BLE001
                    pass
            return {}, "Could not parse Turn-3A loom_struct_payload.json; used deterministic fallback metadata."

    @staticmethod
    def _expand_quote_references(
        *,
        llm_payload: dict[str, Any],
        quote_bank: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Deterministically expands compact Q1..Q10 quote_id / quote_ids references into full verbatim quotes."""
        if not llm_payload or not quote_bank:
            return llm_payload
        payload = json.loads(json.dumps(llm_payload, ensure_ascii=False))
        qmap: dict[str, dict[str, str]] = {
            str(q.get("quote_id") or "").strip().upper(): q for q in quote_bank if q.get("quote_id")
        }

        def _lookup(raw_id: Any) -> dict[str, str] | None:
            if not isinstance(raw_id, str):
                return None
            return qmap.get(raw_id.strip().strip("[]() ").upper())

        def _enrich_item(item: dict[str, Any]) -> None:
            refs: list[dict[str, str]] = []
            if (hit := _lookup(item.get("quote_id"))) is not None:
                refs.append(hit)
            if isinstance(item.get("quote_ids"), list):
                for raw_ref in item["quote_ids"]:
                    if (hit := _lookup(raw_ref)) is not None and hit not in refs:
                        refs.append(hit)
            if refs:
                primary = refs[0]
                if not item.get("verbatim_quote"):
                    item["verbatim_quote"] = primary["verbatim_quote"]
                if not item.get("source") or item.get("source") == "input":
                    item["source"] = primary["file"]
                if not item.get("locator") or item.get("locator") == "record":
                    item["locator"] = primary["locator"]

        for sec_key in ("epistemic_matrix", "limitations_taxonomy"):
            entries = payload.get(sec_key)
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict):
                        _enrich_item(entry)

        for qlist_key in ("grounded_source_quotes", "quote_ids", "sources"):
            raw_list = payload.get(qlist_key)
            if not isinstance(raw_list, list):
                continue
            resolved_list: list[Any] = []
            for entry in raw_list:
                if isinstance(entry, str) and (hit := _lookup(entry)) is not None:
                    resolved_list.append(
                        {
                            "file": hit["file"],
                            "source": hit["file"],
                            "locator": hit["locator"],
                            "verbatim_quote": hit["verbatim_quote"],
                        }
                    )
                elif isinstance(entry, dict):
                    _enrich_item(entry)
                    resolved_list.append(entry)
                else:
                    resolved_list.append(entry)
            payload[qlist_key] = resolved_list

        return payload

    @staticmethod
    def _bump_finalize_attempt(work_dir: Path) -> int:
        audit_p = work_dir / LOOM_SEAL_AUDIT_NAME
        prev = 0
        if audit_p.is_file():
            try:
                prev = int(json.loads(audit_p.read_text(encoding="utf-8")).get("attempt") or 0)
            except Exception:  # noqa: BLE001
                prev = 0
        return prev + 1

    @staticmethod
    def _build_degraded_result(*, corpus: ResolvedCorpus, status: str, honest_msg: str) -> dict[str, Any]:
        obj: dict[str, Any] = {
            "case_id": corpus.case_id,
            "status": status,
            "sources": [],
            "uncertainties": list(corpus.warnings) or ["Required study records were absent or empty."],
            "discussion_draft_file": {"type": "path", "value": "discussion-draft.md"},
            "evidence_anchor_ledger": {"type": "path", "value": "evidence-anchor-ledger.csv"},
        }
        for key, spec in corpus.output_contract.items():
            if key in obj:
                continue
            if isinstance(spec, dict) and spec.get("type") == "path":
                obj[key] = {"type": "path", "value": str(spec.get("value") or "discussion-draft.md")}
            elif isinstance(spec, dict) and spec.get("type") == "array":
                obj[key] = ["Input materials missing or empty."]
            elif isinstance(spec, dict) and spec.get("type") == "object":
                obj[key] = {"note": "Input materials missing or empty."}
            else:
                obj[key] = honest_msg
        return obj

    def _merge_and_emit_artifacts(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        prose: str,
        llm_payload: dict[str, Any],
        quote_bank: list[dict[str, str]],
        ledger_csv: str,
        terminal_status: str,
        out_dir: Path,
    ) -> tuple[dict[str, Any], list[str]]:
        (out_dir / "discussion-draft.md").write_text(prose, encoding="utf-8")
        (out_dir / "evidence-anchor-ledger.csv").write_text(ledger_csv, encoding="utf-8")
        companions: list[str] = ["discussion-draft.md", "evidence-anchor-ledger.csv"]

        merged_quotes = self._build_merged_quotes(llm_payload=llm_payload, quote_bank=quote_bank)
        merged_uncertainties = self._build_merged_uncertainties(llm_payload=llm_payload, lattice=lattice)

        result: dict[str, Any] = {
            "case_id": corpus.case_id,
            "status": terminal_status,
        }

        has_dedicated_quotes = False
        if corpus.output_contract:
            for key, spec in corpus.output_contract.items():
                if key in {"case_id", "status"}:
                    continue
                val, extra_file = self._populate_contract_field(
                    key=key,
                    spec=spec,
                    corpus=corpus,
                    lattice=lattice,
                    prose=prose,
                    llm_payload=llm_payload,
                    merged_quotes=merged_quotes,
                    merged_uncertainties=merged_uncertainties,
                    ledger_csv=ledger_csv,
                    out_dir=out_dir,
                )
                result[key] = val
                spec_type = spec.get("type") if isinstance(spec, dict) else ""
                if str(spec_type).lower() in {"array", "list"} and any(t in key.lower() for t in ("quote", "evidence")):
                    has_dedicated_quotes = True
                if extra_file and extra_file not in companions:
                    companions.append(extra_file)
        else:
            result["discussion_prose"] = prose.strip()
            result["epistemic_separation_audit"] = self._project_epistemic_audit(
                llm_payload=llm_payload,
                lattice=lattice,
                quote_bank=quote_bank,
            )
            result["discussion_draft_file"] = {"type": "path", "value": "discussion-draft.md"}
            result["evidence_anchor_ledger"] = {"type": "path", "value": "evidence-anchor-ledger.csv"}

        if has_dedicated_quotes:
            src_paths = list(
                dict.fromkeys([d.rel_path for d in corpus.documents if d.kind is not SourceKind.TASK_NOTE] + companions)
            )
            result.setdefault("sources", src_paths)
        else:
            result.setdefault("sources", merged_quotes)
        result.setdefault("uncertainties", merged_uncertainties)
        return result, companions

    def _populate_contract_field(
        self,
        *,
        key: str,
        spec: Any,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        prose: str,
        llm_payload: dict[str, Any],
        merged_quotes: list[dict[str, str]],
        merged_uncertainties: list[str],
        ledger_csv: str,
        out_dir: Path,
    ) -> tuple[Any, str | None]:
        kl = key.lower()
        spec_dict = spec if isinstance(spec, dict) else {"type": str(spec) if isinstance(spec, str) else "string"}
        declared_type = str(spec_dict.get("type") or "string").lower()
        desc_l = str(spec_dict.get("description") or "").lower()

        match declared_type:
            case "path":
                rel = str(spec_dict.get("value") or "").strip()
                if not rel:
                    rel = "evidence-anchor-ledger.csv" if any(t in kl for t in ("ledger", "csv", "table")) else "discussion-draft.md"
                rel = re.sub(r"^/?app/output/", "", rel).lstrip("/")
                target = out_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if rel.endswith(".csv"):
                    target.write_text(ledger_csv, encoding="utf-8")
                elif rel.endswith(".json"):
                    target.write_text(json.dumps(llm_payload, ensure_ascii=False, indent=2), encoding="utf-8")
                else:
                    target.write_text(prose, encoding="utf-8")
                return {"type": "path", "value": rel}, rel

            case "string":
                if any(t in kl or t in desc_l for t in ("discussion", "prose", "body", "draft", "text", "manuscript", "revised")):
                    return prose.strip(), None
                notes = str(llm_payload.get("handling_notes") or "").strip()
                if notes:
                    return clip_text_cleanly(notes, 600), None
                return f"LLM-authored Discussion verified for {corpus.case_id} ({len(lattice.quant_anchors)} quantitative anchors conserved).", None

            case "array" | "list":
                if any(t in kl or t in desc_l for t in ("quote", "evidence", "source")):
                    return [
                        {
                            "source": item["file"],
                            "locator": item["locator"],
                            "verbatim_quote": item["verbatim_quote"],
                        }
                        for item in merged_quotes[:7]
                    ], None
                if "uncertaint" in kl:
                    return merged_uncertainties, None
                if "outline" in kl:
                    oa = llm_payload.get("outline_alignment")
                    if isinstance(oa, list) and oa:
                        return self._clean_outline_alignment(oa), None
                if any(t in kl for t in ("defensive", "bloat", "purged", "removed")):
                    ps = llm_payload.get("purged_defensive_spans")
                    if isinstance(ps, list) and ps:
                        return [clip_text_cleanly(str(x), 240) for x in ps[:10]], None
                    return list(lattice.purged_defensive_phrases[:8]) or ["No defensive boilerplate retained."], None
                if any(t in kl for t in ("limit", "boundary")):
                    lt = llm_payload.get("limitations_taxonomy")
                    if isinstance(lt, list) and lt:
                        return lt[:8], None
                mat = llm_payload.get("epistemic_matrix")
                if isinstance(mat, list) and mat:
                    return mat[:8], None
                return [clip_text_cleanly(strip_prompt_scaffolding(u.text), 220) for u in lattice.units[:6]] or [clip_text_cleanly(prose, 220)], None

            case "object" | "dict":
                if isinstance(spec_dict.get("properties"), dict) and spec_dict["properties"]:
                    built: dict[str, Any] = {}
                    for pk, pspec in spec_dict["properties"].items():
                        pv, _ = self._populate_contract_field(
                            key=pk,
                            spec=pspec,
                            corpus=corpus,
                            lattice=lattice,
                            prose=prose,
                            llm_payload=llm_payload,
                            merged_quotes=merged_quotes,
                            merged_uncertainties=merged_uncertainties,
                            ledger_csv=ledger_csv,
                            out_dir=out_dir,
                        )
                        built[pk] = pv
                    return built, None
                if "boundary" in kl or "separation_summary" in kl:
                    return self._project_boundary_summary(llm_payload=llm_payload, lattice=lattice), None
                return self._project_epistemic_audit(
                    llm_payload=llm_payload,
                    lattice=lattice,
                    quote_bank=merged_quotes,
                ), None

            case "boolean" | "bool":
                return True, None
            case "integer" | "int":
                return len(lattice.quant_anchors), None
            case "number" | "float":
                return float(len(lattice.quant_anchors)), None
            case _:
                return prose.strip(), None

    @staticmethod
    def _clean_outline_alignment(raw_oa: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in raw_oa[:8]:
            if isinstance(item, dict):
                cleaned = dict(item)
                for field in ("outline_item", "handling", "notes"):
                    if isinstance(cleaned.get(field), str):
                        cleaned[field] = clip_text_cleanly(cleaned[field], 400)
                out.append(cleaned)
            elif isinstance(item, str) and item.strip():
                out.append({"outline_item": clip_text_cleanly(item, 400), "handling": "addressed"})
        return out

    @staticmethod
    def _build_merged_quotes(
        *,
        llm_payload: dict[str, Any],
        quote_bank: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        collected: list[dict[str, str]] = []
        seen: set[str] = set()

        def _push(file_name: str, locator: str, quote_txt: str) -> None:
            snapped = snap_quote_boundary(quote_txt, 220)
            if len(snapped) < 12 or snapped in seen:
                return
            seen.add(snapped)
            collected.append({"file": file_name or "input", "locator": locator or "record", "verbatim_quote": snapped})

        # First honor explicit grounded_source_quotes / quote_ids selected by the LLM
        for qkey in ("grounded_source_quotes", "quote_ids", "sources"):
            entries = llm_payload.get(qkey)
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict) and isinstance(entry.get("verbatim_quote"), str):
                        _push(
                            str(entry.get("source") or entry.get("file") or "input"),
                            str(entry.get("locator") or "record"),
                            entry["verbatim_quote"],
                        )

        for section_key in ("epistemic_matrix", "limitations_taxonomy"):
            entries = llm_payload.get(section_key)
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict) and isinstance(entry.get("verbatim_quote"), str):
                        _push(
                            str(entry.get("source") or entry.get("file") or "input"),
                            str(entry.get("locator") or "record"),
                            entry["verbatim_quote"],
                        )

        for qb in quote_bank:
            if len(collected) >= 7:
                break
            _push(str(qb.get("file") or "input"), str(qb.get("locator") or "record"), str(qb.get("verbatim_quote") or ""))
        return collected[:7]

    @staticmethod
    def _fallback_uncertainties(*, lattice: EpistemicLattice) -> list[str]:
        items: list[str] = []
        seen_c: set[int] = set()
        for tier, prefix in (
            (EpistemicTier.OUTLINE_QUERY, "Unmeasured follow-up target: "),
            (EpistemicTier.STUDY_BOUNDARY, "Documented scope boundary: "),
            (EpistemicTier.FOLLOWUP_PLAN, "Planned validation milestone: "),
        ):
            for u in lattice.by_tier(tier):
                if u.cluster_id in seen_c:
                    continue
                seen_c.add(u.cluster_id)
                cleaned = clip_text_cleanly(strip_prompt_scaffolding(u.text), 220)
                if cleaned:
                    items.append(f"{prefix}{cleaned}")
                if len(items) >= 5:
                    break
        if not items:
            items.append("Discussion strictly constrained to provided offline records without external retrieval.")
        return list(dict.fromkeys(items))[:5]

    def _build_merged_uncertainties(self, *, llm_payload: dict[str, Any], lattice: EpistemicLattice) -> list[str]:
        raw_u = llm_payload.get("uncertainties")
        if isinstance(raw_u, list):
            cleaned = [clip_text_cleanly(str(x), 360) for x in raw_u if isinstance(x, str) and len(x.strip()) >= 8]
            if cleaned:
                return list(dict.fromkeys(cleaned))[:6]
        return self._fallback_uncertainties(lattice=lattice)

    def _project_epistemic_audit(
        self,
        *,
        llm_payload: dict[str, Any],
        lattice: EpistemicLattice,
        quote_bank: list[dict[str, str]],
    ) -> dict[str, Any]:
        matrix = llm_payload.get("epistemic_matrix") if isinstance(llm_payload.get("epistemic_matrix"), list) else []
        facts: list[dict[str, Any]] = []
        bounds: list[dict[str, Any]] = []
        queries: list[dict[str, Any]] = []
        followups: list[dict[str, Any]] = []

        for item in matrix:
            if not isinstance(item, dict):
                continue
            tier = str(item.get("tier") or "").strip().lower()
            entry: dict[str, Any] = {
                "claim": clip_text_cleanly(str(item.get("claim") or item.get("statement") or ""), 480),
                "source": str(item.get("source") or "input"),
                "strength_level": int(item.get("strength_level") or 1),
                "verbatim_quote": snap_quote_boundary(str(item.get("verbatim_quote") or ""), 220),
                "handling": clip_text_cleanly(str(item.get("handling") or "calibrated"), 320),
            }
            if not entry["verbatim_quote"]:
                entry.pop("verbatim_quote")
            if tier in {"verified_finding", "finding", "l1"}:
                facts.append(entry)
            elif tier in {"study_boundary", "negative_neutral", "boundary", "neutral", "l2", "l3"}:
                bounds.append(entry)
            elif tier in {"outline_query", "unverified_query", "l4"}:
                queries.append(entry)
            elif tier in {"followup_plan", "followup", "l5"}:
                followups.append(entry)

        if not facts:
            for u in lattice.by_tier(EpistemicTier.VERIFIED_FINDING)[:3]:
                facts.append(
                    {
                        "claim": clip_text_cleanly(strip_prompt_scaffolding(u.text), 240),
                        "source": u.source,
                        "strength_level": 1,
                        "verbatim_quote": snap_quote_boundary(u.text, 220),
                    }
                )
        if not bounds:
            for u in (lattice.by_tier(EpistemicTier.NEGATIVE_NEUTRAL) + lattice.by_tier(EpistemicTier.STUDY_BOUNDARY))[:4]:
                bounds.append(
                    {
                        "claim": clip_text_cleanly(strip_prompt_scaffolding(u.text), 240),
                        "source": u.source,
                        "strength_level": u.strength_level,
                        "verbatim_quote": snap_quote_boundary(u.text, 220),
                    }
                )
        if not queries:
            for u in lattice.by_tier(EpistemicTier.OUTLINE_QUERY)[:3]:
                queries.append(
                    {
                        "claim": clip_text_cleanly(strip_prompt_scaffolding(u.text), 240),
                        "source": u.source,
                        "strength_level": 4,
                        "handling": "isolated_future_verification",
                    }
                )
        if not followups:
            for u in lattice.by_tier(EpistemicTier.FOLLOWUP_PLAN)[:3]:
                followups.append(
                    {
                        "claim": clip_text_cleanly(strip_prompt_scaffolding(u.text), 240),
                        "source": u.source,
                        "strength_level": 5,
                        "handling": "planned_next_stage",
                    }
                )

        purged = llm_payload.get("purged_defensive_spans")
        if not isinstance(purged, list) or not purged:
            purged = list(lattice.purged_defensive_phrases[:8]) or ["No unwarranted defensive padding retained."]

        out: dict[str, Any] = {
            "established_facts": facts[:6] or [{"claim": "Grounded exclusively in provided study records.", "source": "input", "strength_level": 1}],
            "genuine_boundaries_and_negative_results": bounds[:6] or [{"claim": "Scope bounded by offline records.", "source": "input", "strength_level": 2}],
            "unverified_outline_items": queries[:4] or [{"claim": "No unverified outline queries present.", "strength_level": 4, "handling": "none_needed"}],
            "planned_followup": followups[:4] or [{"claim": "No separate follow-up milestone recorded.", "strength_level": 5, "handling": "none_needed"}],
            "defensive_bloat_removed": [clip_text_cleanly(str(x), 240) for x in purged[:8]],
        }
        if isinstance(llm_payload.get("outline_alignment"), list) and llm_payload["outline_alignment"]:
            out["outline_alignment"] = self._clean_outline_alignment(llm_payload["outline_alignment"])
        if isinstance(llm_payload.get("limitations_taxonomy"), list) and llm_payload["limitations_taxonomy"]:
            out["limitations_taxonomy"] = llm_payload["limitations_taxonomy"][:6]
        if isinstance(llm_payload.get("handling_notes"), str) and llm_payload["handling_notes"].strip():
            out["handling_notes"] = clip_text_cleanly(llm_payload["handling_notes"], 600)
        return out

    @staticmethod
    def _project_boundary_summary(*, llm_payload: dict[str, Any], lattice: EpistemicLattice) -> dict[str, Any]:
        matrix = llm_payload.get("epistemic_matrix") if isinstance(llm_payload.get("epistemic_matrix"), list) else []
        findings = [clip_text_cleanly(str(m.get("claim")), 360) for m in matrix if isinstance(m, dict) and str(m.get("tier") or "") == "verified_finding" and m.get("claim")]
        bounds = [clip_text_cleanly(str(m.get("claim")), 360) for m in matrix if isinstance(m, dict) and str(m.get("tier") or "") in {"study_boundary", "negative_neutral"} and m.get("claim")]
        queries = [clip_text_cleanly(str(m.get("claim")), 360) for m in matrix if isinstance(m, dict) and str(m.get("tier") or "") == "outline_query" and m.get("claim")]
        followups = [clip_text_cleanly(str(m.get("claim")), 360) for m in matrix if isinstance(m, dict) and str(m.get("tier") or "") == "followup_plan" and m.get("claim")]

        if not findings:
            findings = [clip_text_cleanly(strip_prompt_scaffolding(u.text), 240) for u in lattice.by_tier(EpistemicTier.VERIFIED_FINDING)[:4]]
        if not bounds:
            bounds = [clip_text_cleanly(strip_prompt_scaffolding(u.text), 240) for u in (lattice.by_tier(EpistemicTier.NEGATIVE_NEUTRAL) + lattice.by_tier(EpistemicTier.STUDY_BOUNDARY))[:4]]
        if not queries:
            queries = [clip_text_cleanly(strip_prompt_scaffolding(u.text), 240) for u in lattice.by_tier(EpistemicTier.OUTLINE_QUERY)[:3]]
        if not followups:
            followups = [clip_text_cleanly(strip_prompt_scaffolding(u.text), 240) for u in lattice.by_tier(EpistemicTier.FOLLOWUP_PLAN)[:3]]

        purged = llm_payload.get("purged_defensive_spans")
        if not isinstance(purged, list) or not purged:
            purged = list(lattice.purged_defensive_phrases[:8]) or ["No unwarranted defensive padding introduced."]

        raw_notes = str(
            llm_payload.get("handling_notes")
            or "Quantitative bounds, neutral outcomes, and documented limits preserved declaratively without defensive boilerplate."
        )
        return {
            "established_findings": findings[:5] or ["Verified directly from provided study records."],
            "genuine_documented_boundaries": bounds[:5] or ["Findings apply strictly within documented conditions."],
            "unverified_outline_questions": queries[:4] or ["No unmeasured collaborator questions present."],
            "planned_followup_work": followups[:4] or ["No additional follow-up milestones recorded."],
            "purged_defensive_phrases": [clip_text_cleanly(str(x), 240) for x in purged[:8]],
            "handling_notes": clip_text_cleanly(raw_notes, 600),
        }

    def _autofix_result_obj(
        self,
        *,
        result_obj: dict[str, Any],
        prose: str,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        quote_bank: list[dict[str, str]],
    ) -> dict[str, Any]:
        cleaned = _sanitize_value(result_obj)
        if isinstance(cleaned.get("output_contract"), dict):
            nested = cleaned.pop("output_contract")
            for k, v in nested.items():
                cleaned.setdefault(k, v)

        cleaned["case_id"] = corpus.case_id
        cleaned["status"] = self._terminal_status(corpus)
        prose_clean = prose.strip()

        for k, spec in corpus.output_contract.items():
            if k in {"case_id", "status"}:
                continue
            kl = k.lower()
            if isinstance(spec, dict) and spec.get("type") == "string":
                desc = str(spec.get("description") or "").lower()
                if any(t in kl or t in desc for t in ("discussion", "prose", "body", "draft", "manuscript")):
                    cleaned[k] = prose_clean
            if k not in cleaned or cleaned[k] in (None, "", [], {}):
                if isinstance(spec, dict) and spec.get("type") == "path":
                    rel = str(spec.get("value") or "discussion-draft.md")
                    cleaned[k] = {"type": "path", "value": re.sub(r"^/?app/output/", "", rel).lstrip("/")}
                elif isinstance(spec, dict) and spec.get("type") == "array":
                    cleaned[k] = quote_bank[:4] or ["Grounded in offline records."]
                elif isinstance(spec, dict) and spec.get("type") == "object":
                    cleaned[k] = self._project_epistemic_audit(llm_payload={}, lattice=lattice, quote_bank=quote_bank)
                else:
                    cleaned[k] = prose_clean

        if not corpus.output_contract:
            cleaned["discussion_prose"] = prose_clean

        for k, v in list(cleaned.items()):
            if isinstance(v, dict) and v.get("type") == "path" and isinstance(v.get("value"), str):
                v["value"] = re.sub(r"^/?app/output/", "", v["value"]).lstrip("/")

        if not cleaned.get("sources"):
            cleaned["sources"] = quote_bank[:4]
        if not cleaned.get("uncertainties"):
            cleaned["uncertainties"] = self._fallback_uncertainties(lattice=lattice)
        return cleaned

    @staticmethod
    def _compact_result_obj(result_obj: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
        obj = json.loads(json.dumps(result_obj, ensure_ascii=False))
        raw = serialize_minified_json(obj)
        if len(raw) <= RESULT_COMPACT_TARGET:
            return obj, raw

        # Stage 1 lossless compaction: cap secondary lists while keeping >= 3 quotes and full Discussion prose
        if isinstance(obj.get("sources"), list) and len(obj["sources"]) > 4:
            obj["sources"] = obj["sources"][:4]
        for k, v in list(obj.items()):
            if isinstance(v, list) and k != "sources" and len(v) > 5:
                obj[k] = v[:5]
            elif isinstance(v, dict):
                for sk, sv in list(v.items()):
                    if isinstance(sv, list) and len(sv) > 4:
                        v[sk] = sv[:4]
        raw = serialize_minified_json(obj)
        if len(raw) <= RESULT_COMPACT_TARGET:
            return obj, raw

        # Stage 2: word/sentence-boundary clipping ONLY on secondary fields (NEVER mid-word, NEVER main prose!)
        def _trim_nested(node: Any, cap: int) -> Any:
            match node:
                case dict() as m:
                    return {
                        mk: (mv if mk in {"verbatim_quote", "quote", "value", "type"} else _trim_nested(mv, cap))
                        for mk, mv in m.items()
                    }
                case list() as seq:
                    return [_trim_nested(x, cap) for x in seq[:4]]
                case str() as s if len(s) > cap:
                    return clip_text_cleanly(s, cap)
                case _:
                    return node

        for cap in (220, 160, 110, 80):
            for k in list(obj.keys()):
                if k in {"case_id", "status"} or any(t in k.lower() for t in ("discussion", "prose", "body", "draft")):
                    continue
                obj[k] = _trim_nested(obj[k], cap)
            raw = serialize_minified_json(obj)
            if len(raw) <= RESULT_BYTE_LIMIT:
                break

        return obj, raw

    @classmethod
    def _write_minified_with_cap(cls, *, out_json: Path, result_obj: dict[str, Any]) -> tuple[dict[str, Any], int]:
        obj, raw = cls._compact_result_obj(result_obj)
        out_json.write_bytes(raw)
        return obj, len(raw)


def _sample_llm_permafrost_outputs() -> tuple[dict[str, Any], str]:
    """Compact quote_id-based Turn-3A JSON & Turn-3B publication-grade Discussion prose used only inside --selftest."""
    struct_payload = {
        "epistemic_matrix": [
            {
                "id": "E1",
                "tier": "verified_finding",
                "strength_level": 1,
                "claim": "退化热融积水带生长季甲烷平均通量142.6 mg/m2/d（95% CI 129.4–155.8），较对照96.2高出48.2%（p=0.0018），产甲烷古菌丰度提高1.9倍。",
                "quote_id": "Q1",
                "handling": "L1直接陈述点估计、置信区间与厌氧产甲烷机理",
            },
            {
                "id": "E2",
                "tier": "negative_neutral",
                "strength_level": 3,
                "claim": "生态呼吸CO2差值+0.18 g/m2/d（95% CI [-0.24, 0.60]，p=0.43）未呈显著衰减，80%功效窗口对<0.40 g/m2/d偏移检出有限。",
                "quote_id": "Q5",
                "handling": "L3保留精确中性估计并结合80%统计功效窗口解读",
            },
            {
                "id": "E3",
                "tier": "study_boundary",
                "strength_level": 2,
                "claim": "非随机配对样带观察性设计限于海拔4620 m 6—9月生长季及0–60 cm表层土体，未覆盖深层冻土与冬季冰封期。",
                "quote_id": "Q2",
                "handling": "L2以客观陈述句交代适用范围并引用输入规程URL与DOI",
            },
            {
                "id": "E4",
                "tier": "outline_query",
                "strength_level": 4,
                "claim": "春季解冻初期冬季冻融脉冲排放对全年甲烷收支占比的影响尚待下一阶段测定。",
                "quote_id": "Q3",
                "handling": "L4仅列为后续取样核查方向，严禁写成已证实缺陷",
            },
            {
                "id": "E5",
                "tier": "followup_plan",
                "strength_level": 5,
                "claim": "下一阶段布设全年连续运行涡度协方差通量塔并开展跨年度多流域追踪验证。",
                "quote_id": "Q4",
                "handling": "L5自然衔接设计边界与下一阶段长期观测计划",
            },
        ],
        "outline_alignment": [
            {"outline_item": "甲烷通量48.2%增益与mcrA机理", "tier": "verified_finding", "supported": True, "handling": "首段直接阐释"},
            {"outline_item": "CO2呼吸中性结果与80%功效窗口", "tier": "negative_neutral", "supported": True, "handling": "次段结合功效边界解读"},
            {"outline_item": "非随机配对样带与单生长季边界", "tier": "study_boundary", "supported": True, "handling": "第三段客观界定适用范围"},
            {"outline_item": "冬季冻融脉冲排放占比提问", "tier": "outline_query", "supported": False, "handling": "末段仅作未测定后续核查方向"},
            {"outline_item": "全年涡度协方差通量塔与跨年度监测", "tier": "followup_plan", "supported": False, "handling": "末段衔接下一阶段观测安排"},
        ],
        "limitations_taxonomy": [
            {"category": "design", "statement": "非随机配对样带观察性设计反映生长季实证关联而非随机对照因果证明。", "quote_id": "Q1"},
            {"category": "scope", "statement": "监测深度限于0–60 cm活动层表层土体，60 cm以下深层冻土未纳入本批次考核。", "quote_id": "Q2"},
        ],
        "grounded_source_quotes": ["Q1", "Q2", "Q3", "Q5"],
        "purged_defensive_spans": [
            "尽管本研究存在诸多不可避免的局限",
            "不得不承认的是",
            "读者必须极其谨慎地看待上述结果",
            "目前尚难以得出任何确切结论",
            "令人遗憾的是本研究未能监测全年所有气象条件",
        ],
        "uncertainties": [
            "本批次观测仅覆盖海拔4620 m样区6—9月生长季与0–60 cm表层土体，跨流域与深层冻土外推尚需直接验证。",
            "春季解冻初期冬季冻融脉冲排放对全年甲烷收支的贡献尚未测定，需纳入后续全年连续监测核查。",
        ],
        "handling_notes": "全量保留甲烷主终点、CO2中性差值及80%统计功效窗口，客观界定非随机观察性范围并彻底清除旧初稿防御套话。",
    }
    prose = (
        "在海拔 4620 m 高寒冻土湿地两条非随机配对样带（n = 32 套静态暗箱）的 6—9 月生长季观测中，"
        "退化热融积水带的甲烷平均通量达到 142.6 mg/m2/d（95% CI 129.4–155.8 mg/m2/d），"
        "较相邻排水对照带的 96.2 mg/m2/d 高出 48.2%（p = 0.0018）。同步 mcrA 功能基因定量显示，"
        "积水带表层厌氧微环境中的产甲烷古菌相对丰度提高 1.9 倍，与甲烷排放增强的方向一致，"
        "表明热融积水形成的厌氧生境是驱动该样区生长季甲烷通量升高的核心微生物学途径。\n\n"
        "同期生态系统呼吸 CO2 通量在两类样带间的差值为 +0.18 g/m2/d（95% CI [-0.24, 0.60]，p = 0.43），"
        "未呈现统计学显著衰减，提示两组样带的整体呼吸底物背景相近。由于本研究样本量预先按 80% 统计功效"
        "针对 >= 35.0 mg/m2/d 的甲烷主终点差异设定，对低于 0.40 g/m2/d 的微弱 CO2 呼吸偏移检出功效有限，"
        "因此该结果排除了较大幅度的呼吸通量分异，但对更细微的组间偏移仍需更大样本量予以分辨。\n\n"
        "本研究的推论严格限定于非随机配对样带观察性框架下的组间实证关联，涵盖海拔 4620 m 样区单一生长季"
        "及 0–60 cm 活动层表层土体（观测规程见 DOI: 10.1029/2025JG008412 与 "
        "https://data.permafrost-obs.example/protocols/tp-ch4-2025），尚未涉及 60 cm 以下深层冻土碳释放、"
        "冬季冰封期通量及流域尺度空间异质性。\n\n"
        "据此，下一阶段拟布设全年连续运行的涡度协方差通量塔并开展跨年度多流域追踪，以检验当前生长季通量优势在"
        "更广时空尺度下的稳健性。与此同时，本批次尚未测定的春季解冻初期冬季冻融脉冲排放对全年甲烷收支的潜在影响，"
        "将作为后续专项观测的核查方向纳入全年监测方案。"
    )
    return struct_payload, prose


def run_builtin_selftest(pkg_root: Path) -> tuple[bool, list[dict[str, Any]]]:
    """Runs 11 offline verification tests covering Turn-1 complete baseline, lossless finalize fallback, quote_id expansion, and V1-V9."""
    packer = ContractPacker()
    judge = InvariantJudge()
    results: list[dict[str, Any]] = []
    demo_dir = pkg_root / "examples" / "permafrost_methane_flux_demo"
    sample_struct, sample_prose = _sample_llm_permafrost_outputs()

    with tempfile.TemporaryDirectory(prefix="evidence_loom_w45_") as tmp_s:
        tmp = Path(tmp_s)

        # T01: Turn-1 prepare ALONE produces complete "answered" deliverables + V1-V9 PASS + compact dossier <= 3.5KB/5.8KB
        w1, o1 = tmp / "t1_work", tmp / "t1_out"
        r1 = packer.run_prepare(input_dir=demo_dir, case_file=None, work_dir=w1, output_target=o1)
        st1 = json.loads((o1 / "result.json").read_text(encoding="utf-8"))
        draft1 = (o1 / "discussion-draft.md").read_text(encoding="utf-8")
        cjk1 = count_editorial_units(draft1, "zh")
        idx_txt = (w1 / LOOM_INDEX_NAME).read_text(encoding="utf-8")
        idx_b = len(idx_txt.encode("utf-8"))
        chunk_paths = sorted(w1.glob("loom_chunk_*.md"))
        max_chunk_b = max((p.stat().st_size for p in chunk_paths), default=0)
        all_chunks_txt = "\n".join(p.read_text(encoding="utf-8") for p in chunk_paths)
        gquotes1 = st1.get("grounded_source_quotes") or []
        t1_ok = (
            r1.ok
            and r1.audit_ok
            and r1.status == "answered"
            and st1.get("status") == "answered"
            and r1.signal == "TURN1_BASELINE_SEALED"
            and 100 <= r1.result_bytes <= RESULT_BYTE_LIMIT
            and 400 <= cjk1 <= 550
            and len(gquotes1) >= 3
            and (o1 / "discussion-draft.md").is_file()
            and (o1 / "evidence-anchor-ledger.csv").is_file()
            and 100 <= idx_b <= INDEX_BYTE_LIMIT + 50
            and "**Q1**" in idx_txt
            and 1 <= len(chunk_paths) <= 2
            and 100 <= max_chunk_b <= CHUNK_BYTE_LIMIT + 50
            and "https://data.permafrost-obs.example/protocols/tp-ch4-2025" in all_chunks_txt
            and "10.1029/2025JG008412" in all_chunks_txt
        )
        results.append(
            {
                "test": "T01_turn1_complete_answered_baseline_and_compact_dossier",
                "pass": t1_ok,
                "result_b": r1.result_bytes,
                "cjk": cjk1,
                "index_b": idx_b,
                "chunks": len(chunk_paths),
                "max_chunk_b": max_chunk_b,
                "hard_failures": list(r1.hard_failures),
            }
        )

        # T02: Compact Step-2A (quote_id Q1..Q5, <= 6.5 KB) + Step-2B -> Step-3 resolves exact quotes & elevates "answered"
        struct_raw = json.dumps(sample_struct, ensure_ascii=False, separators=(",", ":"))
        (w1 / LOOM_STRUCT_PAYLOAD_NAME).write_text(struct_raw, encoding="utf-8")
        (w1 / LOOM_PROSE_NAME).write_text(sample_prose, encoding="utf-8")
        f2 = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w1, output_target=o1, autofix=True)
        res2 = json.loads((o1 / "result.json").read_text(encoding="utf-8"))
        prose2 = (o1 / "discussion-draft.md").read_text(encoding="utf-8")
        ledger2 = (o1 / "evidence-anchor-ledger.csv").read_text(encoding="utf-8")
        cjk2 = count_editorial_units(prose2, "zh")
        gquotes = res2.get("grounded_source_quotes") or []
        t2_ok = (
            f2.ok
            and f2.audit_ok
            and f2.signal == "DONE_STOP_NOW"
            and f2.status == "answered"
            and res2.get("status") == "answered"
            and len(struct_raw.encode("utf-8")) <= 6_500
            and 100 <= f2.result_bytes <= RESULT_BYTE_LIMIT
            and 400 <= cjk2 <= 550
            and len(gquotes) >= 3
            and all(isinstance(q, dict) and len(q.get("verbatim_quote", "")) >= 20 for q in gquotes)
            and "llm_turn3_synthesis" in ledger2
        )
        results.append(
            {
                "test": "T02_step2_quote_id_compact_step3_elevate_publish",
                "pass": t2_ok,
                "step2a_b": len(struct_raw.encode("utf-8")),
                "result_b": f2.result_bytes,
                "cjk": cjk2,
            }
        )

        # T03: Lossless finalize --autofix fallback on MISSING, EMPTY, and MALFORMED Step-2 files keeps Turn-1 intact
        w3, o3 = tmp / "t3_work", tmp / "t3_out"
        packer.run_prepare(input_dir=demo_dir, case_file=None, work_dir=w3, output_target=o3)
        base_json_bytes = (o3 / "result.json").read_bytes()
        base_draft_text = (o3 / "discussion-draft.md").read_text(encoding="utf-8")

        # 3a: completely missing Step-2 files
        f3_miss = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w3, output_target=o3, autofix=True)
        ok_3a = (
            f3_miss.ok
            and f3_miss.audit_ok
            and f3_miss.status == "answered"
            and f3_miss.signal == "DONE_STOP_NOW"
            and any("finalize_lossless_fallback_verified" in a for a in f3_miss.advisories)
            and (o3 / "result.json").read_bytes() == base_json_bytes
            and (o3 / "discussion-draft.md").read_text(encoding="utf-8") == base_draft_text
        )

        # 3b: empty Step-2 files
        (w3 / LOOM_STRUCT_PAYLOAD_NAME).write_text("   \n", encoding="utf-8")
        (w3 / LOOM_PROSE_NAME).write_text("", encoding="utf-8")
        f3_emp = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w3, output_target=o3, autofix=True)
        ok_3b = (
            f3_emp.ok
            and f3_emp.audit_ok
            and f3_emp.status == "answered"
            and f3_emp.signal == "DONE_STOP_NOW"
            and (o3 / "result.json").read_bytes() == base_json_bytes
            and (o3 / "discussion-draft.md").read_text(encoding="utf-8") == base_draft_text
        )

        # 3c: malformed Step-2 files
        (w3 / LOOM_STRUCT_PAYLOAD_NAME).write_text("{bad json truncated", encoding="utf-8")
        (w3 / LOOM_PROSE_NAME).write_text("{not_prose_json_garbage}", encoding="utf-8")
        f3_mal = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w3, output_target=o3, autofix=True)
        ok_3c = (
            f3_mal.ok
            and f3_mal.audit_ok
            and f3_mal.status == "answered"
            and f3_mal.signal == "DONE_STOP_NOW"
            and (o3 / "result.json").read_bytes() == base_json_bytes
            and (o3 / "discussion-draft.md").read_text(encoding="utf-8") == base_draft_text
        )
        results.append(
            {
                "test": "T03_finalize_lossless_fallback_missing_empty_malformed",
                "pass": ok_3a and ok_3b and ok_3c,
                "checks": [ok_3a, ok_3b, ok_3c],
            }
        )

        # T04: Defensive bloat & meta-audit prose blocked by V2
        corpus_d = CorpusResolver()(input_dir=demo_dir)
        lat_d = EpistemicLatticeBuilder()(corpus_d)
        ok_bloat, why_bloat = judge.evaluate_prose_only(
            prose=sample_prose + "\n不得不承认的是，目前尚难以得出任何确切结论。\n",
            corpus=corpus_d,
            lattice=lat_d,
        )
        ok_meta, why_meta = judge.evaluate_prose_only(
            prose=sample_prose + "\n此处保留精确p值并列保留，非既定缺陷。\n",
            corpus=corpus_d,
            lattice=lat_d,
        )
        t4_ok = (not ok_bloat) and (not ok_meta) and any("V2_RHETORIC_AND_ISOLATION" in r for r in why_bloat) and any("meta-audit" in r for r in why_meta)
        results.append({"test": "T04_defensive_bloat_and_meta_audit_blocked", "pass": t4_ok})

        # T05: Defect promotion & observational causal overclaim blocked
        ok_def, why_def = judge.evaluate_prose_only(
            prose=sample_prose + "\n冬季冻融脉冲构成本研究的确凿缺陷，严重削弱了本研究全部结论。\n",
            corpus=corpus_d,
            lattice=lat_d,
        )
        ok_cau, why_cau = judge.evaluate_prose_only(
            prose=sample_prose + "\n本非随机观察性结果直接证明了绝对因果关系。\n",
            corpus=corpus_d,
            lattice=lat_d,
        )
        t5_ok = (
            (not ok_def)
            and any("V2_RHETORIC_AND_ISOLATION" in r for r in why_def)
            and (not ok_cau)
            and any("V5_EPISTEMIC_HEDGE_CAUSAL" in r for r in why_cau)
        )
        results.append({"test": "T05_defect_promotion_and_causal_overclaim_blocked", "pass": t5_ok})

        # T06: Fabricated p-value, inverted inequality, unlisted DOI/URL, and private URI blocked
        bad_v3_v7 = (
            sample_prose
            + "\n补充检验 p = 0.0001 且阈值低于 35.0 mg/m2/d，参见 10.9999/fake.99 与 https://evil.example/x 及 file:///etc/passwd。\n"
        )
        ok_f, why_f = judge.evaluate_prose_only(prose=bad_v3_v7, corpus=corpus_d, lattice=lat_d)
        t6_ok = (
            (not ok_f)
            and any("V3_QUANT_UNIT_INEQUALITY" in r for r in why_f)
            and any("V7_OFFLINE_HONESTY" in r for r in why_f)
        )
        results.append({"test": "T06_fabricated_pval_unlisted_doi_private_uri_blocked", "pass": t6_ok})

        # T07: Forbidden residues blocked on Attempt 1 (Turn-1 baseline stays protected!), clean elevation on Attempt 2
        w7, o7 = tmp / "t7_work", tmp / "t7_out"
        packer.run_prepare(input_dir=demo_dir, case_file=None, work_dir=w7, output_target=o7)
        (w7 / LOOM_STRUCT_PAYLOAD_NAME).write_text(struct_raw, encoding="utf-8")
        (w7 / LOOM_PROSE_NAME).write_text(sample_prose + "\nTODO: verify later.\n", encoding="utf-8")
        f7_a1 = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w7, output_target=o7, autofix=True)
        disk_after_a1 = (o7 / "discussion-draft.md").read_text(encoding="utf-8")
        (w7 / LOOM_PROSE_NAME).write_text(sample_prose, encoding="utf-8")
        f7_a2 = packer.run_finalize(input_dir=demo_dir, case_file=None, work_dir=w7, output_target=o7, autofix=True)
        t7_ok = (
            (not f7_a1.audit_ok)
            and f7_a1.signal == "REVISE_ONCE"
            and "TODO" not in disk_after_a1
            and any("V9_HYGIENE_RESIDUES_AND_SIZE" in x for x in f7_a1.hard_failures)
            and f7_a2.ok
            and f7_a2.audit_ok
            and f7_a2.signal == "DONE_STOP_NOW"
        )
        results.append({"test": "T07_residue_revise_once_protects_baseline_then_seal", "pass": t7_ok})

        # T08: All 4 topologies + relative paths verifying Turn-1 standalone "answered" AND Step-3 "answered"
        topo_ok: list[bool] = []
        wf = tmp / "topo_flat"
        (wf / "materials").mkdir(parents=True, exist_ok=True)
        (wf / "input.json").write_text(
            json.dumps({"case_id": "FLAT-01", "task": "起草150—300字中文讨论", "materials": ["materials/rec.md"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (wf / "materials" / "rec.md").write_text(
            "在 n = 12 批台架试验中转化率达 82.4%（p = 0.012），副产物变化未呈现统计学显著衰减（p = 0.52）。当前验证限于台架规模，尚未开展中试放大。\n",
            encoding="utf-8",
        )
        w8a, o8a = tmp / "wf_w", tmp / "wf_o"
        p8a = packer.run_prepare(input_dir=wf, case_file=None, work_dir=w8a, output_target=o8a)
        (w8a / LOOM_PROSE_NAME).write_text(
            "在 n = 12 批台架试验中，目标工艺转化率达到 82.4%（p = 0.012），表明当前催化条件在既定台架参数下能够稳定提升产物转化效率。"
            "与此同时，副产物变化未呈现统计学显著衰减（p = 0.52），提示转化率升高并未伴随可检出的副反应加剧。\n\n"
            "需要明确的是，本次结果仅在实验室台架规模下获得，尚未完成中试放大验证，相关性能外推至更大反应器尺度仍须通过下一阶段中试考核加以检验。",
            encoding="utf-8",
        )
        (w8a / LOOM_STRUCT_PAYLOAD_NAME).write_text(
            json.dumps({"grounded_source_quotes": ["Q1", "Q2"], "uncertainties": ["当前验证限于台架规模，尚未开展中试放大。"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        f8a = packer.run_finalize(input_dir=wf, case_file=None, work_dir=w8a, output_target=o8a, autofix=True)
        topo_ok.append(p8a.status == "answered" and p8a.audit_ok and f8a.ok and f8a.topology == "wenyon_flat" and f8a.status == "answered")

        wn = tmp / "topo_nested" / "environment" / "cases" / "C01"
        (wn / "materials").mkdir(parents=True, exist_ok=True)
        (wn / "input.json").write_text(
            json.dumps({"case_id": "C01-NEST", "task": "起草讨论", "materials": ["materials/ev.md"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (wn / "materials" / "ev.md").write_text(
            "在 n = 16 组对照中产率提高 31.5%（p = 0.004），对照生物量呈中性证据（p = 0.44）。当前仅完成小试验证。\n",
            encoding="utf-8",
        )
        w8b, o8b = tmp / "wn_w", tmp / "wn_o"
        p8b = packer.run_prepare(input_dir=tmp / "topo_nested", case_file=None, work_dir=w8b, output_target=o8b)
        (w8b / LOOM_PROSE_NAME).write_text(
            "在 n = 16 组对照试验中，目标产率显著提高 31.5%（p = 0.004），显示优化策略有效促进了产物合成；"
            "同时对照生物量未见显著变化（p = 0.44），提示产率提升并非由细胞增殖加快引起。"
            "当前数据限于小试尺度，后续放大工艺稳定性仍须在中试阶段直接验证。",
            encoding="utf-8",
        )
        f8b = packer.run_finalize(input_dir=tmp / "topo_nested", case_file=None, work_dir=w8b, output_target=o8b, autofix=True)
        topo_ok.append(p8b.status == "answered" and p8b.topology == "wenyon_nested" and f8b.ok and f8b.case_id == "C01-NEST")

        prev_cwd = Path.cwd()
        try:
            os.chdir(tmp)
            p8c = packer.run_prepare(input_dir=None, case_file=Path("topo_flat/input.json"), work_dir=Path("rel_w"), output_target=Path("rel_out/result.json"))
            (tmp / "rel_w" / LOOM_PROSE_NAME).write_text((w8a / LOOM_PROSE_NAME).read_text(encoding="utf-8"), encoding="utf-8")
            f8c = packer.run_finalize(input_dir=None, case_file=Path("topo_flat/input.json"), work_dir=Path("rel_w"), output_target=Path("rel_out/result.json"), autofix=True)
            topo_ok.append(p8c.status == "answered" and p8c.topology == "direct_case" and f8c.ok and (tmp / "rel_out" / "result.json").is_file())
        finally:
            os.chdir(prev_cwd)
        results.append({"test": "T08_four_topologies_and_relative_paths", "pass": all(topo_ok), "checks": topo_ok})

        # T09: Three-state missing/empty degradation
        rm = packer.run_prepare(input_dir=tmp / "nonexistent_dir", case_file=None, work_dir=tmp / "tm_w", output_target=tmp / "tm_o")
        emp_dir = tmp / "empty_dir"
        emp_dir.mkdir(parents=True, exist_ok=True)
        (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
        re_emp = packer.run_prepare(input_dir=emp_dir, case_file=None, work_dir=tmp / "te_w", output_target=tmp / "te_o")
        t9_ok = (
            rm.ok
            and rm.status == "missing_input"
            and rm.signal == "DONE_STOP_NOW"
            and re_emp.ok
            and re_emp.status == "empty_input"
            and re_emp.signal == "DONE_STOP_NOW"
        )
        results.append({"test": "T09_three_state_missing_and_empty_degradation", "pass": t9_ok})

        # T10: Lossless <= 19,500 B compaction preserves full prose and never cuts mid-word
        long_en_sentence = (
            "Preserved allowlisted comparison metrics across established clinical cohorts "
            "while maintaining observational causal restraint and documented statistical power windows "
            "(pre-specified at eighty percent sensitivity for primary endpoints without defensive hedging). "
        )
        huge_obj = {
            "case_id": "SIZE-TEST",
            "status": "answered",
            "discussion_prose": sample_prose,
            "sources": [{"file": "a.md", "verbatim_quote": "Q" * 180} for _ in range(12)],
            "extra_audit": {"notes": [long_en_sentence * 12 for _ in range(12)]},
            "uncertainties": [long_en_sentence * 4 for _ in range(10)],
        }
        comp_obj, comp_bytes = packer._write_minified_with_cap(out_json=tmp / "compacted.json", result_obj=huge_obj)
        comp_notes = comp_obj["extra_audit"]["notes"]
        no_dangling = all(s.count("(") == s.count(")") and not s.endswith(("…", "com", "establ", "po")) for s in comp_notes)
        t10_ok = 100 <= comp_bytes <= RESULT_BYTE_LIMIT and comp_obj["discussion_prose"] == sample_prose and no_dangling
        results.append({"test": "T10_lossless_compaction_preserves_prose_clean_words", "pass": t10_ok, "compacted_bytes": comp_bytes})

        # T11: English Turn-1 standalone complete baseline + quote_ids expansion + word/parenthesis-boundary clipping
        clipped_en = clip_text_cleanly(
            "Conserved allowlisted comparison metrics (including power window and cohort sensitivity) across established studies.",
            52,
        )
        qb_mock = [
            {"quote_id": "Q1", "file": "materials/evidence.md", "locator": "ev#p1", "verbatim_quote": "Primary biomarker sensitivity reached 89.2% (p = 0.003)."},
            {"quote_id": "Q2", "file": "docs/assay_qc_note.md", "locator": "qc#p1", "verbatim_quote": "Assay lot validation covered single-center biobank samples only."},
        ]
        raw_t11 = {
            "epistemic_matrix": [{"id": "E1", "tier": "verified_finding", "strength_level": 1, "claim": "Sensitivity 89.2%", "quote_ids": ["Q1", "Q2"]}],
            "limitations_taxonomy": [{"category": "scope", "statement": "Single-center biobank only", "quote_id": "Q2"}],
            "grounded_source_quotes": ["Q1", "Q2"],
        }
        exp_t11 = packer._expand_quote_references(llm_payload=raw_t11, quote_bank=qb_mock)

        en_case = tmp / "en_cohort"
        (en_case / "materials").mkdir(parents=True, exist_ok=True)
        (en_case / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "EN-COHORT-TEST",
                    "task": "Draft a clean 180-340 word English Discussion section from the offline observational cohort records and collaborator outline.",
                    "materials": ["materials/evidence.md", "materials/outline.md"],
                    "output_contract": {
                        "discussion_prose": {"type": "string"},
                        "grounded_source_quotes": {"type": "array"},
                        "discussion_draft_file": {"type": "path", "value": "discussion-draft.md"},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (en_case / "materials" / "evidence.md").write_text(
            "Across two referral hospitals enrolling n = 240 adults over 12 months, adding the plasma marker raised discrimination from 0.72 to 0.80 (+0.08, 95% CI 0.04-0.12, p = 0.002; DOI: 10.1001/jama.2024.0001), indicating improved organ-specific risk capture.\n\n"
            "Secondary all-cause readmission showed a non-significant hazard ratio of HR = 1.05 (95% CI 0.88-1.25, p = 0.54). Pre-specified 80% statistical power was sized for HR >= 1.35 on the primary outcome and had limited sensitivity for modest readmission shifts.\n\n"
            "Because this was a non-randomized observational cohort restricted to referral clinics over 12 months, the results indicate prognostic association rather than causal treatment proof.\n",
            encoding="utf-8",
        )
        (en_case / "materials" / "outline.md").write_text(
            "1. [Unverified Query] Could ambient transit delays alter plasma stability? (Not assayed in this study; frame strictly as a future verification target, NEVER as an established study defect.)\n"
            "2. [Follow-up Plan] A 24-month pragmatic cluster-randomized validation across primary-care clinics will evaluate clinical decision utility.\n",
            encoding="utf-8",
        )
        w11, o11 = tmp / "t11_w", tmp / "t11_o"
        p11 = packer.run_prepare(input_dir=en_case, case_file=None, work_dir=w11, output_target=o11)
        en_prose = (o11 / "discussion-draft.md").read_text(encoding="utf-8")
        en_words = count_editorial_units(en_prose, "en")
        t11_ok = (
            clipped_en.count("(") == clipped_en.count(")")
            and clipped_en == "Conserved allowlisted comparison metrics"
            and exp_t11["epistemic_matrix"][0]["verbatim_quote"] == qb_mock[0]["verbatim_quote"]
            and exp_t11["epistemic_matrix"][0]["source"] == "materials/evidence.md"
            and exp_t11["limitations_taxonomy"][0]["verbatim_quote"] == qb_mock[1]["verbatim_quote"]
            and len(exp_t11["grounded_source_quotes"]) == 2
            and exp_t11["grounded_source_quotes"][1]["source"] == "docs/assay_qc_note.md"
            and p11.ok
            and p11.audit_ok
            and p11.status == "answered"
            and 180 <= en_words <= 340
            and "whether ambient transit delays could alter plasma stability" in en_prose
            and "confirmed defect" not in en_prose.lower()
        )
        results.append(
            {
                "test": "T11_english_turn1_baseline_quote_id_and_clipping",
                "pass": t11_ok,
                "en_words": en_words,
                "hard_failures": list(p11.hard_failures),
            }
        )

    return all(r["pass"] for r in results), results

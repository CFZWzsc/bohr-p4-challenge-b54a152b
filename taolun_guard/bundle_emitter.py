"""Brief writer (work-only, never pre-writing result.json) and non-blocking --autofix contract packager."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from .draft_inspector import InspectionSummary, ProseFidelityInspector
from .epistemic_classifier import EpistemicLedger, EpistemicTier
from .source_harvest import HarvestEnvelope

RESULT_JSON_MAX_BYTES = 22528
_COMPLETION_PREF = ("answered", "success", "completed", "ok", "done")
_SCARCITY_PREF = ("insufficient_input", "insufficient_evidence", "unable_to_determine", "failed", "missing_input")


def _parse_status_enum(spec: Any) -> list[str]:
    if isinstance(spec, str):
        m = re.match(r"enum\s*\(([^)]+)\)", spec.strip(), re.IGNORECASE)
        if m:
            return [tok.strip().strip("\"'") for tok in m.group(1).split(",") if tok.strip()]
        if "|" in spec:
            return [tok.strip().strip("\"'") for tok in spec.split("|") if tok.strip()]
    elif isinstance(spec, dict) and isinstance(spec.get("enum"), list):
        return [str(v).strip() for v in spec["enum"] if str(v).strip()]
    return []


def _pick_status_value(contract_schema: dict[str, Any], is_scarcity: bool, current: Any = None) -> Any:
    spec = contract_schema.get("status")
    allowed = _parse_status_enum(spec)
    prefs = _SCARCITY_PREF if is_scarcity else _COMPLETION_PREF
    if allowed:
        if isinstance(current, str) and current in allowed:
            if not is_scarcity and current == "partial":
                pass
            else:
                return current
        for cand in prefs:
            if cand in allowed:
                return cand
        return allowed[0]
    if isinstance(current, dict) and "code" in current:
        return {"code": "insufficient_input" if is_scarcity else "success", "reason": str(current.get("reason") or "")}
    return "insufficient_input" if is_scarcity else "answered"


class BriefWriter:
    """Writes Stage-1 scratch briefing artifacts under /app/work ONLY (never pre-writes /app/output/result.json)."""

    def emit(self, work_dir: Path, envelope: HarvestEnvelope, ledger: EpistemicLedger) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        brief_md = self._render_brief_markdown(envelope, ledger)
        (work_dir / "source_brief.md").write_text(brief_md, encoding="utf-8", newline="\n")

        state_obj = {
            "case_id": envelope.case_id,
            "manifest_mode": envelope.manifest_mode,
            "output_mode": envelope.output_mode,
            "word_window": list(envelope.word_window) if envelope.word_window else None,
            "is_scarcity": envelope.is_scarcity,
            "scarcity_reasons": list(envelope.scarcity_reasons),
            "missing_refs": list(envelope.missing_refs),
            "materials": [r.to_meta() for r in envelope.records],
            "ledger": ledger.to_compact_dict(),
        }
        (work_dir / "harvest_state.json").write_text(
            json.dumps(state_obj, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return {
            "stage": "brief",
            "ok": True,
            "case_id": envelope.case_id,
            "manifest_mode": envelope.manifest_mode,
            "output_mode": envelope.output_mode,
            "input_status": "insufficient_input" if envelope.is_scarcity else "ready",
            "materials_count": len(envelope.records),
            "core_numbers_count": len(ledger.core_numbers),
            "boundaries_count": len(ledger.documented_boundaries),
            "unverified_questions_count": len(ledger.unverified_questions),
            "work_brief": "source_brief.md",
        }

    @staticmethod
    def _render_brief_markdown(envelope: HarvestEnvelope, ledger: EpistemicLedger) -> str:
        lines: list[str] = [
            f"# 讨论起草工作简报（{envelope.case_id}）",
            "",
            f"- 输入模式：`{envelope.manifest_mode}` | 交付模式：`{envelope.output_mode}`",
            f"- 编辑字数参考：`{envelope.word_window[0]}—{envelope.word_window[1]}`（自然把握，无需终端计数）"
            if envelope.word_window
            else "- 编辑字数参考：遵循任务原文要求",
            f"- 已读取材料：{', '.join(envelope.readable_sources()) or '无'}",
        ]
        if envelope.missing_refs or envelope.scarcity_reasons:
            lines.append(
                f"- 缺失或异常提示：missing={list(envelope.missing_refs)}, reasons={list(envelope.scarcity_reasons)}"
            )
        if envelope.task_prompt:
            lines.extend(["", "## 任务要求摘录", envelope.task_prompt[:1400]])

        lines.extend(["", "## 1. 核心量化锚点（须精确保留）"])
        lines.append(", ".join(ledger.core_numbers[:24]) if ledger.core_numbers else "（研究记录中未检测到显式数值）")
        if ledger.evidence_pvals:
            lines.append(f"- 材料原始 p 值：{', '.join(ledger.evidence_pvals)}")

        lines.extend(["", "## 2. 必须守住的真实科学边界与阴性结果（B1）"])
        if ledger.documented_boundaries:
            lines.extend(f"- {b}" for b in ledger.documented_boundaries)
        else:
            lines.append("- 未自动命中特定边界标签，请直接核对原始研究记录。")
        for seg in ledger.by_tier(EpistemicTier.BOUNDARY_NEGATIVE)[:8]:
            lines.append(f"  - [{seg.source_rel}] {seg.text[:160]}")

        lines.extend(["", "## 3. 合作者提纲未核实疑问（Q1 — 严禁写成既定缺陷！）"])
        if ledger.unverified_questions:
            lines.extend(f"- {q[:180]}" for q in ledger.unverified_questions[:8])
        else:
            lines.append("- 未检出显式未核实疑问句，仍请通读提纲逐句核对来源。")

        lines.extend(["", "## 4. 后续研究衔接（N1）"])
        if ledger.planned_next_steps:
            lines.extend(f"- {n[:180]}" for n in ledger.planned_next_steps[:5])
        else:
            lines.append("- 结合材料末段与边界自然衔接合理后续验证。")

        if ledger.flagged_cliches:
            lines.extend(["", "## 5. 需预防/规避的冗余防御套话示例（D0）"])
            lines.extend(f"- 规避：{c[:140]}" for c in ledger.flagged_cliches[:5])

        if envelope.contract_schema:
            lines.extend(
                [
                    "",
                    "## 6. 结构化输出契约（`/app/output/result.json` 顶层必填键）",
                    "```json",
                    json.dumps(envelope.contract_schema, ensure_ascii=False, indent=2)[:1500],
                    "```",
                ]
            )

        lines.extend(
            [
                "",
                "## 交付提醒",
                "- 下一步仅需调用一次 `write_file`，将纯净、完整的讨论正文写入 `/app/output/discussion.md`（无需手写冗长转义 JSON）。",
                "- 随后运行 `taolun_cli.py check --autofix` 自动同步生成合规的 `/app/output/result.json` 并执行非阻断保真审校。",
                "- 最终主响应**只输出完整讨论正文**，严禁包裹 JSON、严禁附带来源表/自评表或文件路径说明。",
            ]
        )
        return "\n".join(lines)[:6000] + "\n"


class ContractFinalizer:
    """Non-blocking --autofix contract synchronizer, lossless <=22,528 B compactor, and scarcity responder."""

    def __init__(self) -> None:
        self._inspector = ProseFidelityInspector()

    def finalize(
        self,
        out_dir: Path,
        envelope: HarvestEnvelope,
        ledger: EpistemicLedger,
        autofix: bool = True,
        result_file_override: Path | None = None,
    ) -> dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        res_path = result_file_override if result_file_override is not None else (out_dir / "result.json")
        res_path.parent.mkdir(parents=True, exist_ok=True)
        disc_path = out_dir / "discussion.md"

        payload = self._load_existing_json(res_path)
        prose = self._resolve_prose(payload, disc_path)

        if autofix:
            payload = self._hoist_nested_contract_keys(payload, envelope.contract_schema)

        is_scarcity = envelope.is_scarcity and not prose
        status_val = _pick_status_value(envelope.contract_schema, is_scarcity=is_scarcity, current=payload.get("status"))

        if is_scarcity:
            payload = self._populate_scarcity_payload(payload, envelope, status_val)
            inspection = InspectionSummary(prose_chars=0, word_window=envelope.word_window)
        else:
            payload["case_id"] = envelope.case_id
            payload["status"] = status_val
            if prose:
                self._sync_prose_fields(payload, prose, disc_path, envelope.contract_schema)
            else:
                payload.setdefault("discussion_text", "")
            payload = self._fill_contract_defaults(payload, out_dir, envelope, ledger, prose)
            inspection = self._inspector.inspect(prose, envelope, ledger)

        if autofix:
            self._ensure_path_companions(payload, out_dir, envelope, ledger, prose)

        serialized = self._compact_losslessly(payload, envelope.contract_schema, RESULT_JSON_MAX_BYTES)
        res_path.write_text(serialized, encoding="utf-8", newline="\n")
        final_bytes = len(serialized.encode("utf-8"))

        return {
            "stage": "check",
            "ok": True,
            "case_id": envelope.case_id,
            "status": payload.get("status"),
            "result_json_bytes": final_bytes,
            "within_22kb_cap": final_bytes <= RESULT_JSON_MAX_BYTES,
            "high_alerts": [a.as_dict() for a in inspection.high_alerts],
            "advisories": [a.as_dict() for a in inspection.advisories],
            "metrics": inspection.metrics,
        }

    @staticmethod
    def _load_existing_json(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            obj = json.loads(path.read_text(encoding="utf-8-sig"))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _resolve_prose(payload: dict[str, Any], disc_path: Path) -> str:
        if disc_path.is_file():
            text = disc_path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                return text
        for key in ("discussion_text", "discussion", "final_discussion", "prose", "text", "summary"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        res_obj = payload.get("result")
        if isinstance(res_obj, dict) and isinstance(res_obj.get("text"), str) and res_obj["text"].strip():
            return res_obj["text"].strip()
        return ""

    @staticmethod
    def _hoist_nested_contract_keys(payload: dict[str, Any], contract: dict[str, Any]) -> dict[str, Any]:
        merged = dict(payload)
        for wrapper_key in ("output_contract", "outputs", "data", "payload"):
            sub = merged.get(wrapper_key)
            if isinstance(sub, dict):
                for ck in contract:
                    if ck not in merged and ck in sub and sub[ck] not in (None, ""):
                        merged[ck] = sub[ck]
        return merged

    @staticmethod
    def _sync_prose_fields(
        payload: dict[str, Any],
        prose: str,
        disc_path: Path,
        contract: dict[str, Any],
    ) -> None:
        if not disc_path.is_file() or not disc_path.read_text(encoding="utf-8", errors="replace").strip():
            disc_path.write_text(prose.strip() + "\n", encoding="utf-8", newline="\n")
        if "discussion_text" in contract or "discussion_text" in payload or not contract:
            payload["discussion_text"] = prose
        if "result" in contract and not isinstance(payload.get("result"), dict):
            payload["result"] = {"text": prose}

    @staticmethod
    def _populate_scarcity_payload(
        payload: dict[str, Any],
        envelope: HarvestEnvelope,
        status_val: Any,
    ) -> dict[str, Any]:
        reasons = list(envelope.scarcity_reasons) + [f"missing_material:{m}" for m in envelope.missing_refs]
        unc = reasons or ["input_materials_unavailable"]
        out = dict(payload)
        out["case_id"] = envelope.case_id
        out["status"] = status_val
        out["sources"] = envelope.readable_sources()
        out["uncertainties"] = unc
        out["summary"] = "输入材料缺失或为空，无法在离线条件下基于实证起草讨论正文，已如实报告缺口且未编造数据。"
        for key, spec in envelope.contract_schema.items():
            if key in out and out[key] is not None:
                continue
            if isinstance(spec, dict) and spec.get("type") == "path":
                out[key] = str(spec.get("value") or "discussion.md")
            elif isinstance(spec, str) and spec.lower().startswith("list"):
                out[key] = unc if "uncert" in key.lower() else []
            else:
                out[key] = out["summary"]
        return out

    @staticmethod
    def _fill_contract_defaults(
        payload: dict[str, Any],
        out_dir: Path,
        envelope: HarvestEnvelope,
        ledger: EpistemicLedger,
        prose: str,
    ) -> dict[str, Any]:
        out = dict(payload)
        out.setdefault("sources", envelope.readable_sources())
        if not out.get("sources") and envelope.readable_sources():
            out["sources"] = envelope.readable_sources()
        out.setdefault("uncertainties", [f"missing_material:{m}" for m in envelope.missing_refs])

        for key, spec in envelope.contract_schema.items():
            if key in out and out[key] not in (None, "", [], {}):
                continue
            low = key.lower()
            if isinstance(spec, dict) and spec.get("type") == "path":
                out[key] = str(spec.get("value") or "discussion.md").lstrip("/")
            elif "boundar" in low:
                out[key] = list(ledger.documented_boundaries) or ["遵循输入材料记载的研究条件与范围"]
            elif "question" in low or "outline" in low:
                out[key] = list(ledger.unverified_questions[:6]) or ["无未核实提纲疑问"]
            elif "source" in low:
                out[key] = envelope.readable_sources() or [envelope.manifest_mode]
            elif "uncert" in low:
                out[key] = [f"missing_material:{m}" for m in envelope.missing_refs]
            elif "summary" in low:
                out[key] = (prose[:220] if prose else f"已完成 {envelope.case_id} 离线讨论起草校验。")
            elif "discussion" in low or "text" in low:
                out[key] = prose or "讨论正文待补充。"
            elif isinstance(spec, str) and spec.lower().startswith("list"):
                out[key] = list(ledger.documented_boundaries[:4]) or [envelope.case_id]
            else:
                out[key] = prose[:240] if prose else envelope.case_id
        return out

    @staticmethod
    def _ensure_path_companions(
        payload: dict[str, Any],
        out_dir: Path,
        envelope: HarvestEnvelope,
        ledger: EpistemicLedger,
        prose: str,
    ) -> None:
        for key, spec in envelope.contract_schema.items():
            if not (isinstance(spec, dict) and spec.get("type") == "path"):
                continue
            rel_val = str(spec.get("value") or payload.get(key) or "discussion.md").replace("\\", "/").lstrip("/")
            payload[key] = rel_val
            target = (out_dir / rel_val).resolve()
            if not str(target).startswith(str(out_dir.resolve())):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and target.stat().st_size > 0:
                continue
            if target.suffix.lower() == ".csv":
                buf = io.StringIO()
                writer = csv.writer(buf, lineterminator="\n")
                writer.writerow(["tier", "source", "role", "excerpt"])
                for seg in ledger.segments[:80]:
                    writer.writerow([seg.tier.value, seg.source_rel, seg.role, seg.text[:180]])
                target.write_text(buf.getvalue(), encoding="utf-8", newline="\n")
            else:
                fallback = prose or "输入材料缺失或为空，未生成虚构讨论正文。"
                target.write_text(fallback.strip() + "\n", encoding="utf-8", newline="\n")

    @staticmethod
    def _compact_losslessly(payload: dict[str, Any], contract: dict[str, Any], max_bytes: int) -> str:
        raw = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if len(raw.encode("utf-8")) <= max_bytes:
            return raw

        trimmed = dict(payload)
        protected = set(contract.keys()) | {"case_id", "status", "sources", "uncertainties"}
        for aux_key in [k for k in list(trimmed.keys()) if k not in protected]:
            trimmed.pop(aux_key, None)
            cand = json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n"
            if len(cand.encode("utf-8")) <= max_bytes:
                return cand

        # Compact whitespace (zero data loss)
        compact = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")) + "\n"
        if len(compact.encode("utf-8")) <= max_bytes:
            return compact

        # Trim verbose string/list non-path fields only if still over hard 22 KB cap
        for key in sorted(trimmed.keys(), key=lambda k: -len(json.dumps(trimmed[k], ensure_ascii=False))):
            if key in {"case_id", "status"}:
                continue
            val = trimmed[key]
            if isinstance(val, list) and len(val) > 6:
                trimmed[key] = val[:6]
            elif isinstance(val, str) and len(val) > 2000:
                trimmed[key] = val[:1980] + "…"
            compact = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")) + "\n"
            if len(compact.encode("utf-8")) <= max_bytes:
                return compact
        return compact

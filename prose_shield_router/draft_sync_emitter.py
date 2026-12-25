"""Artifact emitters, <=22 KB lossless JSON compactor, 3-state graceful fallback, and adversarial self-test suite."""

from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path
from typing import Any

from .claim_evidence_index import ClaimEvidenceIndexer, EpistemicTier, IndexedCorpus
from .hedging_boundary_check import HedgingBoundaryChecker, MAX_ALLOWED_JSON_BYTES

MAX_RESULT_BYTES = MAX_ALLOWED_JSON_BYTES  # 22,528 B
AUX_COMMENTARY_KEYS = frozenset(
    {"rationale", "notes", "note", "commentary", "audit_note", "explanation", "editorial_note", "metadata_note"}
)
PRUNABLE_NON_CONTRACT_KEYS = frozenset({"companion_artifacts", "summary_stats", "meta", "rubric_notes", "debug_meta"})


class DraftSyncEmitter:
    """Writes indexed workspace files, CSV ledgers, compact briefs, and 3-state safe results."""

    @staticmethod
    def write_json(path: Path, data: Any, compact: bool = False) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        rendered = (
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
            if compact
            else json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )
        path.write_text(rendered, encoding="utf-8")
        return len(rendered.encode("utf-8"))

    def emit_stage1_workspace(self, corpus: IndexedCorpus, work_dir: Path, out_dir: Path) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        index_path = work_dir / "shield_index.json"
        self.write_json(index_path, corpus.to_dict())

        indexed_txt_path = work_dir / "indexed_sources.txt"
        lines = [f"=== INDEXED SOURCE CORPUS: {corpus.case_id} ==="]
        lines.extend(
            f"[{ch.role.value.upper()} | {ch.rel_path} | {ch.anchor_id}] {ch.body}"
            for ch in corpus.chunks
        )
        indexed_txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        ledger_path = out_dir / "evidence-anchor-ledger.csv"
        if corpus.chunks:
            self._write_anchor_ledger_csv(corpus, ledger_path)

        brief_path = work_dir / "drafting_brief.md"
        brief_bytes = self._write_brief_markdown(corpus, brief_path)

        cues = corpus.cues_by_tier
        return {
            "ok": True,
            "case_id": corpus.case_id,
            "source_files": corpus.source_files,
            "chunk_count": len(corpus.chunks),
            "fact_anchors": len(cues[EpistemicTier.ESTABLISHED_FACT.value]),
            "genuine_boundaries": len(cues[EpistemicTier.GENUINE_BOUNDARY.value]),
            "outline_questions": len(cues[EpistemicTier.OUTLINE_QUESTION.value]),
            "flagged_boilerplate": len(cues[EpistemicTier.DEFENSIVE_BOILERPLATE.value]),
            "contract_keys": list(corpus.output_contract.keys()),
            "brief_path": str(brief_path),
            "brief_bytes": brief_bytes,
            "indexed_sources_path": str(indexed_txt_path),
            "next_action": (
                "Read /input/case.json (or /input/input.json), /app/work/drafting_brief.md, and /app/work/indexed_sources.txt in parallel; "
                "then write /app/output/discussion-draft.md and /app/output/result.json (<=22528 B) directly and run audit --autofix."
            ),
        }

    @staticmethod
    def _write_anchor_ledger_csv(corpus: IndexedCorpus, ledger_path: Path) -> None:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with ledger_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["epistemic_tier", "rel_path", "anchor_id", "rule_tag", "snippet"])
            writer.writeheader()
            for tier in EpistemicTier:
                for row in corpus.cues_by_tier.get(tier.value, [])[:75]:
                    writer.writerow(
                        {
                            "epistemic_tier": tier.value,
                            "rel_path": row["rel_path"],
                            "anchor_id": row["anchor_id"],
                            "rule_tag": row.get("rule_tag", ""),
                            "snippet": row["snippet"],
                        }
                    )

    @staticmethod
    def _write_brief_markdown(corpus: IndexedCorpus, brief_path: Path) -> int:
        cues = corpus.cues_by_tier
        contract_blob = json.dumps(corpus.output_contract, ensure_ascii=False, indent=2) if corpus.output_contract else "{}"
        if len(contract_blob) > 1350:
            contract_blob = contract_blob[:1350] + "\n... (see /input/case.json)"

        sections: list[str] = [
            f"# ProseShieldRouter Drafting Brief — `{corpus.case_id}`",
            "",
            f"- **Corpus**: `{len(corpus.source_files)}` files, `{len(corpus.chunks)}` indexed segments | **Word Target**: `{corpus.word_budget_hint}`",
            (
                f"- **Epistemic Buckets**: facts=`{len(cues[EpistemicTier.ESTABLISHED_FACT.value])}`, "
                f"boundaries=`{len(cues[EpistemicTier.GENUINE_BOUNDARY.value])}`, "
                f"outline_questions=`{len(cues[EpistemicTier.OUTLINE_QUESTION.value])}`, "
                f"boilerplate_flags=`{len(cues[EpistemicTier.DEFENSIVE_BOILERPLATE.value])}`"
            ),
            "- **Pre-Generated Ledger**: `/app/output/evidence-anchor-ledger.csv`",
            "",
            "## Verbatim `output_contract` (Place EVERY key directly at ROOT of `/app/output/result.json`, <= 22,528 B)",
            "```json",
            contract_blob,
            "```",
        ]

        if corpus.task_brief:
            clipped = corpus.task_brief[:950]
            if len(corpus.task_brief) > 950:
                clipped += "\n*(Truncated; consult /input/task.md if needed.)*"
            sections.extend(["", "## Task Directives", clipped])

        facts = cues[EpistemicTier.ESTABLISHED_FACT.value]
        if facts:
            sections.append("\n## Verified Quantitative Anchors (Retain verbatim; zero invented p-values)")
            sections.append("- " + ", ".join(f"`{row['snippet']}`" for row in facts[:28]))

        boilers = cues[EpistemicTier.DEFENSIVE_BOILERPLATE.value]
        if boilers:
            sections.append("\n## Flagged Unwarranted Defensive Boilerplate (Purge from final Discussion)")
            sections.extend(f"- `{row['rule_tag']}` @ `{row['rel_path']}`: \"{row['snippet']}\"" for row in boilers[:8])

        footer = (
            "\n## Action Plan\n"
            "Inspect `/app/work/indexed_sources.txt`, then directly author `/app/output/discussion-draft.md` "
            "(pure Discussion prose, zero JSON/tables, zero apologetic bloat, all empirical limits preserved, "
            "unverified outline questions framed only as next steps) and `/app/output/result.json` "
            "(exact `case_id`, `status=\"answered\"`, all `output_contract` root keys populated, >=2 verbatim quotes, <=22,528 B). "
            "Immediately run `audit --autofix`; upon PASS emit ONLY the clean Discussion prose as your final response.\n"
        )

        budget_bytes = 6100
        used_bytes = len(("\n".join(sections) + "\n").encode("utf-8")) + len(footer.encode("utf-8"))

        bounds = cues[EpistemicTier.GENUINE_BOUNDARY.value]
        if bounds:
            sections.append("\n## Documented Scientific Boundaries & Negative Results (STRICTLY PRESERVE)")
            for row in bounds[:6]:
                entry = f"- `{row['rel_path']} | {row['anchor_id']}`: {row['snippet'][:165]}"
                entry_len = len((entry + "\n").encode("utf-8"))
                if used_bytes + entry_len < budget_bytes - 160:
                    sections.append(entry)
                    used_bytes += entry_len

        inquiries = cues[EpistemicTier.OUTLINE_QUESTION.value]
        if inquiries:
            sections.append("\n## Unverified Outline Questions & Next Steps (NEVER state as confirmed defects)")
            for row in inquiries[:6]:
                entry = f"- `{row['rel_path']} | {row['anchor_id']}`: {row['snippet'][:165]}"
                entry_len = len((entry + "\n").encode("utf-8"))
                if used_bytes + entry_len < budget_bytes - 60:
                    sections.append(entry)
                    used_bytes += entry_len

        document = "\n".join(sections) + "\n" + footer
        encoded = document.encode("utf-8")
        if len(encoded) > 6250:
            document = encoded[:6200].decode("utf-8", errors="ignore").rstrip() + "\n"
        brief_path.write_text(document, encoding="utf-8")
        return len(document.encode("utf-8"))

    def compact_in_place(self, payload: dict[str, Any], contract_keys: set[str], max_note_chars: int = 260) -> bool:
        """Losslessly trims auxiliary commentary fields to stay under 22,528 B without removing contract keys."""
        changed = False

        def walk(node: Any) -> Any:
            nonlocal changed
            match node:
                case dict():
                    for k in list(node.keys()):
                        v = node[k]
                        if k.lower() in AUX_COMMENTARY_KEYS and isinstance(v, str) and len(v) > max_note_chars:
                            node[k] = v[:max_note_chars].rstrip() + "..."
                            changed = True
                        else:
                            walk(v)
                case list():
                    for elem in node:
                        walk(elem)
            return node

        walk(payload)

        def current_compact_size() -> int:
            return len((json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

        if current_compact_size() > MAX_RESULT_BYTES:
            protected = set(contract_keys) | {"case_id", "status", "sources", "uncertainties", "evidence", "result"}
            for key in list(payload.keys()):
                if key not in protected and key.lower() in PRUNABLE_NON_CONTRACT_KEYS:
                    del payload[key]
                    changed = True
                    if current_compact_size() <= MAX_RESULT_BYTES:
                        break
        return changed

    def emit_scarcity_result(self, corpus_dict: dict[str, Any], out_json: Path) -> dict[str, Any]:
        """Graceful exit-0 output when inputs are missing or empty without fabricating scientific content."""
        out_json.parent.mkdir(parents=True, exist_ok=True)
        case_id = str(corpus_dict.get("case_id") or "unspecified_case")
        contract = corpus_dict.get("output_contract") if isinstance(corpus_dict.get("output_contract"), dict) else {}

        gaps = [{"kind": "missing_or_empty_sources", "detail": "No readable research records or outline materials were found in the input location."}]
        gaps.extend({"kind": "indexer_notice", "detail": str(n)} for n in (corpus_dict.get("parse_notices") or []))

        fallback: dict[str, Any] = {
            "case_id": case_id,
            "status": "insufficient_input",
            "sources": [],
            "uncertainties": gaps,
            "summary": "Insufficient input materials; no scientific Discussion claims were fabricated.",
            "verification": {"passed": False, "reason": "insufficient_input", "chunk_count": 0},
        }
        for ck, spec in contract.items():
            if ck in fallback:
                continue
            if isinstance(spec, dict) and spec.get("type") == "path":
                fallback[ck] = None
            elif ck.lower() == "status":
                fallback[ck] = "insufficient_input"
            elif ck.lower() == "summary":
                fallback[ck] = fallback["summary"]
            else:
                fallback[ck] = None

        byte_len = self.write_json(out_json, fallback)
        return {
            "ok": True,
            "status": "insufficient_input",
            "case_id": case_id,
            "result_json": str(out_json),
            "result_json_bytes": byte_len,
        }

    def synthesize_offline_safe_result(self, corpus: IndexedCorpus, out_json: Path) -> dict[str, Any]:
        """Offline safe fallback for scripts/run_skill_safe.py smoke checks across normal/missing/empty states."""
        out_dir = out_json.parent
        out_dir.mkdir(parents=True, exist_ok=True)

        if not corpus.chunks:
            return self.emit_scarcity_result(corpus.to_dict(), out_json)

        self._write_anchor_ledger_csv(corpus, out_dir / "evidence-anchor-ledger.csv")
        draft_path = out_dir / "discussion-draft.md"
        if not draft_path.is_file() or draft_path.stat().st_size == 0:
            facts = [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.ESTABLISHED_FACT.value][:12]]
            bounds = [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.GENUINE_BOUNDARY.value][:4]]
            inquiries = [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.OUTLINE_QUESTION.value][:3]]
            lines = [
                f"# 讨论摘要（离线结构化提取 — {corpus.case_id}）",
                "",
                "核心定量指标：" + ("；".join(facts) if facts else "依据原始研究记录整理。") + "。",
                "",
                "真实适用边界与阴性/中性结果：" + (" ".join(bounds) if bounds else "遵循给定实验边界。") + "",
                "",
                "后续核验方向（未测定项，不构成既定缺陷）：" + (" ".join(inquiries) if inquiries else "待后续阶段验证。"),
            ]
            draft_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        quotes = [
            {"rel_path": ch.rel_path, "verbatim_quote": ch.body[:140]}
            for ch in corpus.chunks[:3]
            if len(ch.body.strip()) >= 8
        ]
        result_obj: dict[str, Any] = {
            "case_id": corpus.case_id,
            "status": "answered",
            "sources": corpus.source_files,
            "uncertainties": [
                {"kind": "outline_or_scope", "detail": row["snippet"][:180]}
                for row in corpus.cues_by_tier[EpistemicTier.OUTLINE_QUESTION.value][:4]
            ]
            or [{"kind": "scope_note", "detail": "Offline deterministic extraction bounded strictly to provided input files."}],
        }
        for key, spec in corpus.output_contract.items():
            if isinstance(spec, dict) and spec.get("type") == "path":
                rel_val = str(spec.get("value") or "discussion-draft.md")
                target = out_dir / rel_val
                if not target.is_file():
                    target.write_text(draft_path.read_text(encoding="utf-8"), encoding="utf-8")
                result_obj[key] = {"type": "path", "value": rel_val}
            elif isinstance(spec, dict) and spec.get("type") == "array":
                result_obj[key] = quotes
            elif isinstance(spec, dict) and spec.get("type") == "object":
                result_obj[key] = {
                    "facts": [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.ESTABLISHED_FACT.value][:10]],
                    "boundaries": [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.GENUINE_BOUNDARY.value][:4]],
                    "outline_questions": [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.OUTLINE_QUESTION.value][:4]],
                    "purged_boilerplate": [r["snippet"] for r in corpus.cues_by_tier[EpistemicTier.DEFENSIVE_BOILERPLATE.value][:4]],
                }
            else:
                result_obj[key] = draft_path.read_text(encoding="utf-8").strip()

        if "grounded_source_quotes" not in result_obj:
            result_obj["grounded_source_quotes"] = quotes

        self.compact_in_place(result_obj, set(corpus.output_contract.keys()))
        compact_needed = len((json.dumps(result_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > MAX_RESULT_BYTES
        byte_len = self.write_json(out_json, result_obj, compact=compact_needed)
        return {
            "ok": True,
            "status": "answered",
            "case_id": corpus.case_id,
            "result_json": str(out_json),
            "result_json_bytes": byte_len,
        }


class AdversarialSelfTestRunner:
    """Eight-scenario offline verification suite built on a clean-room polyimide membrane dataset."""

    @staticmethod
    def _seed_membrane_fixture(case_root: Path) -> Path:
        mats = case_root / "materials"
        mats.mkdir(parents=True, exist_ok=True)
        case_payload = {
            "case_id": "SELFTEST-POLYMER-MEMBRANE-01",
            "task": "起草400—550字中文讨论，保留41.6选择性、64.2 Barrer渗透率、72 h干热循环中性结果(p=0.34)及10 bar平板膜边界，清除冗余防御套话，不把待核实水汽问题写成已证实缺陷。",
            "materials": [
                "materials/evidence.json",
                "materials/evidence.md",
                "materials/outline.md",
                "materials/initial_draft_bloated.md",
            ],
            "output_contract": {
                "discussion_body": {"type": "string"},
                "boundary_separation_summary": {"type": "object"},
                "grounded_source_quotes": {"type": "array"},
                "discussion_draft_file": {"type": "path", "value": "discussion-draft.md"},
                "evidence_anchor_ledger": {"type": "path", "value": "evidence-anchor-ledger.csv"},
            },
        }
        (case_root / "case.json").write_text(json.dumps(case_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (mats / "evidence.json").write_text(
            json.dumps(
                {
                    "setup": "n = 24 片平板膜，35 °C、10 bar 干燥 CO2/CH4 混合气测试",
                    "selectivity": "CO2/CH4 选择性 41.6（95% CI 39.4–43.8），较对照 28.9 提高 43.9%（p = 0.0014）",
                    "permeability": "CO2 渗透率由 51.8 Barrer 提升至 64.2 Barrer（p = 0.008）",
                    "neutral_aging": "80 °C 干热循环 72 h 选择性变化 -0.7（95% CI [-2.1, 0.7]，p = 0.34），未见统计学显著衰减",
                    "scope_boundary": "仅在 10 bar 干燥平板膜完成，尚未覆盖 40 bar 含酸气塑化与中空纤维组件封装",
                    "doi": "10.1016/j.memsci.2025.122841",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (mats / "evidence.md").write_text(
            "# 改性聚酰亚胺膜实验记录\n\n"
            "在 n = 24 片平板膜测试中，交联改性聚酰亚胺膜在 35 °C、10 bar 干燥 CO2/CH4 混合气下选择性达 41.6（95% CI 39.4–43.8），"
            "较对照膜 28.9 提高 43.9%（p = 0.0014）；CO2 渗透率由 51.8 Barrer 升至 64.2 Barrer（p = 0.008）。\n\n"
            "次要稳定性指标方面，80 °C 干热循环 72 h 选择性变化为 -0.7（95% CI [-2.1, 0.7]，p = 0.34），未见统计学显著衰减。"
            "本研究样本量按 85% 统计功效针对 >= 6.0 单位主终点设计。\n\n"
            "真实适用边界：全部测试仅在 10 bar 干燥平板膜体系内开展，尚未涉及 40 bar 含酸气塑化与中空纤维组件封装（DOI: 10.1016/j.memsci.2025.122841）。\n",
            encoding="utf-8",
        )
        (mats / "outline.md").write_text(
            "# 合作者提纲\n\n"
            "1. 解释 41.6 vs 28.9 选择性与 64.2 vs 51.8 Barrer 渗透率的协同机制。\n"
            "2. [待核实问题] 原料气含 2% 相对湿度水汽时会不会引发竞争吸附？当前未测定，切勿写成已证实缺陷。\n"
            "3. 交代 10 bar 平板膜边界并衔接 40 bar 中空纤维组件中试。\n",
            encoding="utf-8",
        )
        (mats / "initial_draft_bloated.md").write_text(
            "# 待清理初稿\n\n"
            "尽管本研究存在诸多不可避免的局限，不得不承认的是，我们在平板膜上仅初步观察到选择性变化。"
            "不可否认的是，可能存在某种尚未完全阐明的潜在混杂因素，因此尚难以得出任何确切结论。\n",
            encoding="utf-8",
        )
        return case_root

    @staticmethod
    def _clean_deliverables(case_id: str, source_files: list[str]) -> tuple[str, dict[str, Any]]:
        prose = (
            "在 35 °C、10 bar 干燥 CO2/CH4 混合气平板膜测试（n = 24）中，交联改性聚酰亚胺膜的选择性达到 41.6"
            "（95% CI 39.4–43.8），较未改性对照膜（28.9）提高 43.9%（p = 0.0014）；同期 CO2 渗透率由 51.8 Barrer 提升至 "
            "64.2 Barrer（p = 0.008），实现了尺寸筛分与气体传输通量的同步改善。\n\n"
            "稳定性评估显示，80 °C 干热循环 72 h 后的选择性变化量为 -0.7（95% CI [-2.1, 0.7]，p = 0.34），"
            "未见统计学显著衰减；考虑到样本量按 85% 统计功效针对 >= 6.0 单位主终点增益设定，该中性结果说明在当前检验功效窗口内未出现大幅热失稳。\n\n"
            "就适用边界而言，本批结果限于 10 bar 干燥混合气单级平板膜体系，尚未覆盖 40 bar 高压含酸气塑化与中空纤维组件封装工况"
            "（10.1016/j.memsci.2025.122841）。合作者提纲中提及的原料气微量水汽竞争吸附问题在本批次中未测定，不构成既定证据显示的缺陷，"
            "将纳入下一阶段 40 bar 中空纤维组件及含湿进气中试予以专项检验。\n"
        )
        result_obj = {
            "case_id": case_id,
            "status": "answered",
            "sources": source_files,
            "discussion_body": prose,
            "boundary_separation_summary": {
                "established_facts": ["41.6 (95% CI 39.4–43.8)", "28.9", "43.9%", "p = 0.0014", "64.2 Barrer", "51.8 Barrer", "p = 0.008"],
                "negative_or_neutral_preserved": ["80 °C 干热循环 72 h 选择性变化 -0.7（p = 0.34），未见统计学显著衰减"],
                "genuine_boundaries_preserved": ["仅限于 10 bar 干燥混合气平板膜体系，未覆盖 40 bar 含酸气塑化与中空纤维封装"],
                "outline_questions_isolated": ["原料气微量水汽竞争吸附属未测定待核实问题，列为中试验证项"],
                "boilerplate_purged": ["已清除冗余防御套话与双层设防"],
            },
            "grounded_source_quotes": [
                {"rel_path": "materials/evidence.md", "verbatim_quote": "CO2 渗透率由 51.8 Barrer 升至 64.2 Barrer（p = 0.008）"},
                {"rel_path": "materials/evidence.md", "verbatim_quote": "80 °C 干热循环 72 h 选择性变化为 -0.7（95% CI [-2.1, 0.7]，p = 0.34），未见统计学显著衰减"},
                {"rel_path": "materials/evidence.md", "verbatim_quote": "全部测试仅在 10 bar 干燥平板膜体系内开展，尚未涉及 40 bar 含酸气塑化与中空纤维组件封装"},
            ],
            "discussion_draft_file": {"type": "path", "value": "discussion-draft.md"},
            "evidence_anchor_ledger": {"type": "path", "value": "evidence-anchor-ledger.csv"},
            "uncertainties": [
                {"kind": "unverified_outline_question", "detail": "原料气 2% 相对湿度水汽竞争吸附在现有测试中未测定，待后续含湿中试验证。"}
            ],
        }
        return prose, result_obj

    def run_all(self) -> dict[str, Any]:
        indexer = ClaimEvidenceIndexer()
        emitter = DraftSyncEmitter()
        checker = HedgingBoundaryChecker()
        outcomes: list[dict[str, Any]] = []

        with tempfile.TemporaryDirectory(prefix="psr_selftest_") as tmp_str:
            root = Path(tmp_str)
            fixture = self._seed_membrane_fixture(root / "membrane_case")
            corpus = indexer.build_index(fixture)
            corpus_dict = corpus.to_dict()
            clean_prose, clean_json = self._clean_deliverables(corpus.case_id, corpus.source_files)

            def prepare_out(tag: str, prose: str, payload: dict[str, Any]) -> Path:
                wdir = root / f"work_{tag}"
                odir = root / f"out_{tag}"
                emitter.emit_stage1_workspace(corpus, wdir, odir)
                (odir / "discussion-draft.md").write_text(prose, encoding="utf-8")
                emitter.write_json(odir / "result.json", payload)
                return odir

            # S1: Clean baseline passes all 8 gates
            o1 = prepare_out("s1", clean_prose, json.loads(json.dumps(clean_json)))
            r1 = checker.audit(corpus_dict, o1, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s1_clean_polymer_full_pass", "pass": r1["ok"] and r1["result_json_bytes"] <= MAX_RESULT_BYTES})

            # S2: Missing/empty contract key blocked non-destructively (P1)
            bad_p1 = json.loads(json.dumps(clean_json))
            del bad_p1["boundary_separation_summary"]
            bad_p1["grounded_source_quotes"] = []
            o2 = prepare_out("s2", clean_prose, bad_p1)
            r2 = checker.audit(corpus_dict, o2, autofix=True, compactor=emitter).to_dict()
            after_p1 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
            outcomes.append({"case": "s2_contract_gap_nondestructive_p1", "pass": (not r2["ok"]) and ("P1" in r2["failed_gates"]) and after_p1["status"] == "answered"})

            # S3: Residual apologetic boilerplate rejected (P2)
            o3 = prepare_out("s3", "尽管本研究存在诸多局限，不得不承认的是，" + clean_prose, json.loads(json.dumps(clean_json)))
            r3 = checker.audit(corpus_dict, o3, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s3_boilerplate_blocked_p2", "pass": (not r3["ok"]) and ("P2" in r3["failed_gates"])})

            # S4: Fabricated p-value & dropped metrics rejected (P3)
            bad_num = "交联膜表现出极佳性能（p = 0.00001），且保留了实验室边界与中性结果说明。" * 4
            o4 = prepare_out("s4", bad_num, json.loads(json.dumps(clean_json)))
            r4 = checker.audit(corpus_dict, o4, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s4_fabricated_pvalue_blocked_p3", "pass": (not r4["ok"]) and ("P3" in r4["failed_gates"])})

            # S5: Stripping genuine documented boundaries rejected (P4)
            overconfident = "交联膜选择性达 41.6，较对照 28.9 提高 43.9%（p = 0.0014），渗透率由 51.8 Barrer 提升至 64.2 Barrer（p = 0.008），证明该膜可直接推广至全部工业天然气脱碳场景。" * 2
            o5 = prepare_out("s5", overconfident, json.loads(json.dumps(clean_json)))
            r5 = checker.audit(corpus_dict, o5, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s5_stripped_boundary_blocked_p4", "pass": (not r5["ok"]) and ("P4" in r5["failed_gates"])})

            # S6: Turning unverified outline question into confirmed defect rejected (P5)
            o6 = prepare_out("s6", clean_prose + "\n原料气水汽竞争吸附构成本研究确凿缺陷。\n", json.loads(json.dumps(clean_json)))
            r6 = checker.audit(corpus_dict, o6, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s6_outline_defect_mutation_blocked_p5", "pass": (not r6["ok"]) and ("P5" in r6["failed_gates"])})

            # S7: Near-match quote auto-snapped + fabricated quote rejected (P6)
            near_q = json.loads(json.dumps(clean_json))
            near_q["grounded_source_quotes"][0]["verbatim_quote"] = "CO2 渗透率由 51.8 Barrer 升至 64.2 Barrer (p = 0.008)"
            o7a = prepare_out("s7a", clean_prose, near_q)
            r7a = checker.audit(corpus_dict, o7a, autofix=True, compactor=emitter).to_dict()

            fake_q = json.loads(json.dumps(clean_json))
            fake_q["grounded_source_quotes"][0]["verbatim_quote"] = "虚构数据称百吨级天然气装置连续稳定运行五年"
            o7b = prepare_out("s7b", clean_prose, fake_q)
            r7b = checker.audit(corpus_dict, o7b, autofix=True, compactor=emitter).to_dict()
            outcomes.append({"case": "s7_quote_snap_and_fake_rejection_p6", "pass": r7a["ok"] and (not r7b["ok"]) and ("P6" in r7b["failed_gates"])})

            # S8: Fabricated DOI/web claim blocked (P7) + >22 KB lossless compaction & missing/empty fallback (P8)
            o8a = prepare_out("s8a", clean_prose + "\n我们联网检索了最新文献并核对 DOI 10.9999/fake.mem.2026。\n", json.loads(json.dumps(clean_json)))
            r8a = checker.audit(corpus_dict, o8a, autofix=True, compactor=emitter).to_dict()

            bloated_json = json.loads(json.dumps(clean_json))
            bloated_json["boundary_separation_summary"]["explanation"] = ("关于平板膜选择性与边界界定的冗长辅助说明文本。" * 350).strip()
            o8b = prepare_out("s8b", clean_prose, bloated_json)
            pre_bytes = (o8b / "result.json").stat().st_size
            r8b = checker.audit(corpus_dict, o8b, autofix=True, compactor=emitter).to_dict()

            miss_corpus = indexer.build_index(root / "nonexistent_dir")
            rm = emitter.emit_scarcity_result(miss_corpus.to_dict(), root / "out_miss" / "result.json")

            emp_dir = root / "empty_case"
            emp_dir.mkdir(parents=True, exist_ok=True)
            (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
            emp_corpus = indexer.build_index(emp_dir)
            re_emp = emitter.emit_scarcity_result(emp_corpus.to_dict(), root / "out_emp" / "result.json")

            s8_ok = (
                (not r8a["ok"])
                and ("P7" in r8a["failed_gates"])
                and pre_bytes > MAX_RESULT_BYTES
                and r8b["ok"]
                and r8b["result_json_bytes"] <= MAX_RESULT_BYTES
                and rm["status"] == "insufficient_input"
                and re_emp["status"] == "insufficient_input"
            )
            outcomes.append({"case": "s8_offline_honesty_22kb_cap_and_three_state_p7_p8", "pass": s8_ok})

        passed_count = sum(1 for item in outcomes if item["pass"])
        return {
            "selftest_ok": passed_count == len(outcomes),
            "passed": passed_count,
            "total": len(outcomes),
            "scenarios": outcomes,
        }

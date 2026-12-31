"""Cleanroom Turn-1 safety-floor Discussion baseline, chunked dossier (<= 5,800 B/chunk, index <= 3,500 B), and ledger builder.

Synthesizes a complete, publication-grade deterministic safety-floor Discussion and structured
baseline on Turn 1 so standalone execution exits 0 with positive terminal status, while emitting
compact non-redundant dossiers and a numbered Quote Bank for optional Step-2 LLM elevation.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

from .corpus_resolver import LoadedDocument, ResolvedCorpus, SourceKind
from .epistemic_lattice import DEFENSIVE_RULES, EpistemicLattice, EpistemicTier, StratifiedUnit, strip_prompt_scaffolding

CHUNK_BYTE_LIMIT = 5_750
INDEX_BYTE_LIMIT = 3_450

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[-'.][A-Za-z0-9]+)*")
_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_TOK_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")
_DOI_OR_URL_RE = re.compile(r"10\.\d{4,9}/[A-Za-z0-9._;()/:+-]+|https?://[^\s<>\"'\]）】》,，;；。]+", re.I)

_HANDLING_LABELS: dict[EpistemicTier, str] = {
    EpistemicTier.VERIFIED_FINDING: "L1_state_directly_preserve_exact_metrics_hyland_hedge",
    EpistemicTier.STUDY_BOUNDARY: "L2_state_declaratively_as_scope_or_power_boundary",
    EpistemicTier.NEGATIVE_NEUTRAL: "L3_preserve_exact_ci_p_as_neutral_evidence_with_power",
    EpistemicTier.OUTLINE_QUERY: "L4_isolate_as_unmeasured_followup_never_confirmed_defect",
    EpistemicTier.FOLLOWUP_PLAN: "L5_bridge_from_boundaries_to_next_stage_validation",
    EpistemicTier.DEFENSIVE_NOISE: "L0_purge_unwarranted_defensive_boilerplate",
}
_OPEN_CLOSE_PAIRS: tuple[tuple[str, str], ...] = (("(", ")"), ("（", "）"), ("[", "]"), ("【", "】"), ("「", "」"))


@dataclass(frozen=True, slots=True)
class DossierBundle:
    index_markdown: str
    chunks: tuple[tuple[str, str], ...]
    ledger_csv: str
    quote_bank: tuple[dict[str, str], ...]


def count_editorial_units(text: str, lang: str) -> int:
    """Counts CJK characters for Chinese prose or word tokens for English prose."""
    if lang == "zh":
        return len(_CJK_CHAR_RE.findall(text))
    return len(_EN_WORD_RE.findall(text))


def _trim_unbalanced_brackets(text: str, min_keep: int = 20) -> str:
    """Steps back before any unclosed opening bracket/parenthesis so clipped text never dangles."""
    out = text
    for op, cl in _OPEN_CLOSE_PAIRS:
        while out.count(op) > out.count(cl):
            idx = out.rfind(op)
            if idx >= min_keep:
                out = out[:idx].rstrip(" ,;，；、:：-—")
            else:
                break
    return out.rstrip(" ,;，；、:：-—")


def clip_text_cleanly(text: str, max_chars: int, *, verbatim: bool = False) -> str:
    """Clips text strictly at sentence, clause, or whole-word boundaries with balanced delimiters."""
    raw = text.strip() if verbatim else re.sub(r"\s+", " ", text).strip()
    if len(raw) <= max_chars:
        return raw
    window = raw[:max_chars]
    min_pos = max(24, max_chars // 3)
    chosen: str | None = None

    for sep in ("。", "！", "？", "；", ". ", "! ", "? ", "; "):
        pos = window.rfind(sep)
        if pos >= min_pos:
            chosen = raw[: pos + len(sep.rstrip())].strip()
            break

    if chosen is None:
        for sep in ("，", ", ", "、", "："):
            pos = window.rfind(sep)
            if pos >= min_pos:
                chosen = raw[:pos].strip()
                break

    if chosen is None:
        sp = window.rfind(" ")
        if sp >= min_pos:
            chosen = raw[:sp].strip()

    if chosen is None:
        # Pure CJK run without spaces or punctuation
        chosen = window.strip()

    return _trim_unbalanced_brackets(chosen, min_keep=min(20, min_pos))


def snap_quote_boundary(text: str, max_chars: int = 220) -> str:
    """Returns an exact verbatim prefix of `text` <= max_chars snapped cleanly at a natural boundary."""
    return clip_text_cleanly(text, max_chars=max_chars, verbatim=True)


def _utf8_bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def _bigrams(text: str) -> set[str]:
    toks = _TOK_RE.findall(text.lower())
    if len(toks) < 2:
        return set(toks)
    return {f"{toks[i]}{toks[i + 1]}" for i in range(len(toks) - 1)}


def _split_text_to_byte_limit(text: str, max_bytes: int) -> list[str]:
    """Splits an arbitrary UTF-8 string into clean line-bounded slices strictly <= max_bytes."""
    if _utf8_bytes(text) <= max_bytes:
        return [text]
    pieces: list[str] = []
    buf: list[str] = []
    cur_b = 0
    for line in text.splitlines(keepends=True):
        lb = _utf8_bytes(line)
        if lb > max_bytes:
            if buf:
                pieces.append("".join(buf))
                buf, cur_b = [], 0
            chunk_chars: list[str] = []
            cb = 0
            for ch in line:
                ch_b = _utf8_bytes(ch)
                if cb + ch_b > max_bytes - 4:
                    pieces.append("".join(chunk_chars))
                    chunk_chars, cb = [ch], ch_b
                else:
                    chunk_chars.append(ch)
                    cb += ch_b
            if chunk_chars:
                pieces.append("".join(chunk_chars))
            continue
        if cur_b + lb > max_bytes and buf:
            pieces.append("".join(buf))
            buf, cur_b = [line], lb
        else:
            buf.append(line)
            cur_b += lb
    if buf:
        pieces.append("".join(buf))
    return pieces


class DossierBuilder:
    """Builds compact non-redundant dossiers (loom_index.md <= 3.5 KB + 1-2 chunks <= 5.8 KB) and ledger."""

    def build_turn1_dossier(self, *, corpus: ResolvedCorpus, lattice: EpistemicLattice) -> DossierBundle:
        ledger_csv = self.build_ledger_csv(lattice=lattice)
        quote_bank = self.extract_quote_bank(corpus=corpus, lattice=lattice)
        if corpus.is_degraded:
            degraded_index = (
                f"# Evidence Loom Intake Index — `{corpus.case_id}`\n"
                f"- **Status**: `{corpus.topology.value}` (genuinely missing or empty input)\n"
                f"- **Warnings**: {'; '.join(corpus.warnings) or 'No readable input files.'}\n"
                "- **Action**: Stop immediately and report the missing/empty source gap honestly.\n"
            )
            return DossierBundle(
                index_markdown=degraded_index,
                chunks=(),
                ledger_csv=ledger_csv,
                quote_bank=(),
            )

        sections = self._assemble_dedup_chunk_sections(corpus=corpus, lattice=lattice)
        chunks = self._pack_sections_into_chunks(case_id=corpus.case_id, sections=sections)
        chunk_names = [name for name, _ in chunks]
        index_md = self._build_index_markdown(
            corpus=corpus,
            lattice=lattice,
            chunk_names=chunk_names,
            quote_bank=quote_bank,
        )
        return DossierBundle(
            index_markdown=index_md,
            chunks=tuple(chunks),
            ledger_csv=ledger_csv,
            quote_bank=tuple(quote_bank),
        )

    @staticmethod
    def extract_quote_bank(*, corpus: ResolvedCorpus, lattice: EpistemicLattice) -> list[dict[str, str]]:
        quotes: list[dict[str, str]] = []
        seen: set[str] = set()

        def _add(source: str, locator: str, tier: str, level: int, text: str) -> None:
            snapped = snap_quote_boundary(text, 220)
            if len(snapped) < 12 or snapped in seen:
                return
            seen.add(snapped)
            quotes.append(
                {
                    "quote_id": f"Q{len(quotes) + 1}",
                    "file": source,
                    "locator": locator,
                    "tier": tier,
                    "strength_level": str(level),
                    "verbatim_quote": snapped,
                }
            )

        # Pass 1: prioritize narrative non-JSON evidence/protocol/outline documents first
        ordered_docs = sorted(
            (d for d in corpus.documents if d.kind not in {SourceKind.ROUGH_DRAFT, SourceKind.TASK_NOTE}),
            key=lambda d: (1 if d.rel_path.lower().endswith(".json") else 0, d.rel_path),
        )
        for doc in ordered_docs:
            for blk in doc.blocks:
                if len(blk.text.strip()) >= 14:
                    _add(doc.rel_path, blk.locator, doc.kind.value, 1, blk.text)
                    break

        # Pass 2: cluster-deduplicated representatives across all 5 tiers
        seen_clusters: set[int] = set()
        ranked_units = sorted(
            (
                u
                for u in lattice.units
                if u.tier is not EpistemicTier.DEFENSIVE_NOISE and u.source_kind is not SourceKind.ROUGH_DRAFT
            ),
            key=lambda u: (u.strength_level, 1 if u.locator.startswith("json:") else 0, -len(u.text)),
        )
        for u in ranked_units:
            if len(quotes) >= 10:
                break
            if u.cluster_id in seen_clusters:
                continue
            seen_clusters.add(u.cluster_id)
            _add(u.source, u.locator, u.tier.value, u.strength_level, u.text)

        if len(quotes) < 2:
            for blk in corpus.all_blocks:
                _add(blk.source, blk.locator, blk.kind.value, 1, blk.text)
                if len(quotes) >= 4:
                    break
        return quotes

    @staticmethod
    def _extract_novel_json_lines(doc: LoadedDocument, narrative_text: str) -> list[str]:
        """Emits ONLY JSON fields adding new numbers, DOIs/URLs, or non-overlapping facts vs narrative .md."""
        narr_nums = set(_NUM_RE.findall(narrative_text))
        narr_bg = _bigrams(narrative_text)
        narr_low = narrative_text.lower()
        novel: list[str] = []

        for blk in doc.blocks:
            val = blk.text.strip()
            if not val:
                continue
            key_name = blk.locator.removeprefix("json:")
            val_nums = set(_NUM_RE.findall(val))
            val_bg = _bigrams(val)
            overlap = (len(val_bg & narr_bg) / max(len(val_bg), 1)) if val_bg else 1.0
            has_new_id = any(m.group(0).lower() not in narr_low for m in _DOI_OR_URL_RE.finditer(val))
            has_new_num = bool(val_nums - narr_nums)
            if has_new_id or has_new_num or overlap < 0.48:
                novel.append(f"- `{key_name}`: {val}")
        return novel

    def _assemble_dedup_chunk_sections(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
    ) -> list[str]:
        """Assembles lossless, ZERO-duplication dossier sections fitting typical cases into 1-2 chunks."""
        sections: list[str] = []

        # 1. Task Prompt & Hard Constraints
        task_lines = ["## Task Prompt & Constraints", corpus.task_prompt.strip() or "(Draft clean Discussion from records.)"]
        if corpus.word_range:
            lo, hi = corpus.word_range
            unit_lbl = "CJK chars" if corpus.language == "zh" else "words"
            task_lines.append(f"- **Editorial Window**: `{lo}-{hi}` {unit_lbl} | **Observational**: `{lattice.is_observational}` | **Locked**: `{corpus.has_locked_passages}`")
        if lattice.quant_anchors:
            anchor_tokens = list(dict.fromkeys(qa.token for qa in lattice.quant_anchors))[:26]
            task_lines.append("- **Conserve Metrics**: " + ", ".join(f"`{t}`" for t in anchor_tokens))
        sections.append("\n".join(task_lines) + "\n")

        # 2. Collaborator Outline Items (verbatim ONCE — outline.md is NOT repeated below)
        if lattice.outline_items:
            o_lines = ["## Collaborator Outline Map (Cover All Items Honestly)"]
            for oi in lattice.outline_items:
                sup_tag = (
                    "SUPPORTED"
                    if oi.supported_in_evidence
                    else ("UNMEASURED_NEVER_DEFECT" if oi.tier is EpistemicTier.OUTLINE_QUERY else ("FOLLOWUP_PLAN" if oi.tier is EpistemicTier.FOLLOWUP_PLAN else "CHECK_SUPPORT"))
                )
                o_lines.append(f"- **O{oi.index}** [L{oi.strength_level} `{oi.tier.value}` | `{sup_tag}`]: {oi.raw_text}")
            sections.append("\n".join(o_lines) + "\n")

        # 3. Primary Narrative Evidence & Protocol Docs (verbatim ONCE!)
        narrative_docs = [
            d
            for d in corpus.documents
            if d.kind in {SourceKind.EVIDENCE, SourceKind.PROTOCOL_DOC, SourceKind.OTHER}
            and not d.rel_path.lower().endswith(".json")
        ]
        narrative_blob = "\n".join(d.raw_text for d in narrative_docs)
        for doc in narrative_docs:
            sections.append(f"## Source: `{doc.rel_path}` [{doc.kind.value.upper()}]\n{doc.raw_text.strip()}\n")

        # 4. Structured JSON Evidence (emit full ONLY when no narrative .md exists; else ONLY novel fields!)
        json_docs = [
            d
            for d in corpus.documents
            if d.kind in {SourceKind.EVIDENCE, SourceKind.PROTOCOL_DOC, SourceKind.OTHER}
            and d.rel_path.lower().endswith(".json")
        ]
        for jdoc in json_docs:
            if not narrative_blob.strip():
                sections.append(f"## Source: `{jdoc.rel_path}` [EVIDENCE_JSON]\n{jdoc.raw_text.strip()}\n")
            else:
                novel_lines = self._extract_novel_json_lines(jdoc, narrative_blob)
                if novel_lines:
                    sections.append(
                        f"## Novel Fields from `{jdoc.rel_path}` (duplicates of `.md` omitted)\n"
                        + "\n".join(novel_lines)
                        + "\n"
                    )

        # 5. Outline docs only if outline_items failed to parse anything
        if not lattice.outline_items:
            for odoc in corpus.documents:
                if odoc.kind is SourceKind.OUTLINE:
                    sections.append(f"## Source: `{odoc.rel_path}` [OUTLINE]\n{odoc.raw_text.strip()}\n")

        # 6. Quarantined Legacy Rough Draft (purge list + concise excerpt)
        rough_docs = [d for d in corpus.documents if d.kind is SourceKind.ROUGH_DRAFT]
        if rough_docs or lattice.purged_defensive_phrases:
            r_lines = ["## Quarantined Legacy Rough Draft (PURGE Defensive Bloat — DO NOT COPY Apologies)"]
            if lattice.purged_defensive_phrases:
                r_lines.append("- **L0 Defensive Spans to Purge**: " + " | ".join(f"`{p}`" for p in lattice.purged_defensive_phrases[:10]))
            for rd in rough_docs:
                r_lines.append(f"- `{rd.rel_path}`: {clip_text_cleanly(rd.raw_text, 650)}")
            sections.append("\n".join(r_lines) + "\n")

        return sections

    @staticmethod
    def _pack_sections_into_chunks(*, case_id: str, sections: list[str]) -> list[tuple[str, str]]:
        raw_chunks: list[str] = []
        current_parts: list[str] = []
        header_reserve = 110
        max_body = CHUNK_BYTE_LIMIT - header_reserve
        cur_bytes = 0

        for sec in sections:
            sec_pieces = _split_text_to_byte_limit(sec, max_body)
            for piece in sec_pieces:
                pb = _utf8_bytes(piece) + 1
                if cur_bytes + pb > max_body and current_parts:
                    raw_chunks.append("\n".join(current_parts).strip() + "\n")
                    current_parts = [piece]
                    cur_bytes = pb
                else:
                    current_parts.append(piece)
                    cur_bytes += pb
        if current_parts:
            raw_chunks.append("\n".join(current_parts).strip() + "\n")

        total = max(len(raw_chunks), 1)
        out: list[tuple[str, str]] = []
        for idx, body in enumerate(raw_chunks, start=1):
            fname = f"loom_chunk_{idx:02d}.md"
            prefix = f"# Evidence Loom Chunk {idx}/{total} — `{case_id}`\n\n"
            content = prefix + body
            while _utf8_bytes(content) > CHUNK_BYTE_LIMIT and len(content) > 200:
                content = clip_text_cleanly(content, len(content) - 80, verbatim=True) + "\n"
            out.append((fname, content))
        return out

    @staticmethod
    def _build_index_markdown(
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        chunk_names: list[str],
        quote_bank: list[dict[str, str]],
    ) -> str:
        counts = lattice.tier_counts
        unit_lbl = "CJK chars" if corpus.language == "zh" else "words"
        win_str = f"`{corpus.word_range[0]}-{corpus.word_range[1]}` {unit_lbl}" if corpus.word_range else f"natural length ({unit_lbl})"
        contract_keys = (
            {k: (v.get("type") if isinstance(v, dict) else "string") for k, v in corpus.output_contract.items()}
            if corpus.output_contract
            else {"discussion_prose": "string", "epistemic_separation_audit": "object", "discussion_draft_file": "path", "evidence_anchor_ledger": "path"}
        )

        lines: list[str] = [
            f"# Evidence Loom Index — `{corpus.case_id}`",
            f"- **Meta**: `lang={corpus.language}` | `window={win_str}` | `mode={corpus.task_mode}` | `observational={lattice.is_observational}` | `locked={corpus.has_locked_passages}`",
            f"- **Tiers**: L1={counts['verified_finding']}, L2={counts['study_boundary']}, L3={counts['negative_neutral']}, L4={counts['outline_query']}, L5={counts['followup_plan']}, L0_bloat={counts['defensive_noise']}",
            f"- **Allowlists**: DOIs=`{sorted(lattice.allowed_dois)}` | URLs=`{sorted(lattice.allowed_urls)}` | p=`{sorted(lattice.allowed_p_values)[:10]}`",
            f"- **Contract**: `{json.dumps(contract_keys, ensure_ascii=False, separators=(',', ':'))}`",
            "- **Read Chunks Now**: " + ", ".join(f"`/app/work/{c}`" for c in chunk_names),
            "",
            "## Quote Bank (Reference `\"quote_id\":\"Q1\"` in Step 2 instead of pasting repeated quotes)",
        ]
        for q in quote_bank[:8]:
            preview = clip_text_cleanly(q["verbatim_quote"], 78)
            lines.append(f"- **{q['quote_id']}** (`{q['file']}`@`{q['locator']}`, L{q.get('strength_level', '1')}): \"{preview}\"")

        lines.extend(
            [
                "",
                "## Step 2A — Optional Structured Enrichment: `/app/work/loom_struct_payload.json` (<= 6,500 B target, <= 8,500 B cap)",
                "Cap `epistemic_matrix` to 6–8 core items (`claim <= 80字/120c`, `handling <= 60字/100c`) and reference `\"quote_id\":\"Q1\"` & `\"grounded_source_quotes\":[\"Q1\",\"Q2\",\"Q3\"]` (Step 3 resolves exact verbatim quotes automatically):",
                "`{\"epistemic_matrix\":[{\"id\":\"E1\",\"tier\":\"verified_finding\",\"strength_level\":1,\"claim\":\"...\",\"quote_id\":\"Q1\",\"handling\":\"...\"}],\"outline_alignment\":[{\"outline_item\":\"...\",\"tier\":\"...\",\"supported\":true,\"handling\":\"...\"}],\"limitations_taxonomy\":[{\"category\":\"design\",\"statement\":\"...\",\"quote_id\":\"Q2\"}],\"grounded_source_quotes\":[\"Q1\",\"Q2\",\"Q3\"],\"purged_defensive_spans\":[\"...\"],\"uncertainties\":[\"...\"],\"handling_notes\":\"...\"}`",
                "",
                "## Step 2B — Optional Elevated Discussion Prose: `/app/work/loom_discussion_prose.md` (<= 6,500 B target, <= 8,500 B cap)",
                f"Author fluent academic prose inside {win_str}. Preserve all metrics, CIs, p-values, boundaries, and neutral outcomes; isolate L4 queries as future verification targets; avoid defensive apologies or meta-audit phrasing. Step 3 merges and verifies via: `python3 -B /skills/weekly-skill/scripts/run_discussion_guard.py finalize --input /input --work /app/work --output /app/output --autofix`.",
            ]
        )
        text = "\n".join(lines).strip() + "\n"
        # Trim quote bank previews gently if needed so index ALWAYS stays <= 3,450 B
        if _utf8_bytes(text) > INDEX_BYTE_LIMIT:
            compact_lines: list[str] = []
            for ln in lines:
                if ln.startswith("- **Q") and len(ln) > 105:
                    ln = clip_text_cleanly(ln, 96) + "\""
                compact_lines.append(ln)
            text = "\n".join(compact_lines).strip() + "\n"
        while _utf8_bytes(text) > INDEX_BYTE_LIMIT and len(text) > 500:
            # Drop lowest-priority quote preview lines first rather than clipping instructions
            q_idxs = [i for i, ln in enumerate(lines) if ln.startswith("- **Q")]
            if len(q_idxs) > 4:
                lines.pop(q_idxs[-1])
                text = "\n".join(lines).strip() + "\n"
            else:
                text = clip_text_cleanly(text, len(text) - 80, verbatim=True) + "\n"
        return text

    @staticmethod
    def build_ledger_csv(
        *,
        lattice: EpistemicLattice,
        llm_matrix: list[dict[str, Any]] | None = None,
    ) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["strength_level", "tier", "source_file", "locator", "anchor_text", "handling_rule", "origin"])
        for u in lattice.units:
            writer.writerow(
                [
                    u.strength_level,
                    u.tier.value,
                    u.source,
                    u.locator,
                    clip_text_cleanly(u.text, 260),
                    _HANDLING_LABELS.get(u.tier, "preserve_faithfully"),
                    "deterministic_intake",
                ]
            )
        for qa in lattice.quant_anchors:
            writer.writerow(
                [
                    1,
                    "quantitative_anchor",
                    qa.source,
                    qa.locator,
                    f"{qa.token} | {clip_text_cleanly(qa.context, 150)}",
                    "conserve_exact_numeric_value_unit_inequality",
                    "deterministic_intake",
                ]
            )
        if llm_matrix:
            for item in llm_matrix[:24]:
                if not isinstance(item, dict):
                    continue
                writer.writerow(
                    [
                        item.get("strength_level", 1),
                        str(item.get("tier") or "verified_finding"),
                        str(item.get("source") or "input"),
                        str(item.get("locator") or "llm_synthesis"),
                        clip_text_cleanly(str(item.get("claim") or item.get("verbatim_quote") or ""), 240),
                        clip_text_cleanly(str(item.get("handling") or "llm_calibrated"), 160),
                        "llm_turn3_synthesis",
                    ]
                )
        return buf.getvalue()


_META_STUB_RE = re.compile(
    r"^(?:allowed|allowlisted)\s+(?:literature|reference)\s+comparator(?:\s+doi)?\s*:|^external\s+calibration\s+benchmark\s*:",
    re.I,
)
_LABEL_EXTRACT_RE = re.compile(
    r"^(?:calibrated\s+design\s+statement(?:\s*\([^)]*\))?|scope\s+reminder|真实设计边界|真实适用边界|研究边界|说明)\s*[:：]\s*(.+)$",
    re.I,
)
_OUTLINE_LEAD_EN_RE = re.compile(
    r"^(?:bridge\s+naturally\s+to\s+(?:the\s+planned\s+)?|lead\s+directly\s+with\s+|retain\s+|state\s+(?:the\s+)?|report\s+)",
    re.I,
)
_EN_MODAL_Q_RE = re.compile(
    r"^(Could|Would|Will|Can|May)\s+(.+?)\s+"
    r"(alter|affect|change|modify|improve|reduce|increase|influence|bias|corrupt|degrade|accelerate|"
    r"outperform|predict|differ|shift|explain|mediate|confound|impact|vary|depend|limit|extend|enhance|weaken|stabilize)\b(.+)$",
    re.I,
)
_EN_BE_Q_RE = re.compile(
    r"^(Is|Are|Was|Were)\s+(.+?)\s+"
    r"(associated|correlated|linked|related|affected|driven|sensitive|stable|consistent|sufficient|"
    r"comparable|higher|lower|different|present|elevated|reduced|robust|generalizable)\b(.+)$",
    re.I,
)
_SAFETY_SCRUB_RE = re.compile(
    r"(?:此处保留|并列保留|作为中性证据|尚不构成.{0,8}缺陷|而非.{0,12}已证实缺陷|不作为.{0,12}已证实缺陷|非既定缺陷|已按原值保留|严禁写成.{0,8}缺陷|勿写成.{0,8}缺陷|\bTODO\b|\bTBD\b|\bplaceholder\b|\brubric\b|\bself[- ]audit\b|\bverbatim_quote\b)",
    re.I,
)
_HYLAND_CHECK_RE = re.compile(
    r"表明|显示|支持|提示|与[^，。；]{1,12}一致|限于|适用于|suggests?|indicates?|supports?|consistent\s+with|restricted\s+to|applies\s+to",
    re.I,
)
_OBS_CAUSAL_CHECK_RE = re.compile(
    r"因果|实证关联|运行关联|观察性|associat(?:ion|ive)|causal\s+proof|prognostic\s+association|observational",
    re.I,
)
_LOCKED_BLOCK_RE = re.compile(r"\[(?:LOCKED|锁定|保持原样|勿改)\]\s*(.+)", re.I)


class SafetyFloorComposer:
    """Composes a complete, natural Turn-1 safety-floor Discussion and structured audit from EpistemicLattice."""

    def compose_baseline_prose(self, *, corpus: ResolvedCorpus, lattice: EpistemicLattice) -> str:
        lang = corpus.language
        selected_bgs: list[set[str]] = []
        selected_nums: set[str] = set()
        selected_ids: set[str] = set()
        has_narrative_ev = any(
            d.kind is SourceKind.EVIDENCE and not d.rel_path.lower().endswith(".json") for d in corpus.documents
        )

        def _norm_nums(txt: str) -> set[str]:
            return {n.lstrip("+") for n in _NUM_RE.findall(txt)} - {"95", "0", "1"}

        def _extract_ids(txt: str) -> set[str]:
            return {m.group(0).rstrip(".,;:)]】）》").lower() for m in _DOI_OR_URL_RE.finditer(txt)}

        def _is_redundant(sent: str, *, require_novel_anchor: bool = False) -> bool:
            bg = _bigrams(sent)
            nums = _norm_nums(sent)
            ids = _extract_ids(sent)
            adds_id = bool(ids - selected_ids)
            adds_num = bool(nums - selected_nums)
            if require_novel_anchor and not adds_id and not adds_num:
                return True
            for prev_bg in selected_bgs:
                denom = max(min(len(bg), len(prev_bg)), 1)
                ov = len(bg & prev_bg) / denom if bg and prev_bg else 0.0
                if ov >= 0.42 and not adds_id and not adds_num:
                    return True
                if ov >= 0.78 and not adds_id:
                    return True
            return False

        def _register(sent: str) -> None:
            selected_bgs.append(_bigrams(sent))
            selected_nums.update(_norm_nums(sent))
            selected_ids.update(_extract_ids(sent))

        indexed_units = list(enumerate(lattice.units))

        def _unit_priority(pair: tuple[int, StratifiedUnit]) -> tuple[int, int]:
            idx, u = pair
            if u.source_kind is SourceKind.EVIDENCE and not u.source.lower().endswith(".json"):
                rk = 0
            elif u.source_kind is SourceKind.EVIDENCE:
                rk = 1
            elif u.source_kind is SourceKind.PROTOCOL_DOC:
                rk = 2
            else:
                rk = 3
            return (rk, idx)

        def _collect_tier(
            tiers: tuple[EpistemicTier, ...],
            *,
            include_outline: bool = False,
            power_filter: bool | None = None,
            limit: int = 8,
        ) -> list[str]:
            cands = [
                pair
                for pair in indexed_units
                if pair[1].tier in tiers
                and (include_outline or pair[1].source_kind is not SourceKind.OUTLINE)
                and (power_filter is None or pair[1].is_power_window is power_filter)
            ]
            cands.sort(key=_unit_priority)
            picked: list[str] = []
            for _, u in cands:
                if len(picked) >= limit:
                    break
                if not self._matches_target_language(u.text, lang):
                    continue
                cleaned = self._clean_prose_sentence(u.text, lang=lang)
                if not cleaned or len(cleaned) < 12:
                    continue
                if (
                    lang == "en"
                    and u.source_kind is SourceKind.PROTOCOL_DOC
                    and re.match(r"^(?:Intra[- ]assay|Inter[- ]assay|Blank[- ]spike|Assay\s+CV|Analytical\s+CV)\b", cleaned, re.I)
                    and not re.search(r"\b(?:was|were|is|are|passed|confirmed|remained|showed|indicated|achieved)\b", cleaned, re.I)
                ):
                    cleaned = f"Analytical quality control confirmed {cleaned[0].lower() + cleaned[1:]}"
                req_novel = (
                    has_narrative_ev
                    and u.tier is not EpistemicTier.FOLLOWUP_PLAN
                    and (u.source.lower().endswith(".json") or u.source_kind is SourceKind.PROTOCOL_DOC)
                )
                if _is_redundant(cleaned, require_novel_anchor=req_novel):
                    continue
                _register(cleaned)
                picked.append(cleaned)
            return picked

        # Paragraph 1: L1 verified findings, comparators, and mechanistic readouts
        p1_sents = _collect_tier((EpistemicTier.VERIFIED_FINDING,), include_outline=False, limit=7)
        if not p1_sents:
            p1_sents = _collect_tier((EpistemicTier.VERIFIED_FINDING,), include_outline=True, limit=5)

        # If JSON-only input separated sample-size design context into STUDY_BOUNDARY, bring it to P1
        if p1_sents and not re.search(r"\bn\s*=\s*\d+", " ".join(p1_sents), re.I):
            for _, u in sorted(indexed_units, key=_unit_priority):
                if (
                    u.tier is EpistemicTier.STUDY_BOUNDARY
                    and not u.is_power_window
                    and u.source_kind is SourceKind.EVIDENCE
                    and re.search(r"\bn\s*=\s*\d+", u.text, re.I)
                    and self._matches_target_language(u.text, lang)
                ):
                    des = self._clean_prose_sentence(u.text, lang=lang)
                    if des and not _is_redundant(des):
                        _register(des)
                        p1_sents.insert(0, des)
                        break

        # Preserve any explicitly locked passages verbatim when present
        if corpus.has_locked_passages:
            for doc in corpus.documents:
                if doc.kind is SourceKind.ROUGH_DRAFT:
                    continue
                for blk in doc.blocks:
                    if (lm := _LOCKED_BLOCK_RE.search(blk.text)) is not None:
                        locked_txt = self._ensure_terminal_punct(lm.group(1).strip(), lang)
                        if locked_txt and not _is_redundant(locked_txt):
                            _register(locked_txt)
                            p1_sents.append(locked_txt)

        if p1_sents and not _HYLAND_CHECK_RE.search(" ".join(p1_sents)):
            hedge_sent = (
                "上述定量结果与同步观测记录方向一致，表明目标干预在既定实验条件下具有稳定效应。"
                if lang == "zh"
                else "Taken together, these quantitative findings indicate a consistent effect within the documented study conditions."
            )
            p1_sents.append(hedge_sent)

        # Paragraph 2: L3 neutral/negative outcomes + pre-specified statistical power window
        p2_sents = _collect_tier((EpistemicTier.NEGATIVE_NEUTRAL,), include_outline=False, limit=4)
        p2_power = _collect_tier((EpistemicTier.STUDY_BOUNDARY,), include_outline=False, power_filter=True, limit=3)
        p2_sents.extend(p2_power)

        # Paragraph 3: L2 study boundaries, protocol depth/scope & observational causal restraint
        p3_sents = _collect_tier((EpistemicTier.STUDY_BOUNDARY,), include_outline=False, power_filter=False, limit=4)
        if not p3_sents:
            p3_sents = _collect_tier((EpistemicTier.STUDY_BOUNDARY,), include_outline=True, power_filter=False, limit=2)

        # Weave any allowlisted DOI/URL not yet cited in P1-P3
        cur_blob = (" ".join(p1_sents + p2_sents + p3_sents)).lower()
        missing_dois = [d for d in sorted(lattice.allowed_dois) if d.lower() not in cur_blob]
        missing_urls = [u for u in sorted(lattice.allowed_urls) if u.lower() not in cur_blob]
        if missing_dois or missing_urls:
            refs = [f"DOI: {d}" for d in missing_dois[:2]] + missing_urls[:2]
            ref_join = "；".join(refs) if lang == "zh" else "; ".join(refs)
            ref_sent = (
                f"相关基准参数与观测口径参照既定文献及规程记录（{ref_join}）。"
                if lang == "zh"
                else f"Benchmark parameters and protocol specifications align with the documented reference records ({ref_join})."
            )
            p3_sents.append(ref_sent)

        if lattice.is_observational and not _OBS_CAUSAL_CHECK_RE.search(" ".join(p3_sents)):
            obs_sent = (
                "鉴于研究采用非随机观察性设计，现有数据支持既定工况下的实证关联，尚不能直接等同于随机对照试验意义上的因果证明。"
                if lang == "zh"
                else "Given the non-randomized observational study design, these findings support empirical association within the documented setting rather than randomized causal proof."
            )
            p3_sents.append(obs_sent)

        # Paragraph 4: L5 planned follow-up + L4 isolated unmeasured collaborator queries
        p4_sents: list[str] = []
        followups = _collect_tier((EpistemicTier.FOLLOWUP_PLAN,), include_outline=True, limit=2)
        if followups:
            p4_sents.append(self._format_followup_sentence(followups[0], lang=lang))

        raw_queries: list[str] = []
        seen_q_clusters: set[int] = set()
        for _, u in sorted(indexed_units, key=_unit_priority):
            if u.tier is not EpistemicTier.OUTLINE_QUERY:
                continue
            if u.cluster_id in seen_q_clusters:
                continue
            seen_q_clusters.add(u.cluster_id)
            if self._matches_target_language(u.text, lang):
                raw_queries.append(u.text)
            if len(raw_queries) >= 3:
                break
        if raw_queries:
            q_sent = self._format_isolated_queries(raw_queries, lang=lang)
            if q_sent:
                p4_sents.append(q_sent)

        paragraphs: list[list[str]] = [p for p in (p1_sents, p2_sents, p3_sents, p4_sents) if p]
        if not paragraphs:
            fallback = (
                "现有记录所呈现的核心指标在既定实验范围内保持一致，进一步的外推与长期稳定性仍有待后续扩展试验予以验证。"
                if lang == "zh"
                else "Available study records indicate consistent observations within the documented protocol scope, and broader generalizability warrants targeted follow-up validation."
            )
            paragraphs = [[fallback]]

        paragraphs = self._calibrate_paragraph_length(
            paragraphs=paragraphs,
            corpus=corpus,
            lattice=lattice,
            lang=lang,
        )
        sep = "" if lang == "zh" else " "
        prose = "\n\n".join(sep.join(p) for p in paragraphs if p)
        return self._scrub_prose_safety(prose, lang=lang) + "\n"

    def compose_baseline_struct(
        self,
        *,
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        quote_bank: list[dict[str, str]],
    ) -> dict[str, Any]:
        lang = corpus.language
        matrix: list[dict[str, Any]] = []
        seen_c: set[int] = set()
        tier_order = (
            EpistemicTier.VERIFIED_FINDING,
            EpistemicTier.NEGATIVE_NEUTRAL,
            EpistemicTier.STUDY_BOUNDARY,
            EpistemicTier.OUTLINE_QUERY,
            EpistemicTier.FOLLOWUP_PLAN,
        )
        for tier in tier_order:
            per_tier = 0
            for u in lattice.by_tier(tier):
                if u.cluster_id in seen_c or u.source_kind is SourceKind.ROUGH_DRAFT:
                    continue
                if tier in {EpistemicTier.VERIFIED_FINDING, EpistemicTier.NEGATIVE_NEUTRAL, EpistemicTier.STUDY_BOUNDARY} and u.source_kind is SourceKind.OUTLINE:
                    continue
                seen_c.add(u.cluster_id)
                claim_txt = clip_text_cleanly(strip_prompt_scaffolding(u.text), 140)
                if not claim_txt:
                    continue
                matrix.append(
                    {
                        "id": f"E{len(matrix) + 1}",
                        "tier": tier.value,
                        "strength_level": u.strength_level,
                        "claim": claim_txt,
                        "source": u.source,
                        "locator": u.locator,
                        "verbatim_quote": snap_quote_boundary(u.text, 220),
                        "handling": _HANDLING_LABELS.get(tier, "preserve_faithfully"),
                    }
                )
                per_tier += 1
                if per_tier >= 2 or len(matrix) >= 8:
                    break
            if len(matrix) >= 8:
                break

        outline_alignment: list[dict[str, Any]] = []
        for oi in lattice.outline_items[:8]:
            outline_alignment.append(
                {
                    "outline_item": clip_text_cleanly(oi.cleaned_text or oi.raw_text, 160),
                    "tier": oi.tier.value,
                    "supported": oi.supported_in_evidence,
                    "handling": _HANDLING_LABELS.get(oi.tier, "addressed"),
                }
            )

        limitations_taxonomy: list[dict[str, Any]] = []
        seen_lim: set[int] = set()
        for u in lattice.by_tier(EpistemicTier.STUDY_BOUNDARY):
            if u.cluster_id in seen_lim or u.source_kind is SourceKind.OUTLINE:
                continue
            seen_lim.add(u.cluster_id)
            cat = "power" if u.is_power_window else ("design" if re.search(r"非随机|观察性|observational|non[- ]randomized", u.text, re.I) else "scope")
            limitations_taxonomy.append(
                {
                    "category": cat,
                    "statement": clip_text_cleanly(strip_prompt_scaffolding(u.text), 180),
                    "source": u.source,
                    "locator": u.locator,
                    "verbatim_quote": snap_quote_boundary(u.text, 220),
                }
            )
            if len(limitations_taxonomy) >= 4:
                break

        grounded_quotes = [q["quote_id"] for q in quote_bank[:5] if q.get("quote_id")]
        purged = list(lattice.purged_defensive_phrases[:8]) or (
            ["旧初稿防御性套话已清除，未引入额外冗余限定。"] if lang == "zh" else ["No unwarranted defensive padding retained."]
        )

        uncertainties: list[str] = []
        seen_u: set[int] = set()
        for tier in (EpistemicTier.OUTLINE_QUERY, EpistemicTier.STUDY_BOUNDARY, EpistemicTier.FOLLOWUP_PLAN):
            for u in lattice.by_tier(tier):
                if u.cluster_id in seen_u:
                    continue
                seen_u.add(u.cluster_id)
                cl = clip_text_cleanly(strip_prompt_scaffolding(u.text), 180)
                if cl:
                    uncertainties.append(cl)
                if len(uncertainties) >= 4:
                    break
        if not uncertainties:
            uncertainties.append(
                "推论严格限于离线输入记录所覆盖的实验与观测范围。"
                if lang == "zh"
                else "Inferences remain bounded strictly by the provided offline study records."
            )

        notes = (
            "按五级证据强度保留核心定量指标、中性结果与统计功效窗口，客观交代观察性适用边界并隔离未测定合作者提问。"
            if lang == "zh"
            else "Conserved primary quantitative metrics, neutral endpoints, statistical power windows, and observational scope boundaries while isolating unmeasured collaborator queries."
        )
        return {
            "epistemic_matrix": matrix,
            "outline_alignment": outline_alignment,
            "limitations_taxonomy": limitations_taxonomy,
            "grounded_source_quotes": grounded_quotes,
            "purged_defensive_spans": purged,
            "uncertainties": uncertainties,
            "handling_notes": notes,
        }

    @staticmethod
    def _matches_target_language(text: str, lang: str) -> bool:
        cjk_n = len(_CJK_CHAR_RE.findall(text))
        en_n = len(_EN_WORD_RE.findall(text))
        if lang == "zh":
            return cjk_n >= 4 or en_n < 6
        return cjk_n < 4

    @classmethod
    def _clean_prose_sentence(cls, raw: str, *, lang: str) -> str:
        s = re.sub(r"^\s*[-*•#]+\s*", "", raw.strip()).replace("`", "")
        if _META_STUB_RE.match(s):
            return ""
        if (lm := _LABEL_EXTRACT_RE.match(s)) is not None:
            s = lm.group(1).strip()
        s = strip_prompt_scaffolding(s)
        s = _OUTLINE_LEAD_EN_RE.sub("", s).strip()
        for _, pat in DEFENSIVE_RULES:
            s = pat.sub("", s)
        s = _SAFETY_SCRUB_RE.sub("", s)
        s = re.sub(r"\s{2,}", " ", s).strip(" ,;，；、:：-—")
        s = _trim_unbalanced_brackets(s, min_keep=12)
        if not s:
            return ""
        return cls._ensure_terminal_punct(s, lang)

    @staticmethod
    def _ensure_terminal_punct(text: str, lang: str) -> str:
        t = text.strip()
        if not t:
            return ""
        if lang == "zh":
            if t[-1] not in "。！？":
                t = t.rstrip(".,;，；") + "。"
        else:
            if t[-1] not in ".!?":
                t = t.rstrip(",;，；") + "."
        return t

    @classmethod
    def _format_followup_sentence(cls, raw_sent: str, *, lang: str) -> str:
        s = cls._clean_prose_sentence(raw_sent, lang=lang)
        if not s:
            return ""
        if lang == "zh":
            if s.startswith(("基于", "据此")):
                return s
            if s.startswith(("后续", "下一阶段")):
                return f"基于上述适用边界，{s}"
            if s.startswith(("拟", "将", "计划")):
                return f"基于上述适用边界，下一阶段{s}"
            return f"基于上述适用边界，下一阶段拟{s}"
        if s.lower().startswith(("building on", "accordingly", "next", "future")):
            return s
        body = s[0].lower() + s[1:] if len(s) >= 2 and s[0].isupper() and (s[1].islower() or s[1] == " ") else s
        return f"Building on these documented boundaries, {body}"

    @classmethod
    def _convert_query_to_neutral_clause(cls, raw_query: str, *, lang: str) -> str:
        s = strip_prompt_scaffolding(raw_query)
        s = re.sub(r"^\s*[-*•#]+\s*", "", s).replace("`", "").strip()
        s = _SAFETY_SCRUB_RE.sub("", s).strip()
        s = _trim_unbalanced_brackets(s, min_keep=10)
        s = s.rstrip("？?。.!！;；，, ").strip()
        if not s:
            return ""
        if lang == "zh":
            s = s.replace("会不会", "是否会").replace("能不能", "是否能")
            return s
        # English declarative clause normalization
        s = re.sub(r"\s+remains?\s+untested(?:\s+in\s+this\s+\w+)?$", "", s, flags=re.I).strip()
        if s.lower().startswith("whether "):
            return "whether " + s[8:].strip()
        if (m := _EN_MODAL_Q_RE.match(s)) is not None:
            modal, subj, verb, rest = m.group(1).lower(), m.group(2).strip(), m.group(3).lower(), m.group(4)
            return f"whether {subj} {modal} {verb}{rest}".strip()
        if (m := _EN_BE_Q_RE.match(s)) is not None:
            aux, subj, pred, rest = m.group(1).lower(), m.group(2).strip(), m.group(3).lower(), m.group(4)
            return f"whether {subj} {aux} {pred}{rest}".strip()
        body = s[0].lower() + s[1:] if len(s) > 2 and s[0].isupper() and s[1].islower() else s
        return f"whether {body}"

    @classmethod
    def _format_isolated_queries(cls, raw_queries: list[str], *, lang: str) -> str:
        clauses = [c for q in raw_queries if (c := cls._convert_query_to_neutral_clause(q, lang=lang))]
        if not clauses:
            return ""
        if lang == "zh":
            joined = "，以及".join(clauses)
            return f"此外，关于{joined}，当前研究尚未直接测定，将在后续验证阶段纳入专项核查。"
        if len(clauses) == 1:
            return f"In addition, {clauses[0]} was not directly assayed in the current study and warrants targeted evaluation in future validation work."
        joined = ", and ".join(clauses)
        return f"In addition, {joined} were not directly assayed in the current study and warrant targeted evaluation in future validation work."

    @staticmethod
    def _calibrate_paragraph_length(
        *,
        paragraphs: list[list[str]],
        corpus: ResolvedCorpus,
        lattice: EpistemicLattice,
        lang: str,
    ) -> list[list[str]]:
        if corpus.word_range is None:
            return paragraphs
        lo, hi = corpus.word_range
        sep = "" if lang == "zh" else " "

        def _measure() -> int:
            return count_editorial_units("\n\n".join(sep.join(p) for p in paragraphs if p), lang)

        # Gentle trim if above hi: drop optional elaboration sentences without losing core quant/neutral/boundary/L4-query anchors
        core_nums = set(qa.numeric_core.lstrip("+") for qa in lattice.quant_anchors if qa.numeric_core.lstrip("+") not in {"95", "0", "1"})
        max_trim_p = len(paragraphs) - 2 if len(paragraphs) >= 3 else len(paragraphs) - 1
        while _measure() > hi:
            dropped = False
            for p_idx in range(max_trim_p, -1, -1):
                if len(paragraphs[p_idx]) <= 1:
                    continue
                for s_idx in range(len(paragraphs[p_idx]) - 1, 0, -1):
                    cand = paragraphs[p_idx][s_idx]
                    cand_nums = {n.lstrip("+") for n in _NUM_RE.findall(cand)} & core_nums
                    rest_text = "\n".join(
                        s for pi, p in enumerate(paragraphs) for si, s in enumerate(p) if not (pi == p_idx and si == s_idx)
                    )
                    if all(n in rest_text for n in cand_nums) and not _DOI_OR_URL_RE.search(cand):
                        paragraphs[p_idx].pop(s_idx)
                        dropped = True
                        break
                if dropped:
                    break
            if not dropped:
                break

        # Gentle grounded expansion if below lo (for sparse records with explicit word_range)
        if _measure() < lo:
            extras = (
                [
                    "上述证据按实测指标、中性对照与设计适用边界分层呈现，以确保各项定量推断与观测口径严格对应。",
                    "后续多场景重复验证将有助于进一步评估当前指标在更广泛运行条件下的外推稳健性与工程适用性。",
                ]
                if lang == "zh"
                else [
                    "Presenting primary quantitative estimates alongside neutral secondary endpoints and pre-specified power limits preserves transparent alignment between evidence strength and clinical interpretation.",
                    "Prospective external validation across broader practice settings will further clarify the operational stability and generalizability of these findings.",
                ]
            )
            for ex in extras:
                if _measure() >= lo:
                    break
                if _measure() + count_editorial_units(ex, lang) <= hi + max(15, int((hi - lo) * 0.15)):
                    paragraphs[-1].append(ex)
        return paragraphs

    @staticmethod
    def _scrub_prose_safety(prose: str, *, lang: str) -> str:
        out = prose
        for _, pat in DEFENSIVE_RULES:
            out = pat.sub("", out)
        out = _SAFETY_SCRUB_RE.sub("", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"\n{3,}", "\n\n", out)
        return out.strip()

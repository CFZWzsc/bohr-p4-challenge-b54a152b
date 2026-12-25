"""Epistemic material indexer separating facts, empirical boundaries, outline questions, and defensive boilerplate."""

from __future__ import annotations

import csv
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterator

try:
    import fitz  # type: ignore
    try:
        fitz.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
except ImportError:
    fitz = None  # type: ignore

try:
    from pypdf import PdfReader  # type: ignore
except ImportError:
    PdfReader = None  # type: ignore


WORD_XML_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
IGNORED_CONTROL_NAMES = frozenset(
    {"case.json", "input.json", "task.md", "prompt.md", "instructions.md", "desktop.ini", "thumbs.db"}
)
SUPPORTED_EXTENSIONS = frozenset({".json", ".md", ".txt", ".csv", ".tsv", ".docx", ".pdf", ".tex", ".rst"})


class EpistemicTier(str, Enum):
    ESTABLISHED_FACT = "established_fact"
    GENUINE_BOUNDARY = "genuine_boundary"
    OUTLINE_QUESTION = "outline_question"
    DEFENSIVE_BOILERPLATE = "defensive_boilerplate"


class MaterialRole(str, Enum):
    EVIDENCE = "evidence"
    OUTLINE = "outline"
    ROUGH_DRAFT = "rough_draft"


@dataclass(frozen=True, slots=True)
class PatternRule:
    tag: str
    regex: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class TextChunk:
    rel_path: str
    role: MaterialRole
    anchor_id: str
    body: str

    def to_record(self) -> dict[str, str]:
        return {
            "rel_path": self.rel_path,
            "role": self.role.value,
            "anchor_id": self.anchor_id,
            "body": self.body,
        }


@dataclass(frozen=True, slots=True)
class ExtractedCue:
    tier: EpistemicTier
    rel_path: str
    anchor_id: str
    snippet: str
    rule_tag: str = ""

    def to_record(self) -> dict[str, str]:
        return asdict(self)


@dataclass(slots=True)
class IndexedCorpus:
    case_id: str
    source_root: str
    task_brief: str
    word_budget_hint: str
    output_contract: dict[str, Any]
    source_files: list[str]
    chunks: list[TextChunk]
    cues_by_tier: dict[str, list[dict[str, str]]]
    permitted_pvalues: list[str]
    permitted_dois: list[str]
    parse_notices: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "source_root": self.source_root,
            "task_brief": self.task_brief,
            "word_budget_hint": self.word_budget_hint,
            "output_contract": self.output_contract,
            "source_files": self.source_files,
            "chunk_count": len(self.chunks),
            "chunks": [c.to_record() for c in self.chunks[:500]],
            "cues_by_tier": self.cues_by_tier,
            "permitted_pvalues": self.permitted_pvalues,
            "permitted_dois": self.permitted_dois,
            "parse_notices": self.parse_notices,
        }


METRIC_TOKEN_PATTERN = re.compile(
    r"(?:\bn\s*=\s*\d[\d,]*|"
    r"\bp\s*[<=>]\s*0?\.\d+|"
    r"95%\s*(?:CI|置信区间)[^,;。\n]{0,40}|"
    r"\b\d+(?:\.\d+)?\s*(?:±\s*\d+(?:\.\d+)?)?\s*"
    r"(?:%|Barrer|bar|kPa|MPa|kWh/m3|g/L|mg/L|mmol/L|mM|uM|mL|L|°C|h|hr|min|days?|weeks?|months?|years?|倍|例|株|批|片|次|个))",
    re.IGNORECASE,
)
PVALUE_PATTERN = re.compile(r"\bp\s*[<=>]\s*(0?\.\d+)\b", re.IGNORECASE)
DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
WORD_RANGE_PATTERN = re.compile(r"(\d{2,4}\s*[-–—~至]\s*\d{2,4}\s*(?:字|words?))", re.IGNORECASE)

EMPIRICAL_BOUNDARY_PATTERN = re.compile(
    r"(?:局限|边界|适用范围|仅在|仅覆盖|放大验证|非随机|样本量|统计功效|功效|效应范围|"
    r"阴性结果|中性结果|未见(?:统计学)?显著|无统计学差异|未呈现统计学显著|受限于|塑化|封装|"
    r"limitation|non-random|negative\s+result|neutral\s+result|not\s+significant|"
    r"statistical\s+power|scale-up|scope\s+boundary|bench-scale|underpowered)",
    re.IGNORECASE,
)
OUTLINE_INQUIRY_PATTERN = re.compile(
    r"(?:待核实|待确认|未报告|未测定|未测|会不会|是否可能|猜想|假设|推测|未验证|"
    r"后续工作|下一步|未来工作|下一阶段|专项验证|"
    r"unverified|unreported|unmeasured|open\s+question|tentative|future\s+work|next\s+step|speculat)",
    re.IGNORECASE,
)

BOILERPLATE_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        "zh_apologetic_disclaimer",
        re.compile(
            r"(?:尽管本研究存在诸多(?:不可避免的)?局限|"
            r"不得不承认(?:的是)?|"
            r"不可否认的是|"
            r"令人遗憾的是本研究未能|"
            r"坦率地说本研究存在明显不足|"
            r"必须极其谨慎地看待(?:上述)?(?:初步)?发现)",
            re.IGNORECASE,
        ),
    ),
    PatternRule(
        "zh_double_hedge_retreat",
        re.compile(
            r"(?:可能存在某种尚未(?:完全)?阐明的潜在混杂|"
            r"尚难以得出任何确切结论|"
            r"或将在一定程度上可能削弱本研究全部结论|"
            r"或许在一定程度上难以完全排除各种未知因素)",
            re.IGNORECASE,
        ),
    ),
    PatternRule(
        "en_apologetic_boilerplate",
        re.compile(
            r"(?:we\s+must\s+cautiously\s+acknowledge\s+(?:numerous|many|several)\s+limitations|"
            r"unfortunately\s+this\s+study\s+suffers\s+from\s+(?:numerous|multiple)\s+flaws|"
            r"it\s+cannot\s+be\s+ruled\s+out\s+that\s+unknown\s+confounders\s+invalidate|"
            r"admittedly\s+our\s+findings\s+are\s+merely\s+preliminary\s+and\s+inconclusive|"
            r"it\s+is\s+(?:therefore\s+)?difficult\s+to\s+draw\s+any\s+firm\s+conclusions?)",
            re.IGNORECASE,
        ),
    ),
)


def normalize_whitespace(raw: str) -> str:
    return " ".join((raw or "").replace("\u00a0", " ").split())


def scan_boilerplate_phrases(prose: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for rule in BOILERPLATE_RULES:
        found.extend(
            {"rule_tag": rule.tag, "matched_text": match.group(0)}
            for match in rule.regex.finditer(prose or "")
        )
    return found


def safe_read_json(file_path: Path) -> tuple[Any | None, str]:
    if not file_path.is_file():
        return None, f"absent:{file_path.name}"
    try:
        content = file_path.read_text(encoding="utf-8-sig")
    except OSError as err:
        return None, f"read_error:{err}"
    if not content.strip():
        return {}, "empty_payload"
    try:
        return json.loads(content), ""
    except json.JSONDecodeError as err:
        return None, f"malformed_json:{err}"


class DocumentParsers:
    """Extensible offline reader dispatching by file suffix using Python 3.10 structural pattern matching."""

    @classmethod
    def extract(cls, file_path: Path) -> tuple[list[tuple[str, str]], str]:
        if not file_path.is_file() or file_path.stat().st_size == 0:
            return [], "missing_or_zero_bytes"

        suffix = file_path.suffix.lower()
        match suffix:
            case ".json":
                return cls._parse_json(file_path)
            case ".csv" | ".tsv":
                return cls._parse_delimited(file_path, delimiter="\t" if suffix == ".tsv" else ",")
            case ".docx":
                return cls._parse_docx(file_path)
            case ".pdf":
                return cls._parse_pdf(file_path)
            case ".md" | ".txt" | ".tex" | ".rst":
                return cls._parse_plaintext(file_path)
            case _:
                return [], f"ignored_extension:{suffix}"

    @staticmethod
    def _parse_json(file_path: Path) -> tuple[list[tuple[str, str]], str]:
        payload, err = safe_read_json(file_path)
        if err:
            return [], err
        rows: list[tuple[str, str]] = []
        match payload:
            case dict():
                for key, val in payload.items():
                    rendered = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val)
                    cleaned = normalize_whitespace(rendered)
                    if cleaned:
                        rows.append((f"key:{key}", cleaned[:2000]))
            case list():
                for idx, element in enumerate(payload[:120], start=1):
                    cleaned = normalize_whitespace(json.dumps(element, ensure_ascii=False))
                    if cleaned:
                        rows.append((f"item:{idx}", cleaned[:1800]))
            case _:
                cleaned = normalize_whitespace(str(payload))
                if cleaned:
                    rows.append(("scalar", cleaned[:1800]))
        return rows, ("ok" if rows else "empty_json_object")

    @staticmethod
    def _parse_delimited(file_path: Path, delimiter: str) -> tuple[list[tuple[str, str]], str]:
        try:
            with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
                table = [row for row in csv.reader(stream, delimiter=delimiter) if any(cell.strip() for cell in row)]
        except OSError as err:
            return [], f"table_io_error:{err}"
        if not table:
            return [], "empty_table"
        headers = [col.strip() for col in table[0]]
        records: list[tuple[str, str]] = []
        for row_num, values in enumerate(table[1:120], start=1):
            paired = "; ".join(
                f"{headers[i]}={values[i].strip()}"
                for i in range(min(len(headers), len(values)))
                if values[i].strip()
            )
            if paired:
                records.append((f"row:{row_num}", paired[:1400]))
        return records, "ok"

    @staticmethod
    def _parse_docx(file_path: Path) -> tuple[list[tuple[str, str]], str]:
        try:
            with zipfile.ZipFile(file_path, "r") as archive:
                if "word/document.xml" not in archive.namelist():
                    return [], "docx_without_body"
                xml_root = ET.fromstring(archive.read("word/document.xml"))
        except Exception as err:
            return [], f"docx_parse_error:{err}"
        paragraphs: list[tuple[str, str]] = []
        for idx, para in enumerate(xml_root.findall(f".//{WORD_XML_NS}p"), start=1):
            joined = normalize_whitespace("".join(node.text or "" for node in para.findall(f".//{WORD_XML_NS}t")))
            if len(joined) >= 6:
                paragraphs.append((f"para:{idx}", joined[:1800]))
        return paragraphs, ("ok" if paragraphs else "empty_docx")

    @staticmethod
    def _parse_pdf(file_path: Path) -> tuple[list[tuple[str, str]], str]:
        blocks: list[tuple[str, str]] = []
        if fitz is not None:
            try:
                with fitz.open(str(file_path)) as doc:
                    for page_idx in range(min(len(doc), 30)):
                        raw_page = doc.load_page(page_idx).get_text("text") or ""
                        for blk_idx, chunk in enumerate(re.split(r"\n\s*\n", raw_page), start=1):
                            clean = normalize_whitespace(chunk)
                            if len(clean) >= 6:
                                blocks.append((f"p{page_idx + 1}:b{blk_idx}", clean[:1800]))
                return blocks, ("ok" if blocks else "pdf_no_text_layer")
            except Exception as err:
                return [], f"pymupdf_error:{err}"

        if PdfReader is not None:
            try:
                reader = PdfReader(str(file_path))
                for page_idx, page in enumerate(reader.pages[:30]):
                    raw_page = page.extract_text() or ""
                    for blk_idx, chunk in enumerate(re.split(r"\n\s*\n", raw_page), start=1):
                        clean = normalize_whitespace(chunk)
                        if len(clean) >= 6:
                            blocks.append((f"p{page_idx + 1}:b{blk_idx}", clean[:1800]))
                return blocks, ("ok" if blocks else "pdf_no_text_layer")
            except Exception as err:
                return [], f"pypdf_error:{err}"

        return [], "pdf_backend_unavailable"

    @staticmethod
    def _parse_plaintext(file_path: Path) -> tuple[list[tuple[str, str]], str]:
        raw = file_path.read_text(encoding="utf-8-sig", errors="replace")
        if "\x00" in raw:
            return [], "binary_null_detected"
        heading = "Main"
        entries: list[tuple[str, str]] = []
        for idx, segment in enumerate(re.split(r"\n\s*\n", raw), start=1):
            lines = segment.splitlines()
            first = lines[0].strip() if lines else ""
            if first.startswith("#"):
                slug = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff ]+", "", first.lstrip("#").strip())[:36]
                heading = slug or "Section"
            cleaned = normalize_whitespace(segment)
            if len(cleaned) >= 6:
                entries.append((f"{heading}#{idx}", cleaned[:1800]))
        return entries, ("ok" if entries else "empty_document")


class ClaimEvidenceIndexer:
    """Indexes input case metadata and partitions all source segments into four epistemic tiers."""

    def build_index(self, input_path: Path) -> IndexedCorpus:
        root_dir, manifest, notices = self._load_manifest(input_path)
        material_origin = Path(manifest.get("_material_origin") or root_dir)
        case_id = str(manifest.get("case_id") or manifest.get("id") or root_dir.name or "unspecified_case")
        contract = manifest.get("output_contract") if isinstance(manifest.get("output_contract"), dict) else {}
        task_brief = self._compose_task_brief(root_dir, manifest)
        word_hint = self._extract_word_budget(task_brief)

        chunks: list[TextChunk] = []
        tier_buckets: dict[str, list[dict[str, str]]] = defaultdict(list)
        seen_metrics: set[str] = set()

        for mat_file in self._iter_material_files(root_dir, material_origin, manifest):
            rel = mat_file.relative_to(root_dir).as_posix() if mat_file.is_relative_to(root_dir) else mat_file.name
            role = self._classify_role(rel)
            segments, status = DocumentParsers.extract(mat_file)
            if status != "ok":
                notices.append(f"{rel}:{status}")
            for anchor_id, body in segments:
                chunk = TextChunk(rel_path=rel, role=role, anchor_id=anchor_id, body=body)
                chunks.append(chunk)
                self._classify_chunk_cues(chunk, tier_buckets, seen_metrics)

        combined_text = " ".join(c.body for c in chunks)
        permitted_pvals = sorted({m.group(1) for m in PVALUE_PATTERN.finditer(combined_text)})
        permitted_dois = sorted({m.group(1).rstrip(".,;)").lower() for m in DOI_PATTERN.finditer(combined_text)})

        capped_buckets = {
            EpistemicTier.ESTABLISHED_FACT.value: tier_buckets[EpistemicTier.ESTABLISHED_FACT.value][:90],
            EpistemicTier.GENUINE_BOUNDARY.value: tier_buckets[EpistemicTier.GENUINE_BOUNDARY.value][:45],
            EpistemicTier.OUTLINE_QUESTION.value: tier_buckets[EpistemicTier.OUTLINE_QUESTION.value][:45],
            EpistemicTier.DEFENSIVE_BOILERPLATE.value: tier_buckets[EpistemicTier.DEFENSIVE_BOILERPLATE.value][:45],
        }

        return IndexedCorpus(
            case_id=case_id,
            source_root=str(root_dir),
            task_brief=task_brief,
            word_budget_hint=word_hint,
            output_contract=contract,
            source_files=sorted({c.rel_path for c in chunks}),
            chunks=chunks,
            cues_by_tier=capped_buckets,
            permitted_pvalues=permitted_pvals,
            permitted_dois=permitted_dois,
            parse_notices=notices,
        )

    def _load_manifest(self, target: Path) -> tuple[Path, dict[str, Any], list[str]]:
        base_dir = target.parent if target.is_file() else target
        notices: list[str] = []
        merged: dict[str, Any] = {}
        candidates: list[Path] = []

        if target.is_file() and target.suffix.lower() == ".json":
            candidates.append(target)
        for name in ("case.json", "input.json"):
            cand = base_dir / name
            if cand.is_file() and cand not in candidates:
                candidates.append(cand)
        if not candidates and base_dir.is_dir():
            nested = sorted(base_dir.rglob("input.json"))
            if nested:
                candidates.append(nested[0])

        for json_file in candidates:
            obj, err = safe_read_json(json_file)
            if err:
                notices.append(f"{json_file.name}:{err}")
            elif isinstance(obj, dict):
                merged.update(obj)
                if json_file.parent != base_dir and "materials" in obj:
                    merged["_material_origin"] = str(json_file.parent)
        return base_dir, merged, notices

    @staticmethod
    def _compose_task_brief(root_dir: Path, manifest: dict[str, Any]) -> str:
        snippets: list[str] = []
        for doc_name in ("task.md", "prompt.md", "instructions.md"):
            fp = root_dir / doc_name
            if fp.is_file():
                txt = fp.read_text(encoding="utf-8-sig", errors="replace").strip()
                if txt:
                    snippets.append(txt)
        for key in ("task", "task_instruction"):
            val = manifest.get(key)
            if isinstance(val, str) and val.strip():
                snippets.append(val.strip())
        return "\n\n".join(dict.fromkeys(snippets))

    @staticmethod
    def _extract_word_budget(task_brief: str) -> str:
        hit = WORD_RANGE_PATTERN.search(task_brief or "")
        return hit.group(1) if hit else "concise publication-ready Discussion body"

    @staticmethod
    def _iter_material_files(root_dir: Path, origin: Path, manifest: dict[str, Any]) -> Iterator[Path]:
        yielded: set[Path] = set()
        declared = manifest.get("materials")
        if isinstance(declared, list):
            for entry in declared:
                if isinstance(entry, str):
                    candidate = (origin / entry).resolve()
                    if candidate.is_file() and candidate not in yielded:
                        yielded.add(candidate)
                        yield candidate
        if root_dir.is_dir():
            for fp in sorted(root_dir.rglob("*")):
                if not fp.is_file():
                    continue
                if fp.name.lower() in IGNORED_CONTROL_NAMES:
                    continue
                if fp.suffix.lower() not in SUPPORTED_EXTENSIONS:
                    continue
                resolved = fp.resolve()
                if resolved not in yielded:
                    yielded.add(resolved)
                    yield resolved

    @staticmethod
    def _classify_role(rel_path: str) -> MaterialRole:
        lower = rel_path.lower()
        if "outline" in lower:
            return MaterialRole.OUTLINE
        if any(token in lower for token in ("draft", "discussion", "manuscript", "bloated")):
            return MaterialRole.ROUGH_DRAFT
        return MaterialRole.EVIDENCE

    @staticmethod
    def _classify_chunk_cues(
        chunk: TextChunk,
        buckets: dict[str, list[dict[str, str]]],
        seen_metrics: set[str],
    ) -> None:
        if chunk.role != MaterialRole.OUTLINE:
            for match in METRIC_TOKEN_PATTERN.finditer(chunk.body):
                token = normalize_whitespace(match.group(0))
                if token and token not in seen_metrics:
                    seen_metrics.add(token)
                    cue = ExtractedCue(
                        tier=EpistemicTier.ESTABLISHED_FACT,
                        rel_path=chunk.rel_path,
                        anchor_id=chunk.anchor_id,
                        snippet=token,
                        rule_tag="quantitative_metric",
                    )
                    buckets[EpistemicTier.ESTABLISHED_FACT.value].append(cue.to_record())

            if EMPIRICAL_BOUNDARY_PATTERN.search(chunk.body):
                cue = ExtractedCue(
                    tier=EpistemicTier.GENUINE_BOUNDARY,
                    rel_path=chunk.rel_path,
                    anchor_id=chunk.anchor_id,
                    snippet=chunk.body[:260],
                    rule_tag="documented_boundary",
                )
                buckets[EpistemicTier.GENUINE_BOUNDARY.value].append(cue.to_record())

        if (chunk.role == MaterialRole.OUTLINE or OUTLINE_INQUIRY_PATTERN.search(chunk.body)) and (
            OUTLINE_INQUIRY_PATTERN.search(chunk.body) or "?" in chunk.body or "？" in chunk.body
        ):
            cue = ExtractedCue(
                tier=EpistemicTier.OUTLINE_QUESTION,
                rel_path=chunk.rel_path,
                anchor_id=chunk.anchor_id,
                snippet=chunk.body[:260],
                rule_tag="unverified_or_future",
            )
            buckets[EpistemicTier.OUTLINE_QUESTION.value].append(cue.to_record())

        for hit in scan_boilerplate_phrases(chunk.body):
            cue = ExtractedCue(
                tier=EpistemicTier.DEFENSIVE_BOILERPLATE,
                rel_path=chunk.rel_path,
                anchor_id=chunk.anchor_id,
                snippet=hit["matched_text"],
                rule_tag=hit["rule_tag"],
            )
            buckets[EpistemicTier.DEFENSIVE_BOILERPLATE.value].append(cue.to_record())

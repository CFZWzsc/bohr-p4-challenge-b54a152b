"""Offline multi-format corpus harvester supporting both input.json and case.json layouts."""
from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

_TEXT_SUFFIXES = frozenset({".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".tex", ".rst"})
_WORD_WINDOW_PATTERN = re.compile(
    r"(?:(\d{2,4})\s*[—–\-~至到]\s*(\d{2,4})\s*(?:个?中文字|字|词|words?)|"
    r"(?:约|大约|不少于|不超过)\s*(\d{2,4})\s*(?:字|words?))",
    re.IGNORECASE,
)


def _decode_pdf_optional(path: Path) -> tuple[str, str]:
    """Read PDF text layer only when an optional backend is available; never raise ImportError."""
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        chunks = [page.extract_text() or "" for page in reader.pages]
        joined = "\n".join(c.strip() for c in chunks if c and c.strip())
        return (joined, "") if joined else ("", "pdf_no_text_layer")
    except ImportError:
        pass
    except Exception:
        pass

    try:
        import fitz  # type: ignore

        with fitz.open(str(path)) as doc:
            joined = "\n".join((p.get_text("text") or "").strip() for p in doc)
        return (joined.strip(), "") if joined.strip() else ("", "pdf_no_text_layer")
    except ImportError:
        return "", "pdf_backend_unavailable"
    except Exception:
        return "", "pdf_unreadable"


def _decode_docx_stdlib(path: Path) -> tuple[str, str]:
    """Extract paragraph text from .docx using only Python stdlib zipfile + ElementTree."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paras = [
            "".join(node.text or "" for node in p.findall(".//w:t", ns)).strip()
            for p in root.findall(".//w:p", ns)
        ]
        body = "\n".join(line for line in paras if line)
        return (body, "") if body else ("", "docx_empty")
    except Exception:
        return "", "docx_unreadable"


def _classify_role(rel_posix: str) -> str:
    low = rel_posix.lower()
    if any(tok in low for tok in ("outline", "提纲", "大纲", "plan")):
        return "outline"
    if any(tok in low for tok in ("draft", "初稿", "manuscript", "bloated")):
        return "draft"
    return "evidence"


def _normalize_csv_preview(raw_text: str, delimiter: str) -> str:
    rows = list(csv.reader(io.StringIO(raw_text), delimiter=delimiter))
    return "\n".join(" | ".join(cell.strip() for cell in row) for row in rows[:200] if any(c.strip() for c in row))


@dataclass(frozen=True, slots=True)
class MaterialRecord:
    rel_name: str
    role: str
    kind: str
    body: str
    char_len: int
    unreadable_note: str = ""

    def to_meta(self) -> dict[str, Any]:
        return {
            "rel_name": self.rel_name,
            "role": self.role,
            "kind": self.kind,
            "char_len": self.char_len,
            "unreadable_note": self.unreadable_note,
        }


@dataclass(frozen=True, slots=True)
class HarvestEnvelope:
    case_id: str
    manifest_mode: str
    task_prompt: str
    output_mode: str
    word_window: tuple[int, int] | None
    contract_schema: dict[str, Any]
    records: tuple[MaterialRecord, ...] = field(default_factory=tuple)
    missing_refs: tuple[str, ...] = field(default_factory=tuple)
    is_scarcity: bool = False
    scarcity_reasons: tuple[str, ...] = field(default_factory=tuple)

    def by_role(self, role: str) -> tuple[MaterialRecord, ...]:
        return tuple(rec for rec in self.records if rec.role == role and rec.body.strip())

    def readable_sources(self) -> list[str]:
        return [rec.rel_name for rec in self.records if rec.body.strip()]


class CorpusHarvester:
    """Stateless reader converting an input directory or case JSON file into a HarvestEnvelope."""

    def harvest_path(self, target: Path) -> HarvestEnvelope:
        if not target.exists():
            return HarvestEnvelope(
                case_id="MISSING-INPUT",
                manifest_mode="missing",
                task_prompt="",
                output_mode="natural_text",
                word_window=None,
                contract_schema={},
                is_scarcity=True,
                scarcity_reasons=("input_path_not_found",),
            )
        return self._harvest_case_file(target) if target.is_file() else self._harvest_directory(target)

    def _harvest_case_file(self, case_file: Path) -> HarvestEnvelope:
        payload, err = self._safe_load_json(case_file)
        if err:
            return HarvestEnvelope(
                case_id=case_file.stem or "UNREADABLE-CASE",
                manifest_mode="case_file",
                task_prompt="",
                output_mode="natural_text",
                word_window=None,
                contract_schema={},
                is_scarcity=True,
                scarcity_reasons=(err,),
            )
        return self._assemble_envelope(
            base_dir=case_file.parent,
            manifest_obj=payload,
            manifest_mode="case_json" if case_file.name == "case.json" else "input_json",
            manifest_file=case_file,
        )

    def _harvest_directory(self, root_dir: Path) -> HarvestEnvelope:
        manifest_file = next(
            (cand for name in ("case.json", "input.json") if (cand := root_dir / name).is_file()),
            None,
        )
        manifest_obj: dict[str, Any] = {}
        manifest_mode = "directory_only"
        extra_reasons: list[str] = []

        if manifest_file is not None:
            manifest_mode = "case_json" if manifest_file.name == "case.json" else "input_json"
            manifest_obj, err = self._safe_load_json(manifest_file)
            if err:
                extra_reasons.append(err)

        return self._assemble_envelope(
            base_dir=root_dir,
            manifest_obj=manifest_obj,
            manifest_mode=manifest_mode,
            manifest_file=manifest_file,
            initial_reasons=extra_reasons,
        )

    def _assemble_envelope(
        self,
        base_dir: Path,
        manifest_obj: dict[str, Any],
        manifest_mode: str,
        manifest_file: Path | None,
        initial_reasons: Iterable[str] = (),
    ) -> HarvestEnvelope:
        reasons = list(initial_reasons)
        case_id = str(manifest_obj.get("case_id") or manifest_obj.get("id") or "CASE-DEFAULT").strip()
        output_mode = str(manifest_obj.get("output_mode") or "natural_text").strip()
        contract = manifest_obj.get("output_contract")
        contract_schema = dict(contract) if isinstance(contract, dict) else {}

        task_parts = [
            str(manifest_obj.get(k) or "").strip()
            for k in ("task", "task_instruction", "prompt", "instruction", "title")
        ]
        task_md = base_dir / "task.md"
        if task_md.is_file():
            task_parts.append(self._read_utf8(task_md).strip())
        task_prompt = "\n\n".join(dict.fromkeys(p for p in task_parts if p))

        declared_refs = self._extract_declared_refs(manifest_obj)
        records, missing_refs = self._collect_materials(base_dir, declared_refs, manifest_file)

        if not manifest_obj and not records and not task_prompt:
            reasons.append("empty_input_bundle")
        elif not records:
            if not task_prompt:
                reasons.append("no_materials_and_no_task")
            elif declared_refs:
                reasons.append("all_declared_materials_missing")

        word_window = self._detect_word_window(task_prompt)
        is_scarcity = bool(reasons) or (not records and len(task_prompt) < 30)

        return HarvestEnvelope(
            case_id=case_id,
            manifest_mode=manifest_mode,
            task_prompt=task_prompt,
            output_mode=output_mode,
            word_window=word_window,
            contract_schema=contract_schema,
            records=tuple(records),
            missing_refs=tuple(missing_refs),
            is_scarcity=is_scarcity,
            scarcity_reasons=tuple(dict.fromkeys(reasons)),
        )

    @staticmethod
    def _extract_declared_refs(manifest_obj: dict[str, Any]) -> list[str]:
        raw = manifest_obj.get("materials") or manifest_obj.get("files") or manifest_obj.get("inputs")
        if not isinstance(raw, list):
            return []
        out: list[str] = []
        for entry in raw:
            if isinstance(entry, str) and entry.strip():
                out.append(entry.strip().replace("\\", "/"))
            elif isinstance(entry, dict):
                path_val = entry.get("path") or entry.get("file") or entry.get("rel_path")
                if isinstance(path_val, str) and path_val.strip():
                    out.append(path_val.strip().replace("\\", "/"))
        return out

    def _collect_materials(
        self,
        base_dir: Path,
        declared_refs: list[str],
        manifest_file: Path | None,
    ) -> tuple[list[MaterialRecord], list[str]]:
        seen_paths: set[Path] = set()
        records: list[MaterialRecord] = []
        missing: list[str] = []

        skip_names = {"case.json", "input.json", "task.md"}
        if manifest_file is not None:
            seen_paths.add(manifest_file.resolve())

        for ref in declared_refs:
            cand = (base_dir / ref).resolve()
            if not cand.is_file():
                missing.append(ref)
                continue
            seen_paths.add(cand)
            records.append(self._load_material(cand, ref))

        search_roots = [base_dir / "materials", base_dir]
        for sroot in search_roots:
            if not sroot.is_dir():
                continue
            iterator = sroot.rglob("*") if sroot.name == "materials" else sroot.iterdir()
            for item in sorted(iterator):
                if not item.is_file():
                    continue
                resolved = item.resolve()
                if resolved in seen_paths or item.name.lower() in skip_names:
                    continue
                if item.suffix.lower() not in (_TEXT_SUFFIXES | {".docx", ".pdf"}):
                    continue
                seen_paths.add(resolved)
                rel = item.relative_to(base_dir).as_posix()
                records.append(self._load_material(item, rel))

        return records, missing

    def _load_material(self, path: Path, rel_name: str) -> MaterialRecord:
        ext = path.suffix.lower()
        role = _classify_role(rel_name)
        note = ""
        body = ""

        if ext == ".pdf":
            body, note = _decode_pdf_optional(path)
        elif ext == ".docx":
            body, note = _decode_docx_stdlib(path)
        elif ext == ".json":
            raw = self._read_utf8(path)
            try:
                parsed = json.loads(raw)
                body = json.dumps(parsed, ensure_ascii=False, indent=2)
            except Exception:
                body = raw
        elif ext in {".csv", ".tsv"}:
            body = _normalize_csv_preview(self._read_utf8(path), "\t" if ext == ".tsv" else ",")
        else:
            body = self._read_utf8(path)

        return MaterialRecord(
            rel_name=rel_name.replace("\\", "/"),
            role=role,
            kind=ext.lstrip(".") or "txt",
            body=body.strip(),
            char_len=len(body.strip()),
            unreadable_note=note,
        )

    @staticmethod
    def _safe_load_json(path: Path) -> tuple[dict[str, Any], str]:
        try:
            obj = json.loads(path.read_text(encoding="utf-8-sig"))
            return (obj, "") if isinstance(obj, dict) else ({}, "manifest_not_object")
        except Exception:
            return {}, "manifest_invalid_json"

    @staticmethod
    def _read_utf8(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            return path.read_text(encoding="utf-8", errors="replace")

    @staticmethod
    def _detect_word_window(text: str) -> tuple[int, int] | None:
        hit = _WORD_WINDOW_PATTERN.search(text or "")
        if not hit:
            return None
        if hit.group(1) and hit.group(2):
            lo, hi = int(hit.group(1)), int(hit.group(2))
            return (min(lo, hi), max(lo, hi))
        if hit.group(3):
            target = int(hit.group(3))
            return (int(target * 0.8), int(target * 1.2))
        return None

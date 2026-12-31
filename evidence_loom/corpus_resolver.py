"""Four-topology input discovery, recursive material harvesting, immutability hashing, and UTF-8 decoding."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterator

SUPPORTED_SUFFIXES = frozenset(
    {
        ".json",
        ".md",
        ".markdown",
        ".txt",
        ".csv",
        ".tsv",
        ".yaml",
        ".yml",
        ".tex",
        ".bib",
        ".tbx",
        ".xml",
        ".docx",
        ".pdf",
    }
)
SKIP_DIR_NAMES = frozenset({".git", "__pycache__", ".venv", "node_modules"})
MANIFEST_NAMES = frozenset({"case.json", "input.json"})

_RANGE_ZH_RE = re.compile(r"(\d{2,4})\s*[—–\-~至到]\s*(\d{2,4})\s*(?:字|汉字|中文字符)")
_RANGE_EN_RE = re.compile(r"(\d{2,4})\s*(?:[—–\-~]+|\bto\b)\s*(\d{2,4})\s*words?", re.IGNORECASE)
_APPROX_ZH_RE = re.compile(r"(?:约|大约|左右|控制在)\s*(\d{2,4})\s*(?:字|汉字|中文字符)|(\d{2,4})\s*(?:字|汉字)\s*左右")
_APPROX_EN_RE = re.compile(r"(?:approx(?:imately)?|around|about|~)\s*(\d{2,4})\s*words?", re.IGNORECASE)
_MAX_ZH_RE = re.compile(r"(?:不超过|以内|上限|至多|少于)\s*(\d{2,4})\s*(?:字|汉字)|(\d{2,4})\s*(?:字|汉字)\s*以内")
_MIN_ZH_RE = re.compile(r"(?:不少于|至少|不低于)\s*(\d{2,4})\s*(?:字|汉字)")
_MAX_EN_RE = re.compile(r"(?:under|at\s+most|no\s+more\s+than|maximum\s+of|<=?)\s*(\d{2,4})\s*words?", re.IGNORECASE)
_MIN_EN_RE = re.compile(r"(?:at\s+least|minimum\s+of|>=?)\s*(\d{2,4})\s*words?", re.IGNORECASE)

_LOCKED_PASSAGE_RE = re.compile(
    r"\[(?:LOCKED|锁定|保持原样|勿改)\]|不要修改|保持原样|严禁改动|原样保留(?:段落|表述)|locked\s+(?:passage|section|paragraph)|do\s+not\s+(?:edit|alter|modify)\s+(?:the\s+)?(?:locked|protected|methods|results)",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_SLUG_STRIP_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


class InputTopology(Enum):
    HARBOR_CASE = "harbor_case"
    WENYON_FLAT = "wenyon_flat"
    WENYON_NESTED = "wenyon_nested"
    DIRECT_CASE = "direct_case"
    MISSING = "missing"
    EMPTY = "empty"


class SourceKind(Enum):
    EVIDENCE = "evidence"
    OUTLINE = "outline"
    ROUGH_DRAFT = "rough_draft"
    TASK_NOTE = "task_note"
    PROTOCOL_DOC = "protocol_doc"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class TextBlock:
    source: str
    locator: str
    kind: SourceKind
    text: str


@dataclass(frozen=True, slots=True)
class LoadedDocument:
    rel_path: str
    kind: SourceKind
    raw_text: str
    sha256: str
    blocks: tuple[TextBlock, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ResolvedCorpus:
    topology: InputTopology
    case_id: str
    case_root: Path | None
    manifest_path: Path | None
    manifest: dict[str, Any]
    task_prompt: str
    output_contract: dict[str, Any]
    language: str
    word_range: tuple[int, int] | None
    task_mode: str
    has_locked_passages: bool
    corpus_sha256: str
    documents: tuple[LoadedDocument, ...]
    warnings: tuple[str, ...] = ()

    @property
    def is_degraded(self) -> bool:
        return self.topology in {InputTopology.MISSING, InputTopology.EMPTY}

    @property
    def all_blocks(self) -> tuple[TextBlock, ...]:
        return tuple(blk for doc in self.documents for blk in doc.blocks)

    @property
    def combined_source_text(self) -> str:
        return "\n".join(doc.raw_text for doc in self.documents if doc.raw_text)


class CorpusResolver:
    """Resolves all 4 Harbor/Wenyon input topologies and recursively decodes case materials."""

    def __call__(
        self,
        *,
        input_dir: Path | None = None,
        case_file: Path | None = None,
    ) -> ResolvedCorpus:
        topology, manifest_path, case_root = self._locate_manifest(
            input_dir=input_dir,
            case_file=case_file,
        )
        if topology is InputTopology.MISSING or case_root is None:
            return ResolvedCorpus(
                topology=InputTopology.MISSING,
                case_id="MISSING_INPUT",
                case_root=None,
                manifest_path=manifest_path,
                manifest={},
                task_prompt="",
                output_contract={},
                language="zh",
                word_range=None,
                task_mode="missing",
                has_locked_passages=False,
                corpus_sha256="missing",
                documents=(),
                warnings=("Input directory or case manifest does not exist.",),
            )

        warnings: list[str] = []
        manifest, m_warn = self._load_manifest_dict(manifest_path)
        warnings.extend(m_warn)

        file_entries = self._discover_material_files(case_root=case_root, manifest_path=manifest_path, manifest=manifest)
        if not manifest and not file_entries:
            return ResolvedCorpus(
                topology=InputTopology.EMPTY,
                case_id="EMPTY_INPUT",
                case_root=case_root,
                manifest_path=manifest_path,
                manifest={},
                task_prompt="",
                output_contract={},
                language="zh",
                word_range=None,
                task_mode="empty",
                has_locked_passages=False,
                corpus_sha256="empty",
                documents=(),
                warnings=tuple(warnings + ["Input manifest is empty and no readable material files were found."]),
            )

        documents: list[LoadedDocument] = []
        for rel_posix, full_path in file_entries:
            loaded = self._decode_file(rel_posix=rel_posix, full_path=full_path)
            if loaded.blocks or loaded.raw_text.strip():
                documents.append(loaded)
            warnings.extend(loaded.warnings)

        task_prompt = self._compose_task_prompt(manifest=manifest, documents=documents)
        output_contract = self._normalize_contract(manifest.get("output_contract"))

        if not task_prompt.strip() and not documents and not output_contract:
            return ResolvedCorpus(
                topology=InputTopology.EMPTY,
                case_id=self._resolve_case_id(manifest=manifest, case_root=case_root, fallback="EMPTY_INPUT"),
                case_root=case_root,
                manifest_path=manifest_path,
                manifest=manifest,
                task_prompt="",
                output_contract={},
                language="zh",
                word_range=None,
                task_mode="empty",
                has_locked_passages=False,
                corpus_sha256="empty",
                documents=(),
                warnings=tuple(warnings + ["Case contains no task prompt, materials, or output contract."]),
            )

        case_id = self._resolve_case_id(manifest=manifest, case_root=case_root, fallback="CASE-01")
        language = self._detect_language(task_prompt=task_prompt, documents=documents)
        word_range = self._extract_word_range(task_prompt=task_prompt, documents=documents, language=language)
        has_locked = bool(
            _LOCKED_PASSAGE_RE.search(task_prompt)
            or any(_LOCKED_PASSAGE_RE.search(d.raw_text[:2500]) for d in documents)
        )
        has_rough = any(d.kind is SourceKind.ROUGH_DRAFT for d in documents)
        if has_locked:
            task_mode = "surgical_revision_with_locks"
        elif has_rough:
            task_mode = "purify_rough_draft"
        else:
            task_mode = "draft_from_records"

        corpus_sha = self._compute_corpus_hash(manifest=manifest, documents=documents)

        return ResolvedCorpus(
            topology=topology,
            case_id=case_id,
            case_root=case_root,
            manifest_path=manifest_path,
            manifest=manifest,
            task_prompt=task_prompt,
            output_contract=output_contract,
            language=language,
            word_range=word_range,
            task_mode=task_mode,
            has_locked_passages=has_locked,
            corpus_sha256=corpus_sha,
            documents=tuple(documents),
            warnings=tuple(warnings),
        )

    @staticmethod
    def _compute_corpus_hash(*, manifest: dict[str, Any], documents: list[LoadedDocument]) -> str:
        hasher = hashlib.sha256()
        hasher.update(json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        for doc in documents:
            hasher.update(doc.rel_path.encode("utf-8"))
            hasher.update(doc.sha256.encode("ascii"))
        return hasher.hexdigest()[:16]

    @staticmethod
    def _locate_manifest(
        *,
        input_dir: Path | None,
        case_file: Path | None,
    ) -> tuple[InputTopology, Path | None, Path | None]:
        if case_file is not None:
            resolved = case_file.expanduser().resolve()
            if not resolved.exists():
                return InputTopology.MISSING, resolved, None
            if resolved.is_file():
                return InputTopology.DIRECT_CASE, resolved, resolved.parent
            input_dir = resolved

        if input_dir is None:
            return InputTopology.MISSING, None, None

        root = input_dir.expanduser().resolve()
        if not root.exists():
            return InputTopology.MISSING, None, None
        if root.is_file():
            return InputTopology.DIRECT_CASE, root, root.parent

        direct_case = root / "case.json"
        if direct_case.is_file():
            return InputTopology.HARBOR_CASE, direct_case, root

        direct_input = root / "input.json"
        if direct_input.is_file():
            return InputTopology.WENYON_FLAT, direct_input, root

        nested_globs = (
            "environment/cases/*/input.json",
            "cases/*/input.json",
            "resources/cases/*/input.json",
            "environment/cases/*/case.json",
            "cases/*/case.json",
        )
        for pattern in nested_globs:
            hits = sorted(p for p in root.glob(pattern) if p.is_file())
            if hits:
                return InputTopology.WENYON_NESTED, hits[0], hits[0].parent

        recursive_hits = sorted(
            (p for p in root.rglob("*.json") if p.name in MANIFEST_NAMES and p.is_file()),
            key=lambda p: (len(p.relative_to(root).parts), p.as_posix()),
        )
        if recursive_hits:
            chosen = recursive_hits[0]
            return InputTopology.WENYON_NESTED, chosen, chosen.parent

        return InputTopology.WENYON_FLAT, None, root

    @staticmethod
    def _load_manifest_dict(manifest_path: Path | None) -> tuple[dict[str, Any], list[str]]:
        if manifest_path is None or not manifest_path.is_file():
            return {}, []
        try:
            raw = manifest_path.read_text(encoding="utf-8", errors="replace").strip()
            if not raw:
                return {}, [f"Manifest {manifest_path.name} is empty."]
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed, []
            return {"raw_manifest": parsed}, [f"Manifest {manifest_path.name} root is not a JSON object."]
        except Exception as exc:  # noqa: BLE001
            return {}, [f"Failed to parse manifest {manifest_path.name}: {exc}"]

    @staticmethod
    def _iter_declared_paths(manifest: dict[str, Any]) -> Iterator[str]:
        for field in ("materials", "files", "attachments", "documents", "sources"):
            val = manifest.get(field)
            match val:
                case list() as entries:
                    for item in entries:
                        match item:
                            case str() as s if s.strip():
                                yield s.strip()
                            case {"path": str() as p} if p.strip():
                                yield p.strip()
                            case {"file": str() as p} if p.strip():
                                yield p.strip()
                            case {"relpath": str() as p} if p.strip():
                                yield p.strip()
                case str() as single if single.strip():
                    yield single.strip()

    def _discover_material_files(
        self,
        *,
        case_root: Path,
        manifest_path: Path | None,
        manifest: dict[str, Any],
    ) -> list[tuple[str, Path]]:
        seen: set[Path] = set()
        ordered: list[tuple[str, Path]] = []
        manifest_resolved = manifest_path.resolve() if manifest_path is not None else None

        def _register(candidate: Path, hint_rel: str | None = None) -> None:
            try:
                res = candidate.resolve()
            except OSError:
                return
            if not res.is_file() or res in seen or res == manifest_resolved:
                return
            if res.suffix.lower() not in SUPPORTED_SUFFIXES:
                return
            if any(part in SKIP_DIR_NAMES for part in res.parts):
                return
            seen.add(res)
            try:
                rel = res.relative_to(case_root).as_posix()
            except ValueError:
                rel = (hint_rel or res.name).replace("\\", "/")
            ordered.append((rel, res))

        for raw_ref in self._iter_declared_paths(manifest):
            ref_path = Path(raw_ref)
            if ref_path.is_absolute():
                _register(ref_path, raw_ref)
            else:
                _register(case_root / ref_path, raw_ref)
                if not (case_root / ref_path).exists():
                    _register(case_root / "materials" / ref_path.name, raw_ref)

        for found in sorted(case_root.rglob("*"), key=lambda p: p.as_posix()):
            if found.is_file() and not any(part in SKIP_DIR_NAMES for part in found.relative_to(case_root).parts):
                _register(found)

        common_dir = case_root.parent.parent / "common"
        if common_dir.is_dir():
            for cfile in sorted(common_dir.glob("*"), key=lambda p: p.as_posix()):
                if cfile.is_file() and cfile.suffix.lower() in {".md", ".txt"}:
                    _register(cfile, f"common/{cfile.name}")

        return ordered

    @staticmethod
    def _classify_source_kind(*, rel_posix: str, text_head: str) -> SourceKind:
        low_path = rel_posix.lower()
        low_head = text_head[:260].lower()
        if any(k in low_path for k in ("draft", "bloated", "rough", "legacy", "initial")) or any(
            k in low_head for k in ("待清理", "待精修", "初始讨论草稿", "含冗余防御", "rough draft", "bloated draft")
        ):
            return SourceKind.ROUGH_DRAFT
        if any(k in low_path for k in ("outline", "提纲")) or any(
            k in low_head for k in ("合作者讨论提纲", "讨论提纲", "collaborator outline")
        ):
            return SourceKind.OUTLINE
        if low_path.endswith("task.md") or low_path.startswith("common/") or "task-instruction" in low_path:
            return SourceKind.TASK_NOTE
        if low_path.startswith("docs/") or any(k in low_path for k in ("protocol", "method", "record", "note")):
            return SourceKind.PROTOCOL_DOC
        return SourceKind.EVIDENCE

    def _decode_file(self, *, rel_posix: str, full_path: Path) -> LoadedDocument:
        suffix = full_path.suffix.lower()
        warnings: list[str] = []
        raw_text = ""

        match suffix:
            case ".json":
                raw_text = full_path.read_text(encoding="utf-8", errors="replace")
                kind = self._classify_source_kind(rel_posix=rel_posix, text_head=raw_text)
                blocks = tuple(self._blocks_from_json(rel_posix=rel_posix, kind=kind, raw_text=raw_text))
                digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16]
                return LoadedDocument(rel_path=rel_posix, kind=kind, raw_text=raw_text, sha256=digest, blocks=blocks)
            case ".csv" | ".tsv":
                raw_text = full_path.read_text(encoding="utf-8", errors="replace")
                kind = self._classify_source_kind(rel_posix=rel_posix, text_head=raw_text)
                delim = "\t" if suffix == ".tsv" else ","
                blocks = tuple(self._blocks_from_csv(rel_posix=rel_posix, kind=kind, raw_text=raw_text, delim=delim))
                digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16]
                return LoadedDocument(rel_path=rel_posix, kind=kind, raw_text=raw_text, sha256=digest, blocks=blocks)
            case ".bib":
                raw_text = full_path.read_text(encoding="utf-8", errors="replace")
                kind = SourceKind.PROTOCOL_DOC
                blocks = tuple(self._blocks_from_bibtex(rel_posix=rel_posix, kind=kind, raw_text=raw_text))
                digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16]
                return LoadedDocument(rel_path=rel_posix, kind=kind, raw_text=raw_text, sha256=digest, blocks=blocks)
            case ".tbx" | ".xml":
                raw_text, w = self._read_xml_text(full_path)
                warnings.extend(w)
            case ".docx":
                raw_text, w = self._read_docx(full_path)
                warnings.extend(w)
            case ".pdf":
                raw_text, w = self._read_pdf_safe(full_path)
                warnings.extend(w)
            case _:
                raw_text = full_path.read_text(encoding="utf-8", errors="replace")

        kind = self._classify_source_kind(rel_posix=rel_posix, text_head=raw_text)
        blocks = tuple(self._blocks_from_prose(rel_posix=rel_posix, kind=kind, raw_text=raw_text))
        digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16]
        return LoadedDocument(
            rel_path=rel_posix,
            kind=kind,
            raw_text=raw_text,
            sha256=digest,
            blocks=blocks,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _flatten_json(obj: Any, prefix: str = "") -> Iterator[tuple[str, str]]:
        match obj:
            case dict() as mapping:
                for k, v in mapping.items():
                    nxt = f"{prefix}.{k}" if prefix else str(k)
                    yield from CorpusResolver._flatten_json(v, nxt)
            case list() as seq:
                for idx, item in enumerate(seq):
                    nxt = f"{prefix}[{idx}]"
                    yield from CorpusResolver._flatten_json(item, nxt)
            case None:
                return
            case _:
                val_str = str(obj).strip()
                if val_str:
                    yield (prefix or "root", val_str)

    def _blocks_from_json(self, *, rel_posix: str, kind: SourceKind, raw_text: str) -> Iterator[TextBlock]:
        try:
            parsed = json.loads(raw_text)
        except Exception:  # noqa: BLE001
            yield from self._blocks_from_prose(rel_posix=rel_posix, kind=kind, raw_text=raw_text)
            return
        for key_path, val_str in self._flatten_json(parsed):
            yield TextBlock(
                source=rel_posix,
                locator=f"json:{key_path}",
                kind=kind,
                text=val_str,
            )

    @staticmethod
    def _blocks_from_bibtex(*, rel_posix: str, kind: SourceKind, raw_text: str) -> Iterator[TextBlock]:
        entries = re.split(r"(?=@[A-Za-z]+\s*\{)", raw_text)
        for idx, entry in enumerate(entries, start=1):
            compact = re.sub(r"\s+", " ", entry).strip()
            if len(compact) >= 12:
                yield TextBlock(source=rel_posix, locator=f"bib:{idx}", kind=kind, text=compact)

    @staticmethod
    def _blocks_from_csv(
        *,
        rel_posix: str,
        kind: SourceKind,
        raw_text: str,
        delim: str,
    ) -> Iterator[TextBlock]:
        rows = list(csv.reader(io.StringIO(raw_text), delimiter=delim))
        if not rows:
            return
        header = [h.strip() for h in rows[0]]
        for idx, row in enumerate(rows[1:], start=1):
            if not any(cell.strip() for cell in row):
                continue
            pairs = [
                f"{header[c] if c < len(header) and header[c] else f'col{c}'}={cell.strip()}"
                for c, cell in enumerate(row)
                if cell.strip()
            ]
            if pairs:
                yield TextBlock(source=rel_posix, locator=f"row:{idx}", kind=kind, text="; ".join(pairs))

    @staticmethod
    def _blocks_from_prose(*, rel_posix: str, kind: SourceKind, raw_text: str) -> Iterator[TextBlock]:
        heading = Path(rel_posix).stem
        para_idx = 0
        chunks = re.split(r"\r?\n\s*\r?\n", raw_text.strip())
        for chunk in chunks:
            lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
            if not lines:
                continue
            if len(lines) == 1 and lines[0].startswith("#"):
                heading = _SLUG_STRIP_RE.sub("", lines[0].lstrip("#").strip())[:40] or heading
                continue
            is_list = all(re.match(r"^(?:\d+[.)、]|[-*•])\s+", ln) for ln in lines)
            if is_list:
                for item in lines:
                    para_idx += 1
                    yield TextBlock(source=rel_posix, locator=f"{heading}#p{para_idx}", kind=kind, text=item)
            else:
                body_lines = []
                for ln in lines:
                    if ln.startswith("#"):
                        heading = _SLUG_STRIP_RE.sub("", ln.lstrip("#").strip())[:40] or heading
                    else:
                        body_lines.append(ln)
                joined = " ".join(body_lines).strip()
                if joined:
                    para_idx += 1
                    yield TextBlock(source=rel_posix, locator=f"{heading}#p{para_idx}", kind=kind, text=joined)

    @staticmethod
    def _read_xml_text(path: Path) -> tuple[str, list[str]]:
        try:
            root = ET.fromstring(path.read_text(encoding="utf-8", errors="replace"))
            parts = [t.strip() for t in root.itertext() if t and t.strip()]
            return "\n".join(parts), []
        except Exception as exc:  # noqa: BLE001
            return "", [f"Could not parse XML/TBX {path.name}: {exc}"]

    @staticmethod
    def _read_docx(path: Path) -> tuple[str, list[str]]:
        try:
            with zipfile.ZipFile(path, "r") as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paras: list[str] = []
            for p_el in root.iter():
                if p_el.tag.endswith("}p"):
                    texts = [t.text for t in p_el.iter() if t.tag.endswith("}t") and t.text]
                    line = "".join(texts).strip()
                    if line:
                        paras.append(line)
            return "\n\n".join(paras), []
        except Exception as exc:  # noqa: BLE001
            return "", [f"Could not read DOCX {path.name}: {exc}"]

    @staticmethod
    def _read_pdf_safe(path: Path) -> tuple[str, list[str]]:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            pages = [page.get_text("text").strip() for page in doc]
            doc.close()
            combined = "\n\n".join(p for p in pages if p)
            if combined:
                return combined, []
            return "", [f"PDF {path.name} yielded no extractable text (possibly scanned image)."]
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            return "", [f"PyMuPDF failed on {path.name}: {exc}"]

        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(path))
            pages = [(p.extract_text() or "").strip() for p in reader.pages]
            combined = "\n\n".join(p for p in pages if p)
            if combined:
                return combined, []
            return "", [f"PDF {path.name} yielded no extractable text (possibly scanned image)."]
        except ImportError:
            return "", [f"Optional PDF parser unavailable for {path.name}; offline stdlib mode active."]
        except Exception as exc:  # noqa: BLE001
            return "", [f"pypdf failed on {path.name}: {exc}"]

    @staticmethod
    def _compose_task_prompt(
        *,
        manifest: dict[str, Any],
        documents: list[LoadedDocument],
    ) -> str:
        parts: list[str] = []
        for key in ("task", "task_instruction", "prompt", "instruction", "question"):
            val = manifest.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        for doc in documents:
            if doc.kind is SourceKind.TASK_NOTE and doc.raw_text.strip():
                parts.append(doc.raw_text.strip())
        return "\n".join(dict.fromkeys(parts))

    @staticmethod
    def _normalize_contract(raw_contract: Any) -> dict[str, Any]:
        match raw_contract:
            case dict() as mapping:
                return dict(mapping)
            case list() as keys:
                return {str(k): {"type": "string"} for k in keys if str(k).strip()}
            case _:
                return {}

    @staticmethod
    def _resolve_case_id(*, manifest: dict[str, Any], case_root: Path, fallback: str) -> str:
        for key in ("case_id", "id", "request_id", "question_id"):
            val = manifest.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        return case_root.name or fallback

    @staticmethod
    def _detect_language(*, task_prompt: str, documents: list[LoadedDocument]) -> str:
        sample = task_prompt + "\n" + "\n".join(
            doc.raw_text[:800] for doc in documents if doc.kind is not SourceKind.ROUGH_DRAFT
        )
        cjk_n = len(_CJK_RE.findall(sample))
        latin_n = len(_LATIN_WORD_RE.findall(sample))
        return "zh" if cjk_n >= max(12, latin_n // 3) else "en"

    @staticmethod
    def _extract_word_range(
        *,
        task_prompt: str,
        documents: list[LoadedDocument],
        language: str,
    ) -> tuple[int, int] | None:
        search_text = task_prompt + "\n" + "\n".join(
            doc.raw_text[:800] for doc in documents if doc.kind is SourceKind.TASK_NOTE
        )
        for pat in (_RANGE_ZH_RE, _RANGE_EN_RE):
            if (m := pat.search(search_text)) is not None:
                lo, hi = int(m.group(1)), int(m.group(2))
                if 50 <= lo <= hi <= 5000:
                    return (lo, hi)
        if (m := _APPROX_ZH_RE.search(search_text)) is not None:
            target = int(m.group(1) or m.group(2))
            if 80 <= target <= 4000:
                margin = max(50, int(target * 0.18))
                return (max(50, target - margin), target + margin)
        if (m := _APPROX_EN_RE.search(search_text)) is not None:
            target = int(m.group(1))
            if 80 <= target <= 4000:
                margin = max(40, int(target * 0.18))
                return (max(50, target - margin), target + margin)
        lo_bound: int | None = None
        hi_bound: int | None = None
        for pat in (_MIN_ZH_RE, _MIN_EN_RE):
            if (m := pat.search(search_text)) is not None:
                lo_bound = int(m.group(1))
                break
        for pat in (_MAX_ZH_RE, _MAX_EN_RE):
            if (m := pat.search(search_text)) is not None:
                hi_bound = int(m.group(1) or m.group(2))
                break
        if lo_bound is not None and hi_bound is not None and 50 <= lo_bound <= hi_bound <= 5000:
            return (lo_bound, hi_bound)
        if hi_bound is not None and 100 <= hi_bound <= 5000:
            return (max(80, int(hi_bound * 0.55)), hi_bound)
        if lo_bound is not None and 80 <= lo_bound <= 3000:
            return (lo_bound, min(5000, int(lo_bound * 1.65)))
        return None

"""EvidenceOutlinePreparer: Parses Wenyon input.json / Harbor case.json, separates established facts, genuine boundaries, unverified outline questions, and defensive bloat spans; emits <=6.4KB discussion_brief.md (challenge-b54a152b)."""
from __future__ import annotations
import csv
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
try:
    import fitz
    try:
        fitz.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
except ImportError:
    fitz = None
try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None
W_URI = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
CONTROL_DOCS: Set[str] = {'case.json', 'input.json', 'task.md', 'prompt.md', 'instructions.md', 'desktop.ini'}
QUANT_RX = re.compile('(?:\\bn\\s*=\\s*\\d[\\d,]*|\\bp\\s*[<=>]\\s*0?\\.\\d+|95%\\s*(?:CI|置信区间)[^,;。\\n]{0,36}|\\b\\d+(?:\\.\\d+)?\\s*(?:±\\s*\\d+(?:\\.\\d+)?)?\\s*(?:%|g/L|mg/L|mmol/L|mM|uM|mL|L|h|hr|min|d|days|weeks|months|years|倍|折|例|株|批|次|个))', re.I)
PVAL_RX = re.compile('\\bp\\s*[<=>]\\s*(0?\\.\\d+)\\b', re.I)
DOI_RX = re.compile('\\b(10\\.\\d{4,9}/[-._;()/:A-Za-z0-9]+)\\b', re.I)
BOUNDARY_HINT_RX = re.compile('(?:局限|边界|仅适用于|放大验证|非随机|样本量|功效|效应范围|阴性结果|未见显著|无统计学差异|受限于|适用范围|limitation|non-random|negative\\s+result|not\\s+significant|power|scale-up|scope\\s+boundary)', re.I)
UNVERIFIED_OUTLINE_RX = re.compile('(?:待核实|未报告|未测定|会不会|是否可能|猜想|假设|推测|未验证|后续|下一步|未来工作|unverified|unreported|tentative|future\\s+work|next\\s+step|speculat|open\\s+question)', re.I)
DEFENSIVE_BLOAT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (('apologetic_throat_clearing_zh', re.compile('(?:尽管本研究存在诸多(?:不可避免的)?局限|不得不承认|不可否认的是|令人遗憾的是本研究未能|坦率地说本研究存在明显不足|必须极其谨慎地看待)', re.I)), ('double_hedging_speculation_zh', re.compile('(?:可能存在某种尚未(?:完全)?阐明的潜在混杂|尚难以得出任何确切结论|或将在一定程度上可能削弱本研究全部结论|或许在一定程度上难以完全排除各种未知因素)', re.I)), ('apologetic_throat_clearing_en', re.compile('(?:we\\s+must\\s+cautiously\\s+acknowledge\\s+(?:numerous|many|several)\\s+limitations|unfortunately\\s+this\\s+study\\s+suffers\\s+from\\s+(?:numerous|multiple)\\s+flaws|it\\s+cannot\\s+be\\s+ruled\\s+out\\s+that\\s+unknown\\s+confounders\\s+invalidate|admittedly\\s+our\\s+findings\\s+are\\s+merely\\s+preliminary\\s+and\\s+inconclusive)', re.I)))

def tidy_spaces(text: str) -> str:
    return _aux_profilecore_c0_SpaceNormalizer(text).run()

def load_json_safe(path: Path) -> Tuple[Optional[Any], str]:
    return _aux_profilecore_c0_JsonLoader(path).run()

def dump_json_utf8(path: Path, data: Any) -> int:
    return _aux_profilecore_c0_JsonDumper(path, data).run()

def scan_defensive_bloat(text: str) -> List[Dict[str, str]]:
    """Detects apologetic throat-clearing and double-hedging speculative bloat spans."""
    return _aux_profilecore_c0_BloatScanner(text).run()

def _extract_file_segments(fp: Path) -> Tuple[List[Tuple[str, str]], str]:
    """Reads .md/.txt/.json/.csv/.docx/.pdf into (locator, text) segments silently."""
    return _aux_profilecore_c0_SegmentExtractor(fp).run()

class EvidenceOutlinePreparer:
    """Turn-1 M1-Direct preparer separating facts, genuine boundaries, unverified outline items, and defensive bloat."""

    def _discover_config(self, input_target: Path) -> Tuple[Path, Dict[str, Any], List[str]]:
        return _aux_profilecore_c1_ConfigDiscovery(input_target).run()

    def prepare_discussion_case(self, input_target: Path, work_dir: Path, out_dir: Path) -> Dict[str, Any]:
        (in_dir, cfg, warns) = self._discover_config(input_target)
        intake = _aux_profilecore_c1_Intake(in_dir, cfg, warns).run()
        _aux_profilecore_c1_LedgerWriter(intake, out_dir).run()
        work_dir.mkdir(parents=True, exist_ok=True)
        pool = self._impl_build_pool(intake, in_dir)
        dump_json_utf8(work_dir / 'discussion_pool.json', pool)
        indexed_path = self._impl_write_index(work_dir, intake)
        brief_txt = _aux_profilecore_c1_BriefBuilder(intake).run()
        brief_path = work_dir / 'discussion_brief.md'
        brief_path.write_text(brief_txt, encoding='utf-8')
        return {'ok': True, 'case_id': intake.case_id, 'source_files': pool['source_files'], 'source_chunks_total': len(intake.source_chunks), 'quant_anchors_count': len(intake.quant_anchors), 'genuine_boundaries_count': len(intake.genuine_boundaries), 'unverified_outline_count': len(intake.unverified_outline_items), 'defensive_bloat_count': len(intake.defensive_bloat_found), 'output_contract_keys': list(intake.contract.keys()), 'brief_path': str(brief_path), 'brief_bytes': len(brief_txt.encode('utf-8')), 'indexed_path': str(indexed_path), 'next_step': 'Call read_file in parallel on /input/case.json (if present), /app/work/discussion_brief.md, and /app/work/source_materials_indexed.txt; then DIRECTLY write /app/output/discussion-draft.md and /app/output/result.json, then run verify --autofix.'}

    def _impl_write_index(self, work_dir: Path, intake: '_aux_profilecore_c1_Intake') -> Path:
        idx_lines = [f'=== SOURCE MATERIALS INDEXED — {intake.case_id} ===']
        idx_lines.extend((f"[{ch['role'].upper()} | {ch['file_path']} | {ch['locator']}] {ch['text']}" for ch in intake.source_chunks))
        path = work_dir / 'source_materials_indexed.txt'
        path.write_text('\n'.join(idx_lines) + '\n', encoding='utf-8')
        return path

    def _impl_build_pool(self, intake: '_aux_profilecore_c1_Intake', in_dir: Path) -> Dict[str, Any]:
        return {'case_id': intake.case_id, 'input_dir': str(in_dir), 'output_contract': intake.contract, 'word_target': intake.word_target, 'source_files': sorted({c['file_path'] for c in intake.source_chunks}), 'source_chunks_total': len(intake.source_chunks), 'quant_anchors': intake.quant_anchors[:100], 'genuine_boundaries': intake.genuine_boundaries[:50], 'unverified_outline_items': intake.unverified_outline_items[:50], 'defensive_bloat_found': intake.defensive_bloat_found[:50], 'allowed_pvals': intake.allowed_pvals, 'allowed_dois': intake.allowed_dois, 'source_chunks': intake.source_chunks[:500], 'warnings': intake.warns, 'task_text': intake.task_text}

class _aux_profilecore_c0_SpaceNormalizer:

    def __init__(self, text: str) -> None:
        self._text = text

    def _impl_collapse(self) -> str:
        return (self._text or '').replace('\xa0', ' ')

    def run(self) -> str:
        return re.sub('\\s+', ' ', self._impl_collapse()).strip()

class _aux_profilecore_c0_JsonLoader:

    def __init__(self, path: Path) -> None:
        self._path = path
        self._raw: Optional[str] = None

    def _impl_read(self) -> Optional[str]:
        try:
            self._raw = self._path.read_text(encoding='utf-8-sig')
        except OSError as exc:
            return f'io_error:{exc}'
        return None

    def _impl_parse(self) -> Tuple[Optional[Any], str]:
        if not (self._raw or '').strip():
            return ({}, 'empty_json')
        try:
            return (json.loads(self._raw), '')
        except ValueError as exc:
            return (None, f'json_error:{exc}')

    def run(self) -> Tuple[Optional[Any], str]:
        if not self._path.is_file():
            return (None, f'missing:{self._path.name}')
        read_err = self._impl_read()
        if read_err is not None:
            return (None, read_err)
        return self._impl_parse()

class _aux_profilecore_c0_JsonDumper:

    def __init__(self, path: Path, data: Any) -> None:
        self._path = path
        self._data = data
        self._rendered = ''

    def _impl_render(self) -> str:
        self._rendered = json.dumps(self._data, ensure_ascii=False, indent=2) + '\n'
        return self._rendered

    def run(self) -> int:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        rendered = self._impl_render()
        self._path.write_text(rendered, encoding='utf-8')
        return len(rendered.encode('utf-8'))

class _aux_profilecore_c0_BloatScanner:

    def __init__(self, text: str) -> None:
        self._text = text
        self._hits: List[Dict[str, str]] = []

    def _impl_scan_pattern(self, label: str, rx: re.Pattern[str]) -> None:
        self._hits.extend(({'pattern': label, 'span': m.group(0)} for m in rx.finditer(self._text)))

    def run(self) -> List[Dict[str, str]]:
        for (label, rx) in DEFENSIVE_BLOAT_PATTERNS:
            self._impl_scan_pattern(label, rx)
        return self._hits

class _aux_profilecore_c0_SegmentExtractor:

    def __init__(self, fp: Path) -> None:
        self._fp = fp
        self._ext = fp.suffix.lower()
        self._segs: List[Tuple[str, str]] = []
        self._handlers = {'.json': self._impl_json, '.csv': self._impl_table, '.tsv': self._impl_table, '.docx': self._impl_docx, '.pdf': self._impl_pdf, '.md': self._impl_text, '.txt': self._impl_text, '.tex': self._impl_text, '.rst': self._impl_text}

    def _impl_append(self, locator: str, text: str, limit: int) -> None:
        if text:
            self._segs.append((locator, text[:limit]))

    def _impl_json(self) -> Tuple[List[Tuple[str, str]], str]:
        (obj, err) = load_json_safe(self._fp)
        if err:
            return ([], err)
        if isinstance(obj, dict):
            for (k, v) in obj.items():
                txt = tidy_spaces(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v))
                self._impl_append(f'json:{k}', txt, 2000)
        elif isinstance(obj, list):
            for (idx, item) in enumerate(obj[:120], start=1):
                txt = tidy_spaces(json.dumps(item, ensure_ascii=False))
                self._impl_append(f'json:[{idx}]', txt, 1800)
        return (self._segs, 'ok' if self._segs else 'empty_json')

    def _impl_table(self) -> Tuple[List[Tuple[str, str]], str]:
        sep = '\t' if self._ext == '.tsv' else ','
        try:
            with self._fp.open('r', encoding='utf-8-sig', errors='replace', newline='') as fh:
                rows = [r for r in csv.reader(fh, delimiter=sep) if any((c.strip() for c in r))]
        except Exception as exc:
            return ([], f'csv_err:{exc}')
        if not rows:
            return ([], 'empty_table')
        cols = [c.strip() for c in rows[0]]
        for (r_i, row) in enumerate(rows[1:120], start=1):
            pair_s = '; '.join((f'{cols[j]}={row[j].strip()}' for j in range(min(len(cols), len(row))) if row[j].strip()))
            self._impl_append(f'row:{r_i}', pair_s, 1400)
        return (self._segs, 'ok')

    def _impl_docx(self) -> Tuple[List[Tuple[str, str]], str]:
        try:
            with zipfile.ZipFile(self._fp, 'r') as zf:
                if 'word/document.xml' not in zf.namelist():
                    return ([], 'docx_missing_document_xml')
                root = ET.fromstring(zf.read('word/document.xml'))
                for (idx, p) in enumerate(root.findall(f'.//{W_URI}p'), start=1):
                    txt = tidy_spaces(''.join((t.text or '' for t in p.findall(f'.//{W_URI}t'))))
                    if len(txt) >= 6:
                        self._impl_append(f'docx:p{idx}', txt, 1800)
            return (self._segs, 'ok' if self._segs else 'empty_docx')
        except Exception as exc:
            return ([], f'docx_err:{exc}')

    def _impl_pdf(self) -> Tuple[List[Tuple[str, str]], str]:
        if fitz is not None:
            try:
                doc = fitz.open(str(self._fp))
                for p_i in range(min(len(doc), 30)):
                    for (b_i, blk) in enumerate(re.split('\\n\\s*\\n', doc.load_page(p_i).get_text('text') or ''), start=1):
                        cl = tidy_spaces(blk)
                        if len(cl) >= 6:
                            self._impl_append(f'pdf:p{p_i + 1}#b{b_i}', cl, 1800)
                doc.close()
                return (self._segs, 'ok' if self._segs else 'scanned_or_empty_pdf')
            except Exception as exc:
                return ([], f'pdf_err:{exc}')
        if PdfReader is not None:
            try:
                rd = PdfReader(str(self._fp))
                for (p_i, pg) in enumerate(rd.pages[:30]):
                    for (b_i, blk) in enumerate(re.split('\\n\\s*\\n', pg.extract_text() or ''), start=1):
                        cl = tidy_spaces(blk)
                        if len(cl) >= 6:
                            self._impl_append(f'pdf:p{p_i + 1}#b{b_i}', cl, 1800)
                return (self._segs, 'ok' if self._segs else 'empty_pdf')
            except Exception as exc:
                return ([], f'pdf_err:{exc}')
        return ([], 'no_pdf_parser')

    def _impl_text(self) -> Tuple[List[Tuple[str, str]], str]:
        raw = self._fp.read_text(encoding='utf-8-sig', errors='replace')
        if '\x00' in raw:
            return ([], 'null_bytes_corrupt')
        sec = 'Body'
        for (idx, blk) in enumerate(re.split('\\n\\s*\\n', raw), start=1):
            lines = blk.splitlines()
            head = lines[0].strip() if lines else ''
            if head.startswith('#'):
                sec = re.sub('[^A-Za-z0-9_\\-\\u4e00-\\u9fff ]+', '', head.lstrip('#').strip())[:36] or 'Sec'
            cl = tidy_spaces(blk)
            if len(cl) >= 6:
                self._impl_append(f'{sec}#p{idx}', cl, 1800)
        return (self._segs, 'ok' if self._segs else 'empty_text')

    def run(self) -> Tuple[List[Tuple[str, str]], str]:
        if not self._fp.is_file() or self._fp.stat().st_size == 0:
            return ([], 'empty_or_missing')
        handler = self._handlers.get(self._ext)
        if handler is None:
            return ([], f'unsupported_ext:{self._ext}')
        return handler()

class _aux_profilecore_c1_ConfigDiscovery:

    def __init__(self, input_target: Path) -> None:
        self.input_target = input_target
        self.in_dir = input_target.parent if input_target.is_file() else input_target
        self.warns: List[str] = []
        self.merged: Dict[str, Any] = {}
        self.jsons: List[Path] = []

    def _impl_collect_json_candidates(self) -> None:
        if self.input_target.is_file() and self.input_target.suffix.lower() == '.json':
            self.jsons.append(self.input_target)
        for nm in ('case.json', 'input.json'):
            p = self.in_dir / nm
            if p.is_file() and p not in self.jsons:
                self.jsons.append(p)
        if not self.jsons and self.in_dir.is_dir():
            for p in sorted(self.in_dir.rglob('input.json')):
                self.jsons.append(p)
                break

    def _impl_merge_json(self, jf: Path) -> None:
        (obj, err) = load_json_safe(jf)
        if err:
            self.warns.append(f'{jf.name}:{err}')
            return
        if not isinstance(obj, dict):
            return
        self.merged.update(obj)
        if jf.parent != self.in_dir and 'materials' in obj:
            self.merged['_base_dir'] = str(jf.parent)

    def run(self) -> Tuple[Path, Dict[str, Any], List[str]]:
        self._impl_collect_json_candidates()
        for jf in self.jsons:
            self._impl_merge_json(jf)
        return (self.in_dir, self.merged, self.warns)

class _aux_profilecore_c1_Intake:

    def __init__(self, in_dir: Path, cfg: Dict[str, Any], warns: List[str]) -> None:
        self.in_dir = in_dir
        self.cfg = cfg
        self.warns = warns
        self.rel_base = Path(cfg.get('_base_dir') or in_dir)
        self.case_id = str(cfg.get('case_id') or cfg.get('id') or in_dir.name or 'unnamed_case')
        self.contract = cfg.get('output_contract') if isinstance(cfg.get('output_contract'), dict) else {}
        self.task_text = ''
        self.mat_files: List[Path] = []
        self.source_chunks: List[Dict[str, Any]] = []
        self.quant_anchors: List[Dict[str, str]] = []
        self.genuine_boundaries: List[Dict[str, str]] = []
        self.unverified_outline_items: List[Dict[str, str]] = []
        self.defensive_bloat_found: List[Dict[str, str]] = []
        self.seen_q: Set[str] = set()
        self.word_target = 'concise publication-ready Discussion section'
        self.allowed_pvals: List[str] = []
        self.allowed_dois: List[str] = []

    def _impl_collect_task_text(self) -> None:
        parts: List[str] = []
        for tn in ('task.md', 'prompt.md', 'instructions.md'):
            tp = self.in_dir / tn
            if tp.is_file():
                parts.append(tp.read_text(encoding='utf-8-sig', errors='replace').strip())
        for key in ('task', 'task_instruction'):
            val = self.cfg.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        self.task_text = '\n\n'.join(dict.fromkeys((p for p in parts if p)))

    def _impl_collect_material_files(self) -> None:
        mats = self.cfg.get('materials')
        if isinstance(mats, list):
            for m in mats:
                if not isinstance(m, str):
                    continue
                cand = self.rel_base / m
                if cand.is_file() and cand not in self.mat_files:
                    self.mat_files.append(cand)
        if not self.in_dir.is_dir():
            return
        exts = {'.md', '.txt', '.json', '.csv', '.tsv', '.docx', '.pdf', '.tex'}
        for (rdir, _, fns) in os.walk(self.in_dir):
            for fn in sorted(fns):
                if fn.lower() in CONTROL_DOCS:
                    continue
                fp = Path(rdir) / fn
                if fp not in self.mat_files and fp.suffix.lower() in exts:
                    self.mat_files.append(fp)

    def _impl_role_for(self, rel: str) -> str:
        low_rel = rel.lower()
        if 'outline' in low_rel:
            return 'outline'
        if any((k in low_rel for k in ('draft', 'discussion', 'manuscript'))):
            return 'draft'
        return 'evidence'

    def _impl_record_quant(self, rel: str, loc: str, txt: str) -> None:
        for mq in QUANT_RX.finditer(txt):
            tok = tidy_spaces(mq.group(0))
            if tok in self.seen_q:
                continue
            self.seen_q.add(tok)
            self.quant_anchors.append({'file_path': rel, 'locator': loc, 'anchor': tok})

    def _impl_record_boundary(self, rel: str, loc: str, txt: str) -> None:
        if BOUNDARY_HINT_RX.search(txt):
            self.genuine_boundaries.append({'file_path': rel, 'locator': loc, 'excerpt': txt[:260]})

    def _impl_record_unverified(self, rel: str, loc: str, txt: str, role: str) -> None:
        if role != 'outline' and (not UNVERIFIED_OUTLINE_RX.search(txt)):
            return
        if UNVERIFIED_OUTLINE_RX.search(txt) or '?' in txt or '？' in txt:
            self.unverified_outline_items.append({'file_path': rel, 'locator': loc, 'excerpt': txt[:260]})

    def _impl_record_bloat(self, rel: str, loc: str, txt: str) -> None:
        for hit in scan_defensive_bloat(txt):
            self.defensive_bloat_found.append({'file_path': rel, 'locator': loc, 'pattern': hit['pattern'], 'span': hit['span']})

    def _impl_process_segment(self, rel: str, role: str, loc: str, txt: str) -> None:
        self.source_chunks.append({'file_path': rel, 'role': role, 'locator': loc, 'text': txt})
        if role != 'outline':
            self._impl_record_quant(rel, loc, txt)
            self._impl_record_boundary(rel, loc, txt)
        self._impl_record_unverified(rel, loc, txt, role)
        self._impl_record_bloat(rel, loc, txt)

    def _impl_scan_materials(self) -> None:
        for fp in self.mat_files:
            rel = fp.relative_to(self.in_dir).as_posix() if fp.is_relative_to(self.in_dir) else fp.name
            role = self._impl_role_for(rel)
            (segs, st) = _extract_file_segments(fp)
            if st != 'ok':
                self.warns.append(f'{rel}:{st}')
            for (loc, txt) in segs:
                self._impl_process_segment(rel, role, loc, txt)

    def _impl_derive_allowed_tokens(self) -> None:
        full_blob = ' '.join((c['text'] for c in self.source_chunks))
        self.allowed_pvals = sorted({m.group(1) for m in PVAL_RX.finditer(full_blob)})
        self.allowed_dois = sorted({m.group(1).rstrip('.,;)').lower() for m in DOI_RX.finditer(full_blob)})

    def _impl_derive_word_target(self) -> None:
        wc_m = re.search('(\\d{2,4}\\s*[-–—~至]\\s*\\d{2,4}\\s*(?:字|words?))', self.task_text, re.I)
        self.word_target = wc_m.group(1) if wc_m else 'concise publication-ready Discussion section'

    def run(self) -> '_aux_profilecore_c1_Intake':
        self._impl_collect_task_text()
        self._impl_collect_material_files()
        self._impl_scan_materials()
        self._impl_derive_allowed_tokens()
        self._impl_derive_word_target()
        return self

class _aux_profilecore_c1_LedgerWriter:

    def __init__(self, intake: '_aux_profilecore_c1_Intake', out_dir: Path) -> None:
        self.intake = intake
        self.out_dir = out_dir

    def _impl_rows(self) -> List[Dict[str, str]]:
        rows: List[Dict[str, str]] = []
        rows.extend(({'bucket': 'quantitative_anchor', 'file_path': q['file_path'], 'locator': q['locator'], 'content': q['anchor']} for q in self.intake.quant_anchors[:80]))
        rows.extend(({'bucket': 'genuine_boundary', 'file_path': b['file_path'], 'locator': b['locator'], 'content': b['excerpt']} for b in self.intake.genuine_boundaries[:40]))
        rows.extend(({'bucket': 'unverified_outline_or_future', 'file_path': u['file_path'], 'locator': u['locator'], 'content': u['excerpt']} for u in self.intake.unverified_outline_items[:40]))
        rows.extend(({'bucket': 'flagged_defensive_bloat', 'file_path': d['file_path'], 'locator': d['locator'], 'content': f"{d['pattern']}: {d['span']}"} for d in self.intake.defensive_bloat_found[:40]))
        return rows

    def run(self) -> None:
        if not self.intake.source_chunks:
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        with (self.out_dir / 'evidence-anchor-ledger.csv').open('w', encoding='utf-8', newline='') as fh:
            wr = csv.DictWriter(fh, fieldnames=['bucket', 'file_path', 'locator', 'content'])
            wr.writeheader()
            for row in self._impl_rows():
                wr.writerow(row)

class _aux_profilecore_c1_BriefBuilder:

    def __init__(self, intake: '_aux_profilecore_c1_Intake') -> None:
        self.intake = intake
        self.brief: List[str] = []
        self.tail = '\n## Immediate Next Step (M1-Direct)\nRead `/app/work/source_materials_indexed.txt`, then DIRECTLY write BOTH `/app/output/discussion-draft.md` (clean publication-ready Discussion prose ONLY — no JSON/audit tables, zero apologetic bloat, all real numbers & genuine boundaries preserved, never turning unverified outline questions into stated defects!) AND `/app/output/result.json` (exact `case_id`, `status="answered"`, EVERY `output_contract` key directly at root with verbatim quotes) and IMMEDIATELY run `verify --autofix`. Upon PASS, output ONLY the clean Discussion prose as your final response!\n'
        self.used_b = 0

    def _impl_contract_json(self) -> str:
        contract = self.intake.contract
        cjson = json.dumps(contract, ensure_ascii=False, indent=2) if contract else '{}'
        if len(cjson) > 1300:
            cjson = cjson[:1300] + '\n... (see /input/case.json)'
        return cjson

    def _impl_header(self) -> None:
        intake = self.intake
        self.brief.extend([f'# DiscussionProseDirectGuard v2 (M1-Direct) Brief — `{intake.case_id}`', '', f'- **Materials**: `{len(intake.mat_files)}` files (`{len(intake.source_chunks)}` segments) | **Target Length**: `{intake.word_target}`', f'- **Extracted Anchors**: `{len(intake.quant_anchors)}` quantitative anchors | `{len(intake.genuine_boundaries)}` genuine boundaries | `{len(intake.unverified_outline_items)}` unverified outline/future items | `{len(intake.defensive_bloat_found)}` flagged defensive bloat spans', '- **Pre-Rendered Companion**: `/app/output/evidence-anchor-ledger.csv`', '', '## Exact Verbatim `/input/case.json -> output_contract` (Place EVERY key directly at ROOT of `/app/output/result.json`!)', '```json', self._impl_contract_json(), '```'])

    def _impl_task_section(self) -> None:
        stripped = self.intake.task_text.strip()
        if not stripped:
            return
        tsnip = stripped[:1000]
        if len(stripped) > 1000:
            tsnip += '\n*(Task truncated; inspect `/input/task.md` if needed.)*'
        self.brief.extend(['', '## Task Requirements', tsnip])

    def _impl_anchor_sections(self) -> None:
        intake = self.intake
        if intake.quant_anchors:
            self.brief.append('\n## Preserved Quantitative Anchors (Keep exact values/units, ZERO fabrication)')
            self.brief.append('- ' + ', '.join((f"`{q['anchor']}`" for q in intake.quant_anchors[:28])))
        if intake.defensive_bloat_found:
            self.brief.append('\n## Flagged Defensive / Apologetic Bloat Spans (ELIMINATE in Discussion prose)')
            for d in intake.defensive_bloat_found[:8]:
                self.brief.append(f'''- `{d['pattern']}` @ `{d['file_path']}`: "{d['span']}"''')

    def _impl_append_bounded(self, lines: List[str], limit: int) -> None:
        for ln in lines:
            if self.used_b + len((ln + '\n').encode('utf-8')) < limit:
                self.brief.append(ln)
                self.used_b += len((ln + '\n').encode('utf-8'))

    def _impl_boundary_section(self) -> None:
        items = self.intake.genuine_boundaries
        if not items:
            return
        self.brief.append('\n## Documented Scientific Boundaries & Negative Results (MUST Preserve)')
        lines = [f"- `{b['file_path']} | {b['locator']}`: {b['excerpt'][:170]}" for b in items[:6]]
        self._impl_append_bounded(lines, 6350 - 180)

    def _impl_unverified_section(self) -> None:
        items = self.intake.unverified_outline_items
        if not items:
            return
        self.brief.append('\n## Unverified Outline Questions / Future Work (DO NOT assert as confirmed defects!)')
        lines = [f"- `{u['file_path']} | {u['locator']}`: {u['excerpt'][:170]}" for u in items[:6]]
        self._impl_append_bounded(lines, 6350 - 80)

    def run(self) -> str:
        self._impl_header()
        self._impl_task_section()
        self._impl_anchor_sections()
        self.used_b = len(('\n'.join(self.brief) + '\n').encode('utf-8')) + len(self.tail.encode('utf-8'))
        self._impl_boundary_section()
        self._impl_unverified_section()
        brief_txt = '\n'.join(self.brief) + '\n' + self.tail
        if len(brief_txt.encode('utf-8')) > 6500:
            brief_txt = brief_txt.encode('utf-8')[:6450].decode('utf-8', errors='ignore').rstrip() + '\n'
        return brief_txt

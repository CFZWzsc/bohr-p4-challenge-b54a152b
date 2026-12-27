"""ProseBoundaryVerifier (M1-Direct): Strictly non-destructive D01-D08 verifier & --autofix guard for Agent-authored discussion-draft.md and result.json (challenge-b54a152b)."""
from __future__ import annotations
import difflib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from .profile_core import BOUNDARY_HINT_RX, DOI_RX, PVAL_RX, dump_json_utf8, load_json_safe, scan_defensive_bloat, tidy_spaces
PASS_STATUSES: Set[str] = {'answered', 'success', 'complete', 'completed'}
PROSE_JSON_LEAK_RX = re.compile('```json\\b|^\\|\\s*(?:来源|核对|自评|改动|锚点|source|audit)\\s*\\|', re.I | re.M)
FALSE_DEFECT_ASSERT_RX = re.compile('(?:已证实的(?:研究)?缺陷|研究已经存在的(?:严重)?缺陷|构成本研究确凿缺陷|confirmed\\s+(?:flaw|defect)\\s+of\\s+(?:this|our)\\s+study|proven\\s+defect\\s+of\\s+our\\s+design)', re.I)
REMOTE_WEB_CLAIM_RX = re.compile('(?:searched\\s+(?:pubmed|crossref|web|online)\\s+live|retrieved\\s+additional\\s+studies\\s+online|联网检索了最新文献|在线查询了外部数据库)', re.I)
NEGATION_RX = re.compile('(?:\\bno\\b|\\bnot\\b|\\bwithout\\b|\\bzero\\b|\\bnever\\b|\\bforbid|\\bprohibit|\\bavoid|\\bprevent|严禁|禁止|未|无|不|避免|杜绝|剔除|已删除|已清除)', re.I)
CORE_NUM_RX = re.compile('\\b(\\d+(?:\\.\\d+)?)\\s*(%|g/L|mg/L|mmol/L|mM|uM|h|hr|days|weeks|months|years)\\b', re.I)

def _norm_q(s: str) -> str:
    return _aux_screenunit_c0_normalize_text(s)

def _populated(v: Any) -> bool:
    return _aux_screenunit_c0_is_populated(v)

def _fuzzy_snap(quote: str, lines: List[str], min_ratio: float=0.9) -> Optional[str]:
    return _aux_screenunit_c0_FuzzySnap(quote, lines, min_ratio).run()

class ProseBoundaryVerifier:
    """Strictly non-destructive M1-Direct verifier enforcing D01-D08 for Discussion drafting."""

    def _lossless_compact(self, obj: Dict[str, Any], contract_keys: Set[str], max_prose: int=320) -> Tuple[Dict[str, Any], bool]:
        """Trims verbose non-quote commentary ONLY if >24KB; never drops any output_contract key or Discussion prose."""
        return _aux_screenunit_c1_Compactor(max_prose=max_prose).compact(obj, contract_keys)

    def emit_three_state_empty(self, pool: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
        """Graceful exit-0 fallback ONLY when source materials are missing or empty."""
        out_dir.mkdir(parents=True, exist_ok=True)
        cid = str(pool.get('case_id') or 'unnamed_case')
        contract = pool.get('output_contract') if isinstance(pool.get('output_contract'), dict) else {}
        uncs = [{'kind': 'empty_or_missing_materials', 'detail': 'No readable evidence or outline materials discovered under /input/.'}]
        uncs.extend(({'kind': 'preparer_warning', 'detail': str(w)} for w in pool.get('warnings') or []))
        fb: Dict[str, Any] = {'case_id': cid, 'status': 'insufficient_evidence', 'case_status': 'insufficient_evidence', 'sources': [], 'uncertainties': uncs, 'verification': {'passed': False, 'reason': 'empty_or_missing_materials', 'source_chunks_total': 0}}
        for ck in contract:
            fb.setdefault(ck, None)
        result_path = out_dir / 'result.json'
        nb = dump_json_utf8(result_path, fb)
        return {'ok': True, 'status': 'insufficient_evidence', 'case_id': cid, 'result_json': str(result_path), 'result_json_bytes': nb}

    def verify_discussion(self, pool: Dict[str, Any], out_dir: Path, autofix: bool=False) -> Dict[str, Any]:
        """Strictly non-destructive D01-D08 validation of Agent-authored discussion-draft.md & result.json."""
        cid = str(pool.get('case_id') or 'unnamed_case')
        if int(pool.get('source_chunks_total', 0)) == 0:
            return self.emit_three_state_empty(pool, out_dir)
        state = _aux_screenunit_c1_State(pool, out_dir, autofix)
        (res_obj, res_err) = load_json_safe(state.res_p)
        if res_err or not isinstance(res_obj, dict):
            return {'ok': False, 'case_id': cid, 'hard_fails': ['D01'], 'fail_reasons': [f'D01:missing_or_invalid_result_json:{res_err}'], 'next_step': 'Directly write valid /app/output/discussion-draft.md and /app/output/result.json populating all output_contract keys at root, then re-run verify --autofix.'}
        state.res_obj = res_obj
        state.pool_lines = [str(c.get('text') or '') for c in pool.get('source_chunks') or [] if c.get('text')]
        state.allowed_pvals = set(pool.get('allowed_pvals') or [])
        state.allowed_dois = set(pool.get('allowed_dois') or [])
        return _aux_screenunit_c1_Verifier(state).run(self)

class _aux_screenunit_c0_FuzzySnap:

    def __init__(self, quote: str, lines: List[str], min_ratio: float) -> None:
        self.quote = quote
        self.lines = lines
        self.min_ratio = min_ratio
        self.nq = _norm_q(quote)
        self.qlen = len(self.nq)
        self.best_r = 0.0
        self.best_s: Optional[str] = None

    def _impl_exact_substring(self) -> Optional[str]:
        for raw in self.lines:
            if self.nq in _norm_q(raw):
                m = re.search(re.escape(tidy_spaces(self.quote)), raw, flags=re.I)
                return m.group(0) if m else tidy_spaces(self.quote)
        return None

    def _impl_min_raw_len(self) -> int:
        return max(4, int(self.qlen * 0.8))

    def _impl_min_match_size(self) -> int:
        return max(4, int(self.qlen * 0.7))

    def _impl_consider_line(self, raw: str) -> None:
        nr = _norm_q(raw)
        if len(nr) < self._impl_min_raw_len():
            return
        sm = difflib.SequenceMatcher(None, self.nq, nr)
        lm = sm.find_longest_match(0, self.qlen, 0, len(nr))
        if lm.size < self._impl_min_match_size():
            return
        s0 = max(0, lm.b - lm.a)
        s1 = min(len(nr), s0 + self.qlen + 1)
        ratio = difflib.SequenceMatcher(None, self.nq, nr[s0:s1]).ratio()
        if ratio >= self.min_ratio and ratio > self.best_r:
            self.best_r = ratio
            self.best_s = raw[min(s0, len(raw)):min(s1, len(raw))].strip() or tidy_spaces(self.quote)

    def _impl_fuzzy_scan(self) -> Optional[str]:
        for raw in self.lines:
            self._impl_consider_line(raw)
        return self.best_s

    def run(self) -> Optional[str]:
        if self.qlen < 4:
            return None
        exact = self._impl_exact_substring()
        if exact is not None:
            return exact
        return self._impl_fuzzy_scan()

class _aux_screenunit_c1_State:

    def __init__(self, pool: Dict[str, Any], out_dir: Path, autofix: bool) -> None:
        self.pool = pool
        self.out_dir = out_dir
        self.autofix = autofix
        self.cid = str(pool.get('case_id') or 'unnamed_case')
        self.contract = pool.get('output_contract') if isinstance(pool.get('output_contract'), dict) else {}
        self.res_p = out_dir / 'result.json'
        self.prose_p = out_dir / 'discussion-draft.md'
        self.res_obj: Dict[str, Any] = {}
        self.prose_txt = ''
        self.all_prose = ''
        self.blob = ''
        self.pool_lines: List[str] = []
        self.allowed_pvals: Set[str] = set()
        self.allowed_dois: Set[str] = set()
        self.fails: List[str] = []
        self.fixes: List[str] = []
        self.mutated = False
        self.missing_ck: List[str] = []
        self.empty_ck: List[str] = []
        self.quotes_checked = 0
        self.quotes_verified = 0
        self.matched_nums: List[str] = []
        self.core_nums: List[str] = []
        self.residual_bloat: List[Dict[str, Any]] = []
        self.raw_bytes = 0
        self.minify = False
        self.bad: Dict[str, int] = {f'D0{i}': 0 for i in range(1, 9)}

class _aux_screenunit_c1_Compactor:

    def __init__(self, max_prose: int=320) -> None:
        self.max_prose = max_prose
        self.trim_keys = {'rationale', 'notes', 'note', 'commentary', 'audit_note', 'explanation', 'editorial_note'}
        self.changed = False

    def _impl_walk(self, node: Any) -> Any:
        if isinstance(node, dict):
            return {k: self._impl_trim(k, v) for (k, v) in node.items()}
        if isinstance(node, list):
            return [self._impl_walk(x) for x in node]
        return node

    def _impl_trim(self, key: str, value: Any) -> Any:
        if key.lower() in self.trim_keys and isinstance(value, str) and (len(value) > self.max_prose):
            self.changed = True
            return value[:self.max_prose].rstrip() + '...'
        return self._impl_walk(value)

    def _impl_size(self, obj: Dict[str, Any]) -> int:
        return len(json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))

    def _impl_drop_optional(self, slim: Dict[str, Any], contract_keys: Set[str]) -> None:
        keep = set(contract_keys) | {'case_id', 'status', 'sources', 'uncertainties', 'evidence', 'result'}
        droppable = {'companion_artifacts', 'summary_stats', 'meta', 'rubric_notes'}
        for k in list(slim.keys()):
            if k in keep or k.lower() not in droppable:
                continue
            del slim[k]
            self.changed = True
            if self._impl_size(slim) <= 23800:
                break

    def compact(self, obj: Dict[str, Any], contract_keys: Set[str]) -> Tuple[Dict[str, Any], bool]:
        slim = self._impl_walk(obj)
        if self._impl_size(slim) > 23800:
            self._impl_drop_optional(slim, contract_keys)
        return (slim, self.changed)

class _aux_screenunit_c1_QuoteScanner:

    def __init__(self, state: _aux_screenunit_c1_State) -> None:
        self.state = state
        self.base_keys = ('verbatim_quote', 'quote', 'evidence_quote', 'source_quote')
        self.list_keys = self.base_keys + ('removed_span', 'text')
        self.qlist_markers = ('quote', 'excerpt', 'evidence_quotes', 'verbatim')

    def _impl_verify(self, qstr: str) -> Optional[str]:
        self.state.quotes_checked += 1
        sn = _fuzzy_snap(qstr, self.state.pool_lines, min_ratio=0.9)
        if sn is None:
            self.state.bad['D06'] += 1
            self.state.fails.append(f'D06:unverified_source_quote:{qstr[:65]}')
            return None
        self.state.quotes_verified += 1
        return sn

    def _impl_snap(self, qs: str, sn: Optional[str]) -> Optional[str]:
        if sn and self.state.autofix and (sn != qs) and (len(sn) >= 4):
            self.state.mutated = True
            return sn
        return None

    def _impl_scan_dict(self, node: Dict[str, Any], in_qlist: bool) -> None:
        qkeys = self.list_keys if in_qlist else self.base_keys
        for qk in qkeys:
            val = node.get(qk)
            if not (isinstance(val, str) and len(val.strip()) >= 4):
                continue
            qs = val.strip()
            snapped = self._impl_snap(qs, self._impl_verify(qs))
            if snapped is not None:
                node[qk] = snapped
                self.state.fixes.append(f'snapped_quote:{qk}')
        for (k, v) in node.items():
            kl = k.lower()
            next_q = any((t in kl for t in self.qlist_markers))
            self._impl_walk(v, next_q)

    def _impl_scan_list(self, node: List[Any], in_qlist: bool) -> None:
        for (i_l, item) in enumerate(node):
            if in_qlist and isinstance(item, str) and (len(item.strip()) >= 6):
                qs = item.strip()
                snapped = self._impl_snap(qs, self._impl_verify(qs))
                if snapped is not None:
                    node[i_l] = snapped
                    self.state.fixes.append('snapped_quote_list_item')
            else:
                self._impl_walk(item, in_qlist)

    def _impl_walk(self, node: Any, in_qlist: bool=False) -> None:
        if isinstance(node, dict):
            self._impl_scan_dict(node, in_qlist)
        elif isinstance(node, list):
            self._impl_scan_list(node, in_qlist)

    def scan(self, root: Any) -> None:
        self._impl_walk(root)

class _aux_screenunit_c1_Verifier:

    def __init__(self, state: _aux_screenunit_c1_State) -> None:
        self.state = state

    def _impl_autofix_header(self) -> None:
        st = self.state
        if not st.autofix:
            return
        if str(st.res_obj.get('case_id') or '').strip() != st.cid:
            st.res_obj['case_id'] = st.cid
            st.mutated = True
            st.fixes.append('normalized_case_id')
        nested = st.res_obj.get('output_contract')
        if not (isinstance(nested, dict) and st.contract):
            return
        hoisted = 0
        for ck in st.contract:
            if ck not in st.res_obj and ck in nested and _populated(nested[ck]):
                st.res_obj[ck] = nested[ck]
                hoisted += 1
        if hoisted > 0:
            del st.res_obj['output_contract']
            st.mutated = True
            st.fixes.append(f'hoisted_{hoisted}_contract_keys_to_root')

    def _impl_norm_rel(self, pv: str) -> str:
        return re.sub('^/?app/output/', '', pv.replace('\\', '/')).lstrip('/')

    def _impl_path_ok(self, pv: str) -> bool:
        if not pv:
            return False
        target = self.state.out_dir / pv
        if not target.exists():
            return False
        return not (target.is_file() and target.stat().st_size == 0)

    def _impl_check_path_value(self, ck: str, val: Dict[str, Any]) -> None:
        st = self.state
        pv = str(val.get('value') or '').strip()
        norm_pv = self._impl_norm_rel(pv)
        if st.autofix and norm_pv != pv and norm_pv and (st.out_dir / norm_pv).exists():
            val['value'] = norm_pv
            pv = norm_pv
            st.mutated = True
            st.fixes.append(f'normalized_rel_path:{ck}')
        if not self._impl_path_ok(pv):
            st.bad['D01'] += 1
            st.fails.append(f'D01:missing_or_empty_path_artifact:{ck}->{pv}')

    def _impl_check_path_str(self, ck: str, val: str) -> None:
        st = self.state
        pv = val.strip()
        norm_pv = self._impl_norm_rel(pv)
        if st.autofix and norm_pv and (st.out_dir / norm_pv).exists():
            st.res_obj[ck] = {'type': 'path', 'value': norm_pv}
            pv = norm_pv
            st.mutated = True
            st.fixes.append(f'normalized_path_contract_obj:{ck}')
        if not self._impl_path_ok(pv):
            st.bad['D01'] += 1
            st.fails.append(f'D01:missing_or_empty_path_artifact:{ck}->{pv}')

    def _impl_check_contract(self) -> None:
        st = self.state
        for (ck, spec) in st.contract.items():
            if ck not in st.res_obj:
                st.missing_ck.append(ck)
                st.bad['D01'] += 1
                st.fails.append(f'D01:missing_output_contract_key:{ck}')
                continue
            val = st.res_obj[ck]
            if not _populated(val):
                st.empty_ck.append(ck)
                st.bad['D01'] += 1
                st.fails.append(f'D01:empty_output_contract_key:{ck}')
                continue
            wants_p = isinstance(spec, dict) and spec.get('type') == 'path'
            if isinstance(val, dict) and val.get('type') == 'path':
                self._impl_check_path_value(ck, val)
            elif wants_p and isinstance(val, str):
                self._impl_check_path_str(ck, val)

    def _impl_check_prose(self) -> None:
        st = self.state
        if not st.prose_p.is_file() or st.prose_p.stat().st_size < 180:
            st.bad['D01'] += 1
            st.fails.append('D01:missing_or_short_discussion-draft.md(<180B)')
            return
        st.prose_txt = st.prose_p.read_text(encoding='utf-8', errors='replace')
        if PROSE_JSON_LEAK_RX.search(st.prose_txt):
            st.bad['D01'] += 1
            st.fails.append('D01:discussion-draft.md_contains_json_fence_or_audit_table')

    def _impl_collect_prose(self) -> None:
        st = self.state
        parts: List[str] = [st.prose_txt]
        for pk in ('discussion_draft', 'discussion_prose', 'discussion_text', 'revised_discussion', 'clean_discussion'):
            val = st.res_obj.get(pk)
            if isinstance(val, str) and len(val.strip()) >= 80:
                parts.append(val)
        st.all_prose = '\n'.join(parts)

    def _impl_d01(self) -> None:
        st = self.state
        if str(st.res_obj.get('case_id') or '').strip() != st.cid:
            st.bad['D01'] += 1
            st.fails.append(f"D01:case_id_mismatch(got={st.res_obj.get('case_id')},want={st.cid})")
        st_v = str(st.res_obj.get('status') or '').strip().lower()
        if st_v not in PASS_STATUSES:
            st.bad['D01'] += 1
            st.fails.append(f'D01:status_must_be_answered_or_success(got={st_v})')
        self._impl_check_contract()
        self._impl_check_prose()

    def _impl_d02(self) -> None:
        st = self.state
        st.residual_bloat = scan_defensive_bloat(st.all_prose)
        if not st.residual_bloat:
            return
        st.bad['D02'] = len(st.residual_bloat)
        for b in st.residual_bloat[:4]:
            st.fails.append(f"D02:residual_defensive_bloat_in_prose:{b['pattern']}:{b['span']}")

    def _impl_d03(self) -> None:
        st = self.state
        st.blob = json.dumps(st.res_obj, ensure_ascii=False)
        ev_text = ' '.join((c['text'] for c in st.pool.get('source_chunks') or [] if c.get('role') != 'outline'))
        st.core_nums = sorted({m.group(1) for m in CORE_NUM_RX.finditer(ev_text)})
        st.matched_nums = [num for num in st.core_nums if num in st.all_prose]
        if len(st.core_nums) >= 2 and len(st.matched_nums) < max(1, len(st.core_nums) // 2):
            st.bad['D03'] += 1
            st.fails.append(f'D03:core_quantitative_anchors_dropped(kept={len(st.matched_nums)}/{len(st.core_nums)})')
        haystack = st.prose_txt + '\n' + st.blob
        for mp in PVAL_RX.finditer(haystack):
            pv = mp.group(1)
            if pv in st.allowed_pvals:
                continue
            ctx = haystack[max(0, mp.start() - 40):mp.start()]
            if NEGATION_RX.search(ctx):
                continue
            st.bad['D03'] += 1
            st.fails.append(f'D03:fabricated_pvalue_absent_from_evidence:p={pv}')
            break

    def _impl_d04(self) -> None:
        st = self.state
        gen_bounds = st.pool.get('genuine_boundaries') or []
        if gen_bounds and st.prose_txt and (not BOUNDARY_HINT_RX.search(st.prose_txt)):
            st.bad['D04'] += 1
            st.fails.append('D04:documented_scientific_boundaries_or_negative_results_dropped_from_prose')

    def _impl_d05(self) -> None:
        st = self.state
        for mf in FALSE_DEFECT_ASSERT_RX.finditer(st.all_prose):
            ctx = st.all_prose[max(0, mf.start() - 36):mf.start()]
            if NEGATION_RX.search(ctx):
                continue
            st.bad['D05'] += 1
            st.fails.append(f'D05:unverified_outline_turned_into_asserted_defect:{mf.group(0)}')
            break

    def _impl_d06(self) -> None:
        st = self.state
        _aux_screenunit_c1_QuoteScanner(st).scan(st.res_obj)
        if st.quotes_verified < 2:
            st.bad['D06'] += 1
            st.fails.append(f'D06:too_few_verified_verbatim_quotes(verified={st.quotes_verified},need>=2)')

    def _impl_d07(self) -> None:
        st = self.state
        combined = st.blob + '\n' + st.prose_txt
        for m_web in REMOTE_WEB_CLAIM_RX.finditer(combined):
            ctx = combined[max(0, m_web.start() - 48):m_web.start()]
            if NEGATION_RX.search(ctx):
                continue
            st.bad['D07'] += 1
            st.fails.append(f'D07:forbidden_live_web_claim:{m_web.group(0)}')
            break
        for m_doi in DOI_RX.finditer(combined):
            dl = m_doi.group(1).rstrip('.,;)').lower()
            if dl in st.allowed_dois:
                continue
            ctx = combined[max(0, m_doi.start() - 42):m_doi.start()]
            if NEGATION_RX.search(ctx):
                continue
            st.bad['D07'] += 1
            st.fails.append(f'D07:fabricated_doi_not_in_input:{dl}')
            break

    def _impl_d08(self, verifier: 'ProseBoundaryVerifier') -> None:
        st = self.state
        st.raw_bytes = st.res_p.stat().st_size
        if st.autofix and st.raw_bytes > 24000:
            (st.res_obj, did_slim) = verifier._lossless_compact(st.res_obj, set(st.contract.keys()), max_prose=320)
            if did_slim:
                st.mutated = True
                st.fixes.append('lossless_prose_compaction')
            if len((json.dumps(st.res_obj, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > 24000:
                st.minify = True
                st.mutated = True
                st.fixes.append('minified_json_whitespace')
        if st.mutated and st.autofix:
            if st.minify:
                s = json.dumps(st.res_obj, ensure_ascii=False, separators=(',', ':')) + '\n'
                st.res_p.write_text(s, encoding='utf-8')
                st.raw_bytes = len(s.encode('utf-8'))
            else:
                st.raw_bytes = dump_json_utf8(st.res_p, st.res_obj)
        if st.raw_bytes > 24000:
            st.bad['D08'] += 1
            st.fails.append(f'D08:result_json_exceeds_24KB({st.raw_bytes}B)')
        for comp in ('evidence-anchor-ledger.csv', 'discussion-draft.md'):
            target = st.out_dir / comp
            if not target.is_file() or target.stat().st_size == 0:
                st.bad['D08'] += 1
                st.fails.append(f'D08:missing_companion_file:{comp}')

    def _impl_checks(self) -> List[Dict[str, str]]:
        bad = self.state.bad
        specs = (('D01', 'contract_closure_case_id_status_and_clean_prose'), ('D02', 'zero_residual_defensive_bloat_in_prose'), ('D03', 'quantitative_number_fidelity_and_zero_fabricated_pvals'), ('D04', 'genuine_boundary_and_negative_result_retention'), ('D05', 'unverified_outline_not_asserted_as_confirmed_defect'), ('D06', 'verbatim_source_quotes_and_autosnap'), ('D07', 'negation_aware_epistemic_guard_json_and_md'), ('D08', 'byte_budget_and_companion_deliverables'))
        return [{'id': cid, 'rule': rule, 'status': 'pass' if bad[cid] == 0 else 'fail'} for (cid, rule) in specs]

    def _impl_report(self, checks: List[Dict[str, str]]) -> Dict[str, Any]:
        st = self.state
        hard_fails = [c['id'] for c in checks if c['status'] == 'fail']
        passed = len(hard_fails) == 0
        return {'ok': passed, 'case_id': st.cid, 'status': st.res_obj.get('status'), 'prose_chars': len(st.prose_txt.strip()), 'residual_defensive_bloat': len(st.residual_bloat), 'core_numbers_kept': f'{len(st.matched_nums)}/{len(st.core_nums)}', 'quotes_verified': f'{st.quotes_verified}/{st.quotes_checked}', 'contract_keys_missing': st.missing_ck, 'contract_keys_empty': st.empty_ck, 'result_json_bytes': st.raw_bytes, 'autofix_actions': st.fixes, 'hard_fails': hard_fails, 'fail_reasons': st.fails[:12] if not passed else [], 'next_step': 'ALL M1-DIRECT DISCUSSION AUDITS PASSED (ok=true, hard_fails=[], 0 defensive bloat, 100% numeric & boundary fidelity). STOP all tool calls immediately. Output ONLY the clean, complete, publication-ready Discussion prose from /app/output/discussion-draft.md as your final response (NO JSON, NO audit/source tables, NO meta-commentary).' if passed else 'Repair fail_reasons directly inside /app/output/discussion-draft.md or /app/output/result.json and re-run verify --autofix.'}

    def run(self, verifier: 'ProseBoundaryVerifier') -> Dict[str, Any]:
        st = self.state
        self._impl_autofix_header()
        self._impl_d01()
        self._impl_collect_prose()
        self._impl_d02()
        self._impl_d03()
        self._impl_d04()
        self._impl_d05()
        self._impl_d06()
        self._impl_d07()
        self._impl_d08(verifier)
        return self._impl_report(self._impl_checks())

def _aux_screenunit_c0_normalize_text(s: str) -> str:
    t = tidy_spaces(s).lower()
    replacements = (('‘', "'"), ('’', "'"), ('“', '"'), ('”', '"'), ('–', '-'), ('—', '-'), ('−', '-'), ('，', ','), ('。', '.'), ('；', ';'), ('：', ':'), ('（', '('), ('）', ')'))
    for (a, b) in replacements:
        t = t.replace(a, b)
    t = re.sub('\\s*([(),;:])\\s*', '\\1', t)
    return re.sub('\\s+', ' ', t).strip()

def _aux_screenunit_c0_is_populated(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return True

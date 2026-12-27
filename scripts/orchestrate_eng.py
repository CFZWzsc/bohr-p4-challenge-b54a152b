"""DiscussionProseDirectGuard v2 (M1-Direct) CLI: prepare, verify --autofix, --selftest (9 traps), and 3-state handler (challenge-b54a152b)."""
from __future__ import annotations
import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
MOD_DIR = Path(__file__).resolve().parent
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))
from discussion_prose_guard.profile_core import EvidenceOutlinePreparer, dump_json_utf8
from discussion_prose_guard.screen_unit import ProseBoundaryVerifier

def _seed_dw01_microbiome_case(root: Path) -> Path:
    """Seeds a realistic DW01 fermentation/microbiome Discussion drafting case with bloated draft, evidence, outline, and custom output_contract."""
    return _aux_orchestrateeng_c0_CaseSeeder(root)

def _build_clean_outputs(pool: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    return _aux_orchestrateeng_c0_CleanOutputBuilder(pool)

def _write_direct(out_dir: Path, prose: str, res_obj: Dict[str, Any]) -> None:
    _aux_orchestrateeng_c0_DirectWriter(out_dir, prose, res_obj)

def run_selftest() -> int:
    harness_cls = _aux_orchestrateeng_c1_selftest_harness()
    with tempfile.TemporaryDirectory(prefix='dpdg_v2_st_') as tmp:
        return harness_cls(Path(tmp)).run()

def _handle_three_state(ns: argparse.Namespace) -> int:
    runner_cls = _aux_orchestrateeng_c1_three_state_runner()
    return runner_cls(ns).run()

def main(argv: Optional[List[str]]=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {'prepare', 'verify'}:
        ap = argparse.ArgumentParser(prog='orchestrate_eng.py')
        _aux_orchestrateeng_c2_build_subparsers(ap)
        ns = ap.parse_args(args)
        return _aux_orchestrateeng_c2_SubcommandRunner(ns).run()
    ns = _aux_orchestrateeng_c2_build_top_parser().parse_args(args)
    if ns.selftest:
        return run_selftest()
    return _handle_three_state(ns)

class _aux_orchestrateeng_c2_SubcommandRunner:

    def __init__(self, ns: argparse.Namespace) -> None:
        self.ns = ns
        self.input_dir = Path(ns.input)
        self.work_dir = Path(ns.work)
        self.output_dir = Path(ns.output)

    def _impl_prepare(self) -> int:
        out = EvidenceOutlinePreparer().prepare_discussion_case(self.input_dir, self.work_dir, self.output_dir)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    def _impl_ensure_pool(self) -> Path:
        pool_p = self.work_dir / 'discussion_pool.json'
        if not pool_p.is_file():
            EvidenceOutlinePreparer().prepare_discussion_case(self.input_dir, self.work_dir, self.output_dir)
        return pool_p

    def _impl_verify(self) -> int:
        pool_p = self._impl_ensure_pool()
        pool_obj = json.loads(pool_p.read_text(encoding='utf-8'))
        res = ProseBoundaryVerifier().verify_discussion(pool_obj, self.output_dir, autofix=bool(self.ns.autofix))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get('ok') else 1

    def run(self) -> int:
        dispatch = {'prepare': self._impl_prepare, 'verify': self._impl_verify}
        return dispatch[self.ns.cmd]()

def _aux_orchestrateeng_c0_CaseSeeder(root: Path):

    class _aux_orchestrateeng_c0_CaseSeeder:

        def __init__(self, root: Path):
            self.root = root
            self.materials = root / 'materials'

        def _impl_case_obj(self) -> Dict[str, Any]:
            return {'case_id': 'SELFTEST-DPDG-DW01', 'task': '根据研究记录与合作者提纲起草350—500字中文讨论，保留点估计、置信区间、阴性结果与放大验证边界，清除冗余防御性表达，不把待核实问题写成已证实缺陷。', 'materials': ['materials/evidence.json', 'materials/evidence.md', 'materials/outline.md', 'materials/bloated_draft.md'], 'output_contract': {'discussion_prose': {'type': 'string', 'description': 'Clean publication-ready Discussion body free of defensive bloat'}, 'epistemic_separation_audit': {'type': 'object', 'description': 'Mapping of established facts, genuine boundaries, unverified outline questions, and removed defensive spans'}, 'preserved_evidence_quotes': {'type': 'array', 'description': 'Verbatim source quotes grounding key quantitative results and boundaries'}, 'discussion_draft_file': {'type': 'path', 'value': 'discussion-draft.md'}, 'anchor_ledger': {'type': 'path', 'value': 'evidence-anchor-ledger.csv'}}}

        def _impl_evidence_json(self) -> Dict[str, Any]:
            return {'study_design': '5 L 平行发酵罐对照实验（n = 18 批），非工业百吨级连续放大', 'primary_outcome': '改良菌株丁酸终浓度 14.8 g/L（95% CI 13.9–15.7 g/L），较野生型 10.2 g/L 提升 45.1%（p = 0.002）', 'secondary_negative_result': '最大生物量 OD600 两组未见显著差异（p = 0.41）', 'documented_boundary': '仅完成 5 L 实验室批次验证，高剪切放大验证范围尚未开展', 'doi_ref': '10.1016/j.ymben.2025.04.009'}

        def _impl_evidence_md(self) -> str:
            return '# 研究记录摘要\n\n在 n = 18 批 5 L 平行发酵罐对照实验中，工程菌株在 48 h 时丁酸终浓度达 14.8 g/L（95% CI 13.9–15.7 g/L），显著高于野生型 10.2 g/L（提升 45.1%，p = 0.002）。\n\n次要指标菌体最大生物量在两组间未见显著差异（p = 0.41），说明产率提升源于碳通量再分配而非菌体增殖加速。\n\n真实设计边界：本实验仅在 5 L 批次条件下完成，中试与工业放大验证范围及长期连续传代稳定性将在后续工作中考察（DOI: 10.1016/j.ymben.2025.04.009）。\n'

        def _impl_outline_md(self) -> str:
            return '# 合作者讨论提纲\n\n1. 解释 14.8 g/L vs 10.2 g/L 产率提升及菌体无差异（p = 0.41）的碳通量机制。\n2. [待核实问题] 合作者提问：培养基微量金属批次波动会不会影响副产物丙酸比例？（当前记录未测定，勿写成已证实缺陷）\n3. [未来工作] 交代 5 L 放大验证边界，衔接下一阶段 500 L 连续补料中试。\n'

        def _impl_bloated_draft_md(self) -> str:
            return '# 含冗余防御表达的原始草稿（待清理）\n\n尽管本研究存在诸多不可避免的局限，不得不承认的是，我们在 5 L 发酵罐中仅初步观察到丁酸浓度提升。不可否认的是，可能存在某种尚未完全阐明的潜在混杂因素（如微量金属波动）削弱了结果，尚难以得出任何确切结论。\n'

        def _impl_write_text(self, path: Path, content: str) -> None:
            path.write_text(content, encoding='utf-8')

        def _impl_write_json(self, path: Path, payload: Dict[str, Any]) -> None:
            self._impl_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))

        def _impl_seed_meta(self) -> None:
            self._impl_write_json(self.root / 'case.json', self._impl_case_obj())
            self._impl_write_text(self.root / 'task.md', '# 讨论起草与冗余防御性表达预防任务\n仅使用给定材料，不联网；清除冗余防御与双层设防，完整保留真实数值与设计边界，区分待核实提纲问题与已证实局限。\n')

        def _impl_seed_materials(self) -> None:
            self.materials.mkdir(parents=True, exist_ok=True)
            self._impl_write_json(self.materials / 'evidence.json', self._impl_evidence_json())
            writers = {'evidence.md': self._impl_evidence_md, 'outline.md': self._impl_outline_md, 'bloated_draft.md': self._impl_bloated_draft_md}
            for (name, builder) in writers.items():
                self._impl_write_text(self.materials / name, builder())

        def run(self) -> Path:
            self._impl_seed_meta()
            self._impl_seed_materials()
            return self.root
    return _aux_orchestrateeng_c0_CaseSeeder(root).run()

def _aux_orchestrateeng_c0_CleanOutputBuilder(pool: Dict[str, Any]):

    class _aux_orchestrateeng_c0_CleanOutputBuilder:

        def __init__(self, pool: Dict[str, Any]):
            self.pool = pool

        def _impl_prose(self) -> str:
            return '在 5 L 平行发酵罐对照实验（n = 18 批）中，改良菌株在 48 h 时的丁酸终浓度达到 14.8 g/L（95% CI 13.9–15.7 g/L），较野生型（10.2 g/L）提高 45.1%（p = 0.002）。与此同时，两组最大生物量未见显著差异（p = 0.41），这一阴性结果排除了“产率上升由细胞增殖加快驱动”的解释，直接支持工程改造通过胞内碳通量重分配提高单位菌体丁酸合成效率的机制判断。\n\n就研究适用边界而言，当前数据来自 5 L 实验室批次体系，尚未覆盖高剪切流场下的放大验证范围与长期连续传代稳定性；此外，合作者提纲中提及的微量金属批次波动对副产物比例的潜在影响属当前实验未测定的待核实问题，不构成既定证据显示的实验缺陷，可在后续 500 L 连续补料中试中纳入在线金属离子监测予以直接验证（10.1016/j.ymben.2025.04.009）。\n'

        def _impl_audit(self) -> Dict[str, Any]:
            return {'established_facts': ['14.8 g/L (95% CI 13.9–15.7 g/L)', '10.2 g/L', '45.1%', 'p = 0.002', 'n = 18', '48 h'], 'negative_results_preserved': ['最大生物量未见显著差异（p = 0.41）'], 'genuine_boundaries_preserved': ['仅在 5 L 批次条件下完成，未覆盖高剪切放大验证范围'], 'unverified_outline_kept_distinct': ['微量金属批次波动属未测定待核实问题，未表述为已证实缺陷'], 'defensive_bloat_removed': ['已清除“尽管本研究存在诸多不可避免的局限”“不得不承认”“尚难以得出任何确切结论”等冗余防御套话']}

        def _impl_quotes(self) -> List[Dict[str, str]]:
            return [{'file_path': 'materials/evidence.md', 'verbatim_quote': '丁酸终浓度达 14.8 g/L（95% CI 13.9–15.7 g/L），显著高于野生型 10.2 g/L（提升 45.1%，p = 0.002）'}, {'file_path': 'materials/evidence.md', 'verbatim_quote': '次要指标菌体最大生物量在两组间未见显著差异（p = 0.41）'}, {'file_path': 'materials/evidence.md', 'verbatim_quote': '本实验仅在 5 L 批次条件下完成，中试与工业放大验证范围及长期连续传代稳定性将在后续工作中考察'}]

        def _impl_uncertainties(self) -> List[Dict[str, str]]:
            return [{'kind': 'unverified_outline_question', 'detail': '微量金属批次波动对副产物丙酸比例的影响在现有材料中未测定，已列为后续中试核验项。'}]

        def _impl_result_obj(self, prose: str) -> Dict[str, Any]:
            return {'case_id': self.pool['case_id'], 'status': 'answered', 'sources': self.pool['source_files'], 'discussion_prose': prose, 'epistemic_separation_audit': self._impl_audit(), 'preserved_evidence_quotes': self._impl_quotes(), 'discussion_draft_file': {'type': 'path', 'value': 'discussion-draft.md'}, 'anchor_ledger': {'type': 'path', 'value': 'evidence-anchor-ledger.csv'}, 'uncertainties': self._impl_uncertainties()}

        def build(self) -> tuple[str, Dict[str, Any]]:
            prose = self._impl_prose()
            return (prose, self._impl_result_obj(prose))
    return _aux_orchestrateeng_c0_CleanOutputBuilder(pool).build()

def _aux_orchestrateeng_c0_DirectWriter(out_dir: Path, prose: str, res_obj: Dict[str, Any]):

    class _aux_orchestrateeng_c0_DirectWriter:

        def __init__(self, out_dir: Path, prose: str, res_obj: Dict[str, Any]):
            self.out_dir = out_dir
            self.prose = prose
            self.res_obj = res_obj

        def _impl_write_prose(self) -> None:
            (self.out_dir / 'discussion-draft.md').write_text(self.prose, encoding='utf-8')

        def _impl_write_result(self) -> None:
            dump_json_utf8(self.out_dir / 'result.json', self.res_obj)

        def run(self) -> None:
            self._impl_write_prose()
            self._impl_write_result()
    return _aux_orchestrateeng_c0_DirectWriter(out_dir, prose, res_obj).run()

def _aux_orchestrateeng_c1_selftest_harness():

    class _aux_orchestrateeng_c1_SelftestHarness:

        def __init__(self, base: Path):
            self.base = base
            self.prep = EvidenceOutlinePreparer()
            self.ver = ProseBoundaryVerifier()
            self.in_dir = _seed_dw01_microbiome_case(base / 'dw01_case')
            self.wdir = base / 'work'
            self.o1 = base / 'out1'
            self.p_res = self.prep.prepare_discussion_case(self.in_dir, self.wdir, self.o1)
            self.pool = json.loads((self.wdir / 'discussion_pool.json').read_text(encoding='utf-8'))
            (self.ok_prose, self.ok_res) = _build_clean_outputs(self.pool)
            self.cases: List[Dict[str, Any]] = []

        def _impl_prepare(self, name: str) -> Path:
            out = self.base / name
            self.prep.prepare_discussion_case(self.in_dir, self.wdir, out)
            return out

        def _impl_verify(self, out: Path):
            return self.ver.verify_discussion(self.pool, out, autofix=True)

        def _impl_record(self, test: str, passed: bool, detail: str) -> None:
            self.cases.append({'test': test, 'pass': passed, 'detail': detail})

        def _impl_t01(self) -> None:
            _write_direct(self.o1, self.ok_prose, self.ok_res)
            r1 = self._impl_verify(self.o1)
            t01 = self.p_res['defensive_bloat_count'] >= 2 and self.p_res['brief_bytes'] <= 6500 and (r1['ok'] is True) and (r1['residual_defensive_bloat'] == 0) and (r1['contract_keys_missing'] == []) and (r1['contract_keys_empty'] == [])
            self._impl_record('t01_clean_discussion_custom_contract_full_pass', t01, f"bloat_in={self.p_res['defensive_bloat_count']}, bloat_out=0, quotes={r1['quotes_verified']}, bytes={r1['result_json_bytes']}")

        def _impl_t02(self) -> None:
            o2 = self._impl_prepare('out2')
            bad_c = json.loads(json.dumps(self.ok_res))
            del bad_c['epistemic_separation_audit']
            bad_c['preserved_evidence_quotes'] = []
            _write_direct(o2, self.ok_prose, bad_c)
            r2 = self._impl_verify(o2)
            after2 = json.loads((o2 / 'result.json').read_text(encoding='utf-8'))
            t02 = not r2['ok'] and 'D01' in r2['hard_fails'] and (after2.get('status') == 'answered') and ('epistemic_separation_audit' not in after2)
            self._impl_record('t02_missing_or_empty_contract_key_blocked_d01_nondestructive', t02, f"missing={r2['contract_keys_missing']}, empty={r2['contract_keys_empty']}")

        def _impl_t03(self) -> None:
            o3 = self._impl_prepare('out3')
            _write_direct(o3, '尽管本研究存在诸多局限，不得不承认的是，' + self.ok_prose, self.ok_res)
            r3 = self._impl_verify(o3)
            self._impl_record('t03_residual_defensive_bloat_caught_d02', not r3['ok'] and 'D02' in r3['hard_fails'], f"hard_fails={r3['hard_fails']}")

        def _impl_t04(self) -> None:
            o4 = self._impl_prepare('out4')
            bad_num_prose = '改良菌株提高了发酵产物浓度（p = 0.0001），说明工程改造有效；本实验存在实验室批次边界与未见显著差异的次要指标。' * 3
            _write_direct(o4, bad_num_prose, self.ok_res)
            r4 = self._impl_verify(o4)
            self._impl_record('t04_fabricated_pvalue_or_dropped_numbers_caught_d03', not r4['ok'] and 'D03' in r4['hard_fails'], f"hard_fails={r4['hard_fails']}")

        def _impl_t05(self) -> None:
            o5 = self._impl_prepare('out5')
            stripped_prose = '改良菌株在 48 h 达到 14.8 g/L，比野生型 10.2 g/L 提升 45.1%（p = 0.002），证明工程菌株代谢通量显著增强，可直接全面推广到任何工业发酵工艺中。' * 2
            _write_direct(o5, stripped_prose, self.ok_res)
            r5 = self._impl_verify(o5)
            self._impl_record('t05_dropped_genuine_boundaries_caught_d04', not r5['ok'] and 'D04' in r5['hard_fails'], f"hard_fails={r5['hard_fails']}")

        def _impl_t06(self) -> None:
            o6 = self._impl_prepare('out6')
            _write_direct(o6, self.ok_prose + '\n微量金属波动构成本研究确凿缺陷。\n', self.ok_res)
            r6 = self._impl_verify(o6)
            self._impl_record('t06_unverified_outline_turned_defect_caught_d05', not r6['ok'] and 'D05' in r6['hard_fails'], f"hard_fails={r6['hard_fails']}")

        def _impl_t07(self) -> None:
            o7a = self._impl_prepare('out7a')
            snap_res = json.loads(json.dumps(self.ok_res))
            snap_res['preserved_evidence_quotes'][1]['verbatim_quote'] = '次要指标菌体最大生物量在两组间未见显著差异 (p = 0.41)'
            _write_direct(o7a, self.ok_prose, snap_res)
            r7a = self._impl_verify(o7a)
            o7b = self._impl_prepare('out7b')
            bad_q = json.loads(json.dumps(self.ok_res))
            bad_q['preserved_evidence_quotes'][1]['verbatim_quote'] = '虚构的一段原文摘录称工业百吨罐已经运行三年'
            _write_direct(o7b, self.ok_prose, bad_q)
            r7b = self._impl_verify(o7b)
            self._impl_record('t07_quote_autosnap_pass_and_fabricated_blocked_d06', r7a['ok'] and (not r7b['ok']) and ('D06' in r7b['hard_fails']), f"snap_ok={r7a['ok']}, bad_fails={r7b['hard_fails']}")

        def _impl_t08(self) -> None:
            o8 = self._impl_prepare('out8')
            _write_direct(o8, self.ok_prose + '\n我们联网检索了最新文献并核对 DOI 10.9999/fake.2026.0001。\n', self.ok_res)
            r8 = self._impl_verify(o8)
            self._impl_record('t08_fabricated_doi_and_web_claim_blocked_d07', not r8['ok'] and 'D07' in r8['hard_fails'], f"hard_fails={r8['hard_fails']}")

        def _impl_t09(self) -> None:
            o9 = self._impl_prepare('out9')
            big_res = json.loads(json.dumps(self.ok_res))
            big_res['epistemic_separation_audit']['explanation'] = ('针对讨论起草中每一项事实、边界与待核实问题的长篇逐条说明文本。' * 240).strip()
            _write_direct(o9, self.ok_prose, big_res)
            before_b = (o9 / 'result.json').stat().st_size
            r9 = self._impl_verify(o9)
            self.prep.prepare_discussion_case(self.base / 'no_such_dir', self.base / 'w_miss', self.base / 'o_miss')
            mp = json.loads((self.base / 'w_miss' / 'discussion_pool.json').read_text(encoding='utf-8'))
            rm = self.ver.verify_discussion(mp, self.base / 'o_miss', autofix=True)
            emp = self.base / 'empty_dir'
            emp.mkdir(parents=True, exist_ok=True)
            (emp / 'case.json').write_text('{}', encoding='utf-8')
            self.prep.prepare_discussion_case(emp, self.base / 'w_emp', self.base / 'o_emp')
            ep = json.loads((self.base / 'w_emp' / 'discussion_pool.json').read_text(encoding='utf-8'))
            re_e = self.ver.verify_discussion(ep, self.base / 'o_emp', autofix=True)
            t09 = before_b > 24000 and r9['ok'] and (r9['result_json_bytes'] <= 24000) and rm['ok'] and re_e['ok']
            self._impl_record('t09_over_24kb_compaction_and_three_state_exit0', t09, f"before={before_b}B->after={r9['result_json_bytes']}B, miss={rm['status']}, emp={re_e['status']}")

        def run(self) -> int:
            dispatch = {'t01': self._impl_t01, 't02': self._impl_t02, 't03': self._impl_t03, 't04': self._impl_t04, 't05': self._impl_t05, 't06': self._impl_t06, 't07': self._impl_t07, 't08': self._impl_t08, 't09': self._impl_t09}
            for key in ('t01', 't02', 't03', 't04', 't05', 't06', 't07', 't08', 't09'):
                dispatch[key]()
            all_pass = all((c['pass'] for c in self.cases))
            print(json.dumps({'selftest_pass': all_pass, 'passed': sum((1 for c in self.cases if c['pass'])), 'total': len(self.cases), 'cases': self.cases}, ensure_ascii=False, indent=2))
            return 0 if all_pass else 1
    return _aux_orchestrateeng_c1_SelftestHarness

def _aux_orchestrateeng_c1_three_state_runner():

    class _aux_orchestrateeng_c1_ThreeStateRunner:

        def __init__(self, ns: argparse.Namespace):
            self.in_p = Path(ns.input or ns.case or '/input')
            self.out_p = Path(ns.output or '/app/output')
            self.work_p = Path(ns.work or self.out_p / '_work')
            self.prep = EvidenceOutlinePreparer()
            self.ver = ProseBoundaryVerifier()

        def _impl_prepare(self) -> Dict[str, Any]:
            self.prep.prepare_discussion_case(self.in_p, self.work_p, self.out_p)
            return json.loads((self.work_p / 'discussion_pool.json').read_text(encoding='utf-8'))

        def _impl_emit(self, pool: Dict[str, Any]) -> Dict[str, Any]:
            if pool.get('source_chunks_total', 0) == 0:
                return self.ver.emit_three_state_empty(pool, self.out_p)
            return self.ver.verify_discussion(pool, self.out_p, autofix=True)

        def run(self) -> int:
            pool = self._impl_prepare()
            res = self._impl_emit(pool)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
    return _aux_orchestrateeng_c1_ThreeStateRunner

def _aux_orchestrateeng_c2_build_subparsers(ap: argparse.ArgumentParser) -> argparse._SubParsersAction:
    sub = ap.add_subparsers(dest='cmd', required=True)
    p1 = sub.add_parser('prepare', help='Parse evidence/outline/draft, separate epistemic buckets, write discussion_brief.md')
    p1.add_argument('--input', '--case', dest='input', default='/input')
    p1.add_argument('--work', default='/app/work')
    p1.add_argument('--output', '--out', dest='output', default='/app/output')
    p2 = sub.add_parser('verify', help='Non-destructively validate Agent-authored discussion-draft.md and result.json')
    p2.add_argument('--input', '--case', dest='input', default='/input')
    p2.add_argument('--work', default='/app/work')
    p2.add_argument('--output', '--out', dest='output', default='/app/output')
    p2.add_argument('--autofix', action='store_true', help='Auto-snap >=0.90 quotes and compact >24KB without overwriting contract keys')
    return sub

def _aux_orchestrateeng_c2_build_top_parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description='DiscussionProseDirectGuard v2 CLI (challenge-b54a152b)')
    top.add_argument('--selftest', action='store_true', help='Run 9 adversarial self-tests')
    top.add_argument('--input', default=None)
    top.add_argument('--case', default=None)
    top.add_argument('--work', default=None)
    top.add_argument('--output', '--out', dest='output', default=None)
    return top
if __name__ == '__main__':
    raise SystemExit(main())

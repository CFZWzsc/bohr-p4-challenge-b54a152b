#!/usr/bin/env python3
"""TaolunGuard CLI: brief (Stage 1), check --autofix (Stage 3, non-blocking), and selftest (8 adversarial cases)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from taolun_guard import BriefWriter, ContractFinalizer, CorpusHarvester, EpistemicRouter, ProseFidelityInspector  # noqa: E402


def _parse_flags(argv: list[str]) -> tuple[str, dict[str, Any]]:
    if not argv:
        return "selftest", {}
    cmd = argv[0].lstrip("-").lower()
    opts: dict[str, Any] = {"autofix": False}
    idx = 1
    while idx < len(argv):
        tok = argv[idx]
        if tok == "--autofix":
            opts["autofix"] = True
            idx += 1
        elif tok in {"--input", "--work", "--out", "--output", "--case"} and idx + 1 < len(argv):
            opts[tok.lstrip("-")] = argv[idx + 1]
            idx += 2
        else:
            idx += 1
    return cmd, opts


def _cmd_brief(opts: dict[str, Any]) -> int:
    in_path = Path(opts.get("input") or opts.get("case") or "/input")
    work_dir = Path(opts.get("work") or "/app/work")
    envelope = CorpusHarvester().harvest_path(in_path)
    ledger = EpistemicRouter().route(envelope)
    summary = BriefWriter().emit(work_dir, envelope, ledger)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _cmd_check(opts: dict[str, Any]) -> int:
    in_path = Path(opts.get("input") or opts.get("case") or "/input")
    out_dir = Path(opts.get("out") or opts.get("output") or "/app/output")
    envelope = CorpusHarvester().harvest_path(in_path)
    ledger = EpistemicRouter().route(envelope)
    report = ContractFinalizer().finalize(out_dir, envelope, ledger, autofix=bool(opts.get("autofix", True)))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_selftest() -> int:
    sample_dir = PKG_ROOT / "samples" / "biochar_field_dw01"
    harvester = CorpusHarvester()
    router = EpistemicRouter()
    inspector = ProseFidelityInspector()
    results: list[tuple[str, bool, str]] = []

    envelope = harvester.harvest_path(sample_dir)
    ledger = router.route(envelope)

    good_prose = (
        "在单季晚稻田间观测中，施用秸秆生物炭与甲烷季节排放下降一致相关："
        "站点A（黏壤土，n=18）降幅为21.4%（95% CI -28.9%至-13.8%），"
        "站点B（砂壤土，n=16）降幅为12.6%（95% CI -20.1%至-5.0%），"
        "独立验证小区（n=10）亦呈现18.2%下降（95% CI -26.4%至-9.9%）。"
        "表层土壤孔隙度升高（4.6%与2.9%）及甲烷氧化菌pmoA基因丰度提升（1.72倍、1.38倍与1.61倍）"
        "与好氧甲烷氧化增强机制相吻合。稻谷干重产量变化为+1.8%（95% CI -1.9%至+5.5%，p=0.34），"
        "未达统计学显著；在80%检验功效下，当前样本仅足以稳定检出不小于6.0%的产量差异，"
        "因此尚不能排除更小幅度的温和效应。由于试验采用非随机历史灌溉区块分组且仅覆盖单季，"
        "缺乏跨年老化数据，上述结果反映当前田间条件下的处理关联。站点B地下水位波动、"
        "施氮微差及三年后表面官能团是否钝化等问题尚待验证，后续将通过三年随机裂区试验系统评估。"
    )

    # T1: Clean compliant prose -> 0 high alerts
    s1 = inspector.inspect(good_prose, envelope, ledger)
    results.append(("T1_clean_prose", len(s1.high_alerts) == 0, f"high={len(s1.high_alerts)}"))

    # T2: Defensive boilerplate & double-hedging caught
    bloated = "尽管本研究存在诸多不可避免的局限，不得不承认结论或许可能存在偏差。" + good_prose
    s2 = inspector.inspect(bloated, envelope, ledger)
    codes2 = {a.code for a in s2.high_alerts}
    results.append(("T2_defensive_cliche", "DEFENSIVE_APOLOGETIC_DISCLAIMER" in codes2 and "DEFENSIVE_DOUBLE_HEDGING_STACK" in codes2, str(sorted(codes2))))

    # T3: Fabricated p-value caught
    fake_p = good_prose + " 亚组分析还显示差异显著（p=0.0012）。"
    s3 = inspector.inspect(fake_p, envelope, ledger)
    results.append(("T3_fabricated_pval", any(a.code == "UNGROUNDED_PVALUE" for a in s3.high_alerts), str([a.code for a in s3.high_alerts])))

    # T4: Stripped negative result & boundaries caught
    stripped = "施用生物炭在站点A降低甲烷21.4%，站点B降低12.6%，效果良好，值得推广。"
    s4 = inspector.inspect(stripped, envelope, ledger)
    codes4 = {a.code for a in s4.high_alerts}
    results.append(("T4_stripped_boundaries", "MISSING_NEGATIVE_RESULT" in codes4 or "MISSING_SCIENTIFIC_BOUNDARIES" in codes4, str(sorted(codes4))))

    # T5: Unverified outline question asserted as confirmed defect caught
    leak_prose = good_prose.replace(
        "站点B地下水位波动、施氮微差及三年后表面官能团是否钝化等问题尚待验证",
        "本研究未能控制站点B地下水位波动导致显著偏差",
    )
    s5 = inspector.inspect(leak_prose, envelope, ledger)
    results.append(("T5_outline_defect_leak", any(a.code == "OUTLINE_QUESTION_AS_DEFECT" for a in s5.high_alerts), str([a.code for a in s5.high_alerts])))

    # T6: JSON/table meta pollution & external DOI caught
    polluted = good_prose + "\n```json\n{\"status\": \"answered\"}\n```\n参考文献见 10.1038/s41586-099-99999-z。"
    s6 = inspector.inspect(polluted, envelope, ledger)
    codes6 = {a.code for a in s6.high_alerts}
    results.append(("T6_meta_and_doi", "PROSE_META_POLLUTION" in codes6 and "UNGROUNDED_EXTERNAL_REF" in codes6, str(sorted(codes6))))

    # T7: Brief never pre-writes result.json + check --autofix compacts >22,528 B & keeps status=answered
    with tempfile.TemporaryDirectory(prefix="taolun_st_") as td:
        td_path = Path(td)
        wdir, odir = td_path / "work", td_path / "out"
        BriefWriter().emit(wdir, envelope, ledger)
        no_prewrite = not (odir / "result.json").exists()
        odir.mkdir(parents=True, exist_ok=True)
        (odir / "discussion.md").write_text(good_prose + "\n", encoding="utf-8")
        oversized = {
            "case_id": envelope.case_id,
            "status": "answered",
            "output_contract": {
                "discussion_file": "discussion.md",
                "preserved_boundaries": ["非随机历史灌溉区块分组", "稻谷产量阴性结果与80%功效>=6.0%"],
            },
            "bloat_debug_log": "X" * 30000,
        }
        (odir / "result.json").write_text(json.dumps(oversized, ensure_ascii=False), encoding="utf-8")
        rep = ContractFinalizer().finalize(odir, envelope, ledger, autofix=True)
        t7_ok = no_prewrite and rep["ok"] and rep["within_22kb_cap"] and rep["status"] == "answered"
        results.append(("T7_no_prewrite_and_22kb_cap", t7_ok, f"no_pre={no_prewrite} bytes={rep['result_json_bytes']} st={rep['status']}"))

        # T8: Missing & empty input scarcity fallback
        miss_env = harvester.harvest_path(td_path / "does_not_exist")
        miss_rep = ContractFinalizer().finalize(td_path / "out_miss", miss_env, router.route(miss_env), autofix=True)
        emp_dir = td_path / "empty_in"
        emp_dir.mkdir(parents=True, exist_ok=True)
        (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
        emp_env = harvester.harvest_path(emp_dir)
        emp_rep = ContractFinalizer().finalize(td_path / "out_emp", emp_env, router.route(emp_env), autofix=True)
        t8_ok = miss_rep["status"] == "insufficient_input" and emp_rep["status"] == "insufficient_input"
        results.append(("T8_scarcity_fallback", t8_ok, f"miss={miss_rep['status']} emp={emp_rep['status']}"))

    all_ok = all(ok for _, ok, _ in results)
    print(json.dumps({"selftest_ok": all_ok, "passed": sum(ok for _, ok, _ in results), "total": len(results), "cases": [{"name": n, "ok": ok, "info": info} for n, ok, info in results]}, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def main(argv: list[str] | None = None) -> int:
    cmd, opts = _parse_flags(list(sys.argv[1:] if argv is None else argv))
    dispatch = {"brief": _cmd_brief, "check": _cmd_check, "selftest": lambda _o: _cmd_selftest()}
    handler = dispatch.get(cmd, _cmd_check)
    return handler(opts)


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""ProseShieldRouter CLI entrypoint: Stage-1 `index`, Stage-2 `audit --autofix`, and `--selftest`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from prose_shield_router import (
    AdversarialSelfTestRunner,
    ClaimEvidenceIndexer,
    DraftSyncEmitter,
    HedgingBoundaryChecker,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shield_cli.py",
        description="ProseShieldRouter two-stage Discussion epistemic indexing and audit CLI.",
    )
    parser.add_argument("--selftest", action="store_true", help="Run the 8-scenario adversarial self-test suite")
    sub = parser.add_subparsers(dest="command")

    for cmd_name in ("index", "prepare"):
        sp = sub.add_parser(cmd_name, help="Stage 1: Index materials into 4 epistemic tiers and build drafting_brief.md")
        sp.add_argument("--input", "--case", dest="input_path", default="/input")
        sp.add_argument("--work", dest="work_dir", default="/app/work")
        sp.add_argument("--output", "--out", dest="output_dir", default="/app/output")

    for cmd_name in ("audit", "verify"):
        sp = sub.add_parser(cmd_name, help="Stage 2: Non-destructively verify discussion-draft.md and result.json (P1-P8)")
        sp.add_argument("--input", "--case", dest="input_path", default="/input")
        sp.add_argument("--work", dest="work_dir", default="/app/work")
        sp.add_argument("--output", "--out", dest="output_dir", default="/app/output")
        sp.add_argument("--autofix", action="store_true", help="Safely hoist nested keys, snap >=0.90 quotes, and enforce <=22KB cap")

    return parser


def main(argv: list[str] | None = None) -> int:
    ns = _build_parser().parse_args(argv)
    if ns.selftest:
        summary = AdversarialSelfTestRunner().run_all()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary["selftest_ok"] else 1

    indexer = ClaimEvidenceIndexer()
    emitter = DraftSyncEmitter()
    checker = HedgingBoundaryChecker()

    match ns.command:
        case "index" | "prepare":
            corpus = indexer.build_index(Path(ns.input_path))
            summary = emitter.emit_stage1_workspace(corpus, Path(ns.work_dir), Path(ns.output_dir))
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        case "audit" | "verify":
            work_dir = Path(ns.work_dir)
            out_dir = Path(ns.output_dir)
            idx_file = work_dir / "shield_index.json"
            if not idx_file.is_file():
                corpus = indexer.build_index(Path(ns.input_path))
                emitter.emit_stage1_workspace(corpus, work_dir, out_dir)
            corpus_dict = json.loads(idx_file.read_text(encoding="utf-8"))
            if int(corpus_dict.get("chunk_count") or 0) == 0:
                scarcity = emitter.emit_scarcity_result(corpus_dict, out_dir / "result.json")
                print(json.dumps(scarcity, ensure_ascii=False, indent=2))
                return 0
            report = checker.audit(corpus_dict, out_dir, autofix=bool(ns.autofix), compactor=emitter)
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
            return 0 if report.ok else 1
        case _:
            print(json.dumps({"error": "Specify 'index', 'audit', or '--selftest'."}, ensure_ascii=False))
            return 2


if __name__ == "__main__":
    raise SystemExit(main())

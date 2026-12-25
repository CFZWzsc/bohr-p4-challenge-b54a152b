#!/usr/bin/env python3
"""Three-state offline smoke wrapper (normal / missing / empty) for ProseShieldRouter."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from prose_shield_router import ClaimEvidenceIndexer, DraftSyncEmitter


def _resolve_output_json(raw_output: str) -> Path:
    target = Path(raw_output)
    if target.suffix.lower() == ".json":
        return target
    return target / "result.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safe 3-state wrapper for ProseShieldRouter.")
    parser.add_argument("--case", default=None, help="Path to case.json or input.json")
    parser.add_argument("--input", default=None, help="Path to input directory")
    parser.add_argument("--work", default=None, help="Optional scratch directory")
    parser.add_argument("--output", "--out", dest="output", required=True, help="Output result.json path or directory")
    ns = parser.parse_args(argv)

    out_json = _resolve_output_json(ns.output)
    source_ref = Path(ns.case or ns.input or "/input")

    indexer = ClaimEvidenceIndexer()
    emitter = DraftSyncEmitter()

    if not source_ref.exists():
        empty_corpus = indexer.build_index(source_ref)
        summary = emitter.emit_scarcity_result(empty_corpus.to_dict(), out_json)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    corpus = indexer.build_index(source_ref)
    if ns.work:
        emitter.emit_stage1_workspace(corpus, Path(ns.work), out_json.parent)
    summary = emitter.synthesize_offline_safe_result(corpus, out_json)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

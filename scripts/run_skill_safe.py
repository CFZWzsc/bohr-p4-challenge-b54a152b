#!/usr/bin/env python3
"""Offline three-state smoke-test adapter (--case / --output) for TaolunGuard."""
from __future__ import annotations

import json
import sys
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from taolun_guard import ContractFinalizer, CorpusHarvester, EpistemicRouter  # noqa: E402


def _extract_args(argv: list[str]) -> tuple[Path, Path]:
    case_arg = ""
    out_arg = ""
    i = 0
    while i < len(argv):
        if argv[i] in {"--case", "--input"} and i + 1 < len(argv):
            case_arg = argv[i + 1]
            i += 2
        elif argv[i] in {"--output", "--out"} and i + 1 < len(argv):
            out_arg = argv[i + 1]
            i += 2
        else:
            i += 1
    cpath = Path(case_arg) if case_arg else (PKG_ROOT / "samples" / "biochar_field_dw01" / "case.json")
    opath = Path(out_arg) if out_arg else Path("result.json")
    return cpath, opath


def main(argv: list[str] | None = None) -> int:
    case_path, output_path = _extract_args(list(sys.argv[1:] if argv is None else argv))
    out_dir = output_path if (output_path.is_dir() or output_path.suffix.lower() != ".json") else output_path.parent
    result_override = None if (output_path.is_dir() or output_path.suffix.lower() != ".json") else output_path

    envelope = CorpusHarvester().harvest_path(case_path)
    ledger = EpistemicRouter().route(envelope)
    summary = ContractFinalizer().finalize(
        out_dir=out_dir,
        envelope=envelope,
        ledger=ledger,
        autofix=True,
        result_file_override=result_override,
    )
    print(json.dumps({"ok": True, "case_id": summary["case_id"], "status": summary["status"], "bytes": summary["result_json_bytes"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

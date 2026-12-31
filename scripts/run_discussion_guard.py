#!/usr/bin/env python3
"""Evidence Loom Wave-4.5 CLI: Turn-1 complete baseline + dossier, Step-3 lossless finalize --autofix, and --selftest."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from evidence_loom.contract_packer import ContractPacker, run_builtin_selftest  # noqa: E402


def _default_work_dir(output_target: Path, explicit_work: Path | None) -> Path:
    if explicit_work is not None:
        return explicit_work.expanduser().resolve()
    resolved_out = output_target.expanduser().resolve()
    out_dir = resolved_out.parent if resolved_out.suffix.lower() == ".json" else resolved_out
    return out_dir.parent / "work"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Discussion Evidence Loom Wave-4.5 CLI")
    parser.add_argument("--selftest", action="store_true", help="Run 11-case offline verification suite")
    parser.add_argument("--case", type=Path, default=None, help="Direct case.json / input.json path")
    parser.add_argument("--input", type=Path, default=None, help="Input directory (/input)")
    parser.add_argument("--work", type=Path, default=None, help="Workspace directory (/app/work)")
    parser.add_argument("--output", "--out", dest="output", type=Path, default=None, help="Output directory or result.json path")

    subs = parser.add_subparsers(dest="command")
    for sub_name in ("prepare", "intake", "finalize", "seal"):
        sp = subs.add_parser(sub_name)
        sp.add_argument("--input", type=Path, default=None)
        sp.add_argument("--case", type=Path, default=None)
        sp.add_argument("--work", type=Path, default=None)
        sp.add_argument("--output", "--out", dest="output", type=Path, default=Path("/app/output"))
        if sub_name in ("finalize", "seal"):
            sp.add_argument("--autofix", action="store_true", default=True)
            sp.add_argument("--no-autofix", dest="autofix", action="store_false")

    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)

        if args.selftest:
            ok, report = run_builtin_selftest(PKG_ROOT)
            print(
                json.dumps(
                    {"ok": ok, "passed": sum(1 for r in report if r["pass"]), "total": len(report), "tests": report},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
            return 0 if ok else 2

        packer = ContractPacker()
        cmd = args.command or "prepare"
        output_target: Path = args.output or Path("/app/output")
        work_dir = _default_work_dir(output_target, args.work)
        input_dir: Path | None = args.input if args.input is not None else (None if args.case is not None else Path("/input"))

        match cmd:
            case "prepare" | "intake":
                receipt = packer.run_prepare(
                    input_dir=input_dir,
                    case_file=args.case,
                    work_dir=work_dir,
                    output_target=output_target,
                )
                print(receipt.compact_json())
                return 0
            case "finalize" | "seal":
                receipt = packer.run_finalize(
                    input_dir=input_dir,
                    case_file=args.case,
                    work_dir=work_dir,
                    output_target=output_target,
                    autofix=bool(getattr(args, "autofix", True)),
                )
                print(receipt.compact_json())
                return 0
            case _:
                parser.print_help()
                return 0
    except Exception as exc:  # noqa: BLE001
        err_payload = {
            "ok": False,
            "signal": "CLI_SAFE_ERROR",
            "error": f"{type(exc).__name__}: {str(exc)[:240]}",
        }
        print(json.dumps(err_payload, ensure_ascii=False, separators=(",", ":")))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "signal": "CLI_SAFE_ERROR", "error": str(exc)[:240]}, ensure_ascii=False))
        raise SystemExit(0)

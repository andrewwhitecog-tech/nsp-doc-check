"""Command-line interface for nsp-doc-check."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .audit import audit_target, render_html_report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nsp-doc-check",
        description=(
            "Offline plain-language readability (Flesch-Kincaid), WCAG HTML accessibility, "
            "and broken internal link auditor for docs, guides, and static websites."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("target", type=Path, help="File or directory (.html, .md, .txt) to audit.")
    parser.add_argument("--max-grade", type=float, default=11.0, help="Plain-language Flesch-Kincaid grade warning threshold (default: 11.0).")
    parser.add_argument("--json-out", type=Path, default=None, help="Write JSON report to path.")
    parser.add_argument("--html-out", type=Path, default=None, help="Write accessible offline HTML report to path.")
    parser.add_argument("--json", action="store_true", help="Print JSON report to stdout.")
    parser.add_argument("--fail-on-error", action="store_true", help="Exit with code 2 when any ERROR finding occurs.")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = _build_parser().parse_args(argv)
    if not args.target.exists():
        print(f"Error: target not found: {args.target}", file=sys.stderr)
        return 1

    rep = audit_target(args.target, max_grade=args.max_grade)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    if args.html_out:
        args.html_out.parent.mkdir(parents=True, exist_ok=True)
        args.html_out.write_text(render_html_report(rep), encoding="utf-8")

    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        status = "PASS" if rep["passed"] else "FAIL"
        print(
            f"Doc Audit: {rep['target_name']} — {status} | files={rep['files_checked']} "
            f"errors={rep['errors']} warnings={rep['warnings']} avg_grade={rep['avg_fk_grade']}"
        )
        for f in rep["files"]:
            rd = f["readability"]
            print(f"  * {f['path']} ({rd['words']} words, FK grade {rd['fk_grade']}, FRE {rd['flesch_reading_ease']})")
            for iss in f["issues"]:
                print(f"      [{iss['severity']}] {iss['code']} — {iss['message']}")

    if args.fail_on_error and not rep["passed"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

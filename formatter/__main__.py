"""Command line use (batch jobs, testing, cron).

    python -m formatter build paper.docx --template bjai --out out/ --set doi=10.58496/BJAI/2026/001 --set first_page=45
    python -m formatter read paper.docx            # show what was extracted (JSON)
    python -m formatter templates                  # list installed templates
    python -m formatter add-template BJAI_latex.zip [--id bjai] [--replace]
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

from .pipeline import build, ingest
from .templates import TemplateError, get_template, install_template_zip, list_templates


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m formatter", description="Format manuscripts into journal LaTeX templates.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="format a manuscript")
    b.add_argument("manuscript", help=".docx, .tex or .zip")
    b.add_argument("--template", "-t", required=True)
    b.add_argument("--out", "-o", default="out")
    b.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE", help="production field, e.g. doi=...")
    b.add_argument("--no-docx", action="store_true")

    r = sub.add_parser("read", help="print the extracted paper as JSON")
    r.add_argument("manuscript")

    sub.add_parser("templates", help="list templates")

    a = sub.add_parser("add-template", help="install a template ZIP")
    a.add_argument("zip")
    a.add_argument("--id", default="")
    a.add_argument("--replace", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "templates":
        ts, errs = list_templates()
        for t in ts:
            print(f"{t.id:16} {t.name}")
        for e in errs:
            print("ERROR", e, file=sys.stderr)
        return 0

    if args.cmd == "add-template":
        try:
            t, notes = install_template_zip(args.zip, args.id, overwrite=args.replace)
        except TemplateError as exc:
            print("ERROR:", exc, file=sys.stderr)
            return 1
        print("installed", t.id, "-", t.name)
        for n in notes:
            print(" -", n)
        return 0

    work = tempfile.mkdtemp(prefix="jf_")
    try:
        paper = ingest(args.manuscript, work)
        if args.cmd == "read":
            print(json.dumps(paper.to_dict(), ensure_ascii=False, indent=2))
            return 0
        template = get_template(args.template)
        prod = dict(template.fields)
        for kv in args.set:
            k, _, v = kv.partition("=")
            prod[k.strip()] = v.strip()
        res = build(paper, template, prod, work, make_docx=not args.no_docx)
        os.makedirs(args.out, exist_ok=True)
        for name in res["files"].values():
            shutil.copy(os.path.join(work, "output", name), os.path.join(args.out, name))
            print("wrote", os.path.join(args.out, name))
        for w in paper.warnings + res.get("notes", []):
            print("note:", w)
        for e in res["errors"]:
            print(f"LaTeX error (line {e.get('line')}): {e['message']}")
        print("status:", res["status"])
        return 0 if res["status"] != "failed" else 2
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

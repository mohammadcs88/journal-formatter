"""Compile the generated LaTeX with latexmk and summarise the log."""
from __future__ import annotations

import os
import re
import signal
import subprocess

ENGINE_FLAGS = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}


def compile_tex(build_dir: str, main: str = "main.tex", engine: str = "pdflatex", timeout: int = 240) -> dict:
    flag = ENGINE_FLAGS.get(engine, "-pdf")
    cmd = [
        "latexmk", flag, "-f", "-interaction=nonstopmode", "-file-line-error",
        "-e", "$max_repeat=6", main,
    ]
    env = dict(os.environ)
    # TeX may not read files outside the build folder or write outside it.
    env["openin_any"] = "p"
    env["openout_any"] = "p"
    env["shell_escape"] = "p"  # restricted: only TeX Live's safe helper programs
    try:
        proc = subprocess.Popen(
            cmd, cwd=build_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        out, _ = proc.communicate(timeout=timeout)
        output = out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        output = "Timed out after %ds" % timeout
    stem = os.path.splitext(main)[0]
    pdf = os.path.join(build_dir, stem + ".pdf")
    log = _read(os.path.join(build_dir, stem + ".log"))
    blg = _read(os.path.join(build_dir, stem + ".blg"))
    tex_lines = _read(os.path.join(build_dir, main)).split("\n")
    errors = parse_errors(log, tex_lines)
    warnings = parse_warnings(log, blg)
    has_pdf = os.path.exists(pdf) and os.path.getsize(pdf) > 0
    status = "ok" if has_pdf and not errors else ("errors" if has_pdf else "failed")
    if not has_pdf and not errors:
        errors.append({"line": None, "message": "No PDF was produced.", "context": output[-1500:]})
    pages = None
    m = re.search(r"Output written on .*?\((\d+) pages?", log)
    if m:
        pages = int(m.group(1))
    return {
        "status": status,
        "pdf": pdf if has_pdf else None,
        "pages": pages,
        "errors": errors,
        "warnings": warnings,
        "latexmk_output": output[-4000:],
    }


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def parse_errors(log: str, tex_lines) -> list:
    errors = []
    seen = set()
    lines = log.split("\n")
    for i, line in enumerate(lines):
        m = re.match(r"^(?:\./)?([^:\s]+\.(?:tex|cls|sty)):(\d+): (.*)$", line)
        msg = None
        if m:
            fname, lineno, msg = m.group(1), int(m.group(2)), m.group(3)
        elif line.startswith("! "):
            fname, lineno, msg = None, None, line[2:]
        if msg is None:
            continue
        detail = []
        for j in range(i + 1, min(i + 8, len(lines))):
            if lines[j].startswith("l.") or lines[j].strip() == "":
                if lines[j].startswith("l."):
                    detail.append(lines[j])
                    lm = re.match(r"l\.(\d+)", lines[j])
                    if lm and lineno is None:
                        lineno = int(lm.group(1))
                break
            detail.append(lines[j])
        key = (msg, lineno)
        if key in seen:
            continue
        seen.add(key)
        context = ""
        if lineno and (fname is None or fname.endswith("main.tex")) and 0 < lineno <= len(tex_lines):
            lo, hi = max(0, lineno - 3), min(len(tex_lines), lineno + 2)
            context = "\n".join(f"{k + 1:5d}| {tex_lines[k]}" for k in range(lo, hi))
        errors.append({
            "file": fname,
            "line": lineno,
            "message": msg.strip(),
            "detail": "\n".join(detail)[:600],
            "context": context,
        })
        if len(errors) >= 25:
            break
    return errors


def parse_warnings(log: str, blg: str = "") -> dict:
    undefined_cites = sorted(set(re.findall(r"Citation [`']([^']+)' (?:on page \d+ )?undefined", log)))
    undefined_refs = sorted(set(re.findall(r"Reference [`']([^']+)' on page \d+ undefined", log)))
    missing_chars = sorted(set(re.findall(r"Missing character: There is no (.) in font", log)))
    overfull = len(re.findall(r"^Overfull \\hbox", log, flags=re.M))
    bib_errors = re.findall(r"^(?:I was expecting|I couldn't open|Warning--).*$", blg, flags=re.M)[:10]
    return {
        "undefined_citations": undefined_cites,
        "undefined_references": undefined_refs,
        "missing_characters": missing_chars,
        "overfull_boxes": overfull,
        "bibtex": bib_errors,
    }

"""High-level steps used by the web app and the CLI.

    paper = ingest(upload_path, job_dir)              # read Word / LaTeX
    result = build(paper, template, production, job_dir)  # PDF + ZIP + DOCX
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile

from .compiler import compile_tex
from .docx_reader import read_docx
from .latex_reader import read_latex
from .model import Paper, surname
from .render import render_tex

ALLOWED_UPLOADS = (".docx", ".tex", ".zip")
BUILD_JUNK = (".aux", ".log", ".fls", ".fdb_latexmk", ".out", ".blg", ".synctex.gz", ".toc", ".lof", ".lot", ".xdv")


def ingest(upload_path: str, job_dir: str) -> Paper:
    ext = os.path.splitext(upload_path)[1].lower()
    asset_dir = os.path.join(job_dir, "assets")
    if os.path.isdir(asset_dir):
        shutil.rmtree(asset_dir)
    if ext == ".docx":
        paper = read_docx(upload_path, asset_dir)
    elif ext in (".tex", ".zip"):
        if ext == ".zip" and _zip_has_docx_only(upload_path):
            docx = _extract_single_docx(upload_path, job_dir)
            paper = read_docx(docx, asset_dir)
        else:
            paper = read_latex(upload_path, asset_dir)
    else:
        raise ValueError("Please upload a .docx, a .tex file, or a .zip of a LaTeX project.")
    paper.save(os.path.join(job_dir, "paper.json"))
    return paper


def _zip_has_docx_only(path):
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.startswith("__MACOSX/")]
    return not any(n.lower().endswith(".tex") for n in names) and any(n.lower().endswith(".docx") for n in names)


def _extract_single_docx(path, job_dir):
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".docx") and not n.startswith("__MACOSX/"))
        dest = os.path.join(job_dir, "input", "manuscript.docx")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with z.open(name) as s, open(dest, "wb") as o:
            shutil.copyfileobj(s, o)
    return dest


def output_stem(paper: Paper, template, production: dict) -> str:
    first = surname(paper.authors[0].name) if paper.authors else "paper"
    year = (production or {}).get("year") or template.fields.get("year") or time.strftime("%Y")
    stem = f"{template.short_name}_{first}_{year}"
    return re.sub(r"[^A-Za-z0-9_\-]+", "", stem.replace(" ", "_")) or "paper"


def build(paper: Paper, template, production: dict, job_dir: str, make_docx: bool = True) -> dict:
    t0 = time.time()
    build_dir = os.path.join(job_dir, "build")
    out_dir = os.path.join(job_dir, "output")
    for d in (build_dir, out_dir):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d)
    asset_dir = os.path.join(job_dir, "assets")
    if os.path.isdir(asset_dir):
        for item in os.listdir(asset_dir):
            if item.startswith("_"):
                continue
            src = os.path.join(asset_dir, item)
            dst = os.path.join(build_dir, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, dst)
    template.copy_support_files(build_dir)

    _check_bst(paper, template, build_dir)
    tex, notes = render_tex(paper, template, production)
    notes = getattr(template, "_bst_notes", []) + notes
    with open(os.path.join(build_dir, "main.tex"), "w", encoding="utf-8") as fh:
        fh.write(tex)
    result = compile_tex(build_dir, "main.tex", template.engine)
    result["notes"] = notes
    stem = output_stem(paper, template, production)
    files = {}
    if result["pdf"]:
        files["pdf"] = os.path.join(out_dir, stem + ".pdf")
        shutil.copy(result["pdf"], files["pdf"])
    files["zip"] = os.path.join(out_dir, stem + "_LaTeX.zip")
    _zip_sources(build_dir, files["zip"], stem)
    if make_docx:
        try:
            from .docx_writer import export_docx

            files["docx"] = os.path.join(out_dir, stem + ".docx")
            export_docx(paper, template, production, build_dir, files["docx"])
        except Exception as exc:  # Word export must never block the PDF
            result.setdefault("notes", []).append(f"Word export failed: {exc}")
            files.pop("docx", None)
    result["files"] = {k: os.path.basename(v) for k, v in files.items() if os.path.exists(v)}
    result["seconds"] = round(time.time() - t0, 1)
    result["template"] = template.id
    result["built_at"] = time.strftime("%Y-%m-%d %H:%M")
    result.pop("pdf", None)
    with open(os.path.join(job_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    return result


def _check_bst(paper, template, build_dir):
    """Fall back to a standard style if the template's .bst is not installed."""
    import subprocess

    template._bst_notes = []
    if not paper.bib_files:
        return
    style = template.bibliography_style
    if os.path.exists(os.path.join(build_dir, style + ".bst")):
        return
    found = subprocess.run(["kpsewhich", style + ".bst"], capture_output=True, text=True).stdout.strip()
    if not found:
        fallback = "ieeetr" if "ieee" in style.lower() else "unsrt"
        template.config["bibliography_style"] = fallback
        template._bst_notes.append(f"Bibliography style {style}.bst is not installed on this server; used {fallback} instead.")


def _zip_sources(build_dir, zip_path, stem):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(build_dir):
            for f in files:
                if f.endswith(BUILD_JUNK):
                    continue
                full = os.path.join(root, f)
                rel = os.path.relpath(full, build_dir)
                z.write(full, os.path.join(stem, rel))

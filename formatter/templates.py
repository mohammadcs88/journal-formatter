"""Journal template registry.

A template is a folder inside the templates directory:

    templates_store/<template-id>/
        template.yaml      settings (name, engine, bibliography style, fields...)
        main.tex.j2        the journal's main .tex with placeholders
        *.cls *.sty *.bst  logos, fonts ... everything the journal's LaTeX needs
        reference.docx     optional: Word styles for the .docx output
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile

import yaml

DEFAULT_FIELDS = {
    "article_type": "Research Article",
    "volume": "",
    "issue": "",
    "year": "",
    "pages": "",
    "first_page": "1",
    "doi": "",
    "received": "",
    "revised": "",
    "accepted": "",
    "published": "",
    "academic_editor": "",
}
SKIP_ON_COPY = {"template.yaml", "main.tex.j2", "reference.docx", "preview.pdf", "README.md", "sample"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,60}$")


class TemplateError(ValueError):
    pass


class Template:
    def __init__(self, path: str):
        self.path = path
        self.id = os.path.basename(path.rstrip("/"))
        cfg_path = os.path.join(path, "template.yaml")
        if not os.path.exists(cfg_path):
            raise TemplateError(f"{self.id}: template.yaml is missing")
        with open(cfg_path, encoding="utf-8") as fh:
            self.config = yaml.safe_load(fh) or {}
        self.main_j2 = os.path.join(path, self.config.get("main", "main.tex.j2"))
        if not os.path.exists(self.main_j2):
            raise TemplateError(f"{self.id}: {os.path.basename(self.main_j2)} is missing")

    # ---- settings ----------------------------------------------------
    @property
    def name(self) -> str:
        return self.config.get("name") or self.id

    @property
    def engine(self) -> str:
        e = str(self.config.get("engine", "pdflatex")).lower()
        return e if e in ("pdflatex", "xelatex", "lualatex") else "pdflatex"

    @property
    def bibliography_style(self) -> str:
        return self.config.get("bibliography_style", "unsrt")

    @property
    def journal(self) -> dict:
        return dict(self.config.get("journal") or {})

    @property
    def short_name(self) -> str:
        return self.journal.get("short_name") or self.config.get("short_name") or self.id.upper()

    @property
    def fields(self) -> dict:
        """Production fields shown on the review page: the template's own list, or the defaults."""
        own = self.config.get("fields")
        if not own:
            return dict(DEFAULT_FIELDS)
        return {k: ("" if v is None else str(v)) for k, v in own.items()}

    @property
    def field_hints(self) -> dict:
        return {k: str(v) for k, v in (self.config.get("field_hints") or {}).items()}

    @property
    def expected_back_matter(self) -> list:
        return list(self.config.get("expected_back_matter") or [])

    @property
    def preview_pdf(self):
        p = os.path.join(self.path, "preview.pdf")
        return p if os.path.exists(p) else None

    @property
    def reference_docx(self):
        p = os.path.join(self.path, "reference.docx")
        return p if os.path.exists(p) else None

    @property
    def source(self) -> str:
        with open(self.main_j2, encoding="utf-8") as fh:
            return fh.read()

    def copy_support_files(self, dest: str) -> None:
        """Copy class/style/logo files next to the generated main.tex."""
        for item in os.listdir(self.path):
            if item in SKIP_ON_COPY or item.startswith("."):
                continue
            src = os.path.join(self.path, item)
            dst = os.path.join(dest, item)
            if os.path.isdir(src):
                if os.path.exists(dst):
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                shutil.copy(src, dst)


def templates_root() -> str:
    root = os.environ.get("TEMPLATES_DIR") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates_store")
    os.makedirs(root, exist_ok=True)
    return root


def list_templates(root: str | None = None):
    root = root or templates_root()
    out, errors = [], []
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if not os.path.isdir(p) or d.startswith((".", "_")) or "._incoming" in d:
            continue
        try:
            out.append(Template(p))
        except TemplateError as exc:
            errors.append(str(exc))
    return out, errors


def get_template(tid: str, root: str | None = None) -> Template:
    root = root or templates_root()
    if not ID_RE.match(tid or ""):
        raise TemplateError("bad template id")
    return Template(os.path.join(root, tid))


def install_template_zip(zip_path: str, tid: str | None = None, root: str | None = None, overwrite: bool = False):
    """Install a template from a ZIP. Returns (Template, notes).

    * A Mesopotamian Academic Press journal ZIP is recognised and built from the
      shared MAP layout (journal name, logo, URL, DOI code read from its files).
    * A ZIP that already has main.tex.j2 + template.yaml is installed as it is.
    * Any other LaTeX template gets a starter main.tex.j2 generated from its .tex.
    """
    import tempfile

    from .families import build_map_template, detect_family, map_values
    from .starter import make_starter

    root = root or templates_root()
    tid = (tid or "").strip().lower()
    if tid and not ID_RE.match(tid):
        raise TemplateError("Template id must be lower-case letters, digits, '-' or '_' (e.g. mjcs).")
    tmp = tempfile.mkdtemp(prefix="._incoming_", dir=root)
    try:
        _extract(zip_path, tmp)
        notes = []
        family = detect_family(tmp)
        if family == "map":
            values = map_values(tmp)
            tid = tid or values["short_name"].lower()
            if not ID_RE.match(tid or ""):
                raise TemplateError("Could not read the journal code from the ZIP; please type a template id.")
            dest = _prepare_dest(root, tid, overwrite)
            notes = build_map_template(tmp, dest, values)
            return Template(dest), notes
        if not tid:
            raise TemplateError("Please type a template id (e.g. mjcs) for this template.")
        dest = _prepare_dest(root, tid, overwrite)
        if not os.path.exists(os.path.join(tmp, "main.tex.j2")):
            tex = _pick_template_tex(tmp)
            if not tex:
                raise TemplateError("The ZIP has no main.tex.j2 and no .tex file with \\documentclass.")
            with open(tex, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            j2, notes = make_starter(src)
            with open(os.path.join(tmp, "main.tex.j2"), "w", encoding="utf-8") as fh:
                fh.write(j2)
            keep = os.path.join(tmp, "original_" + os.path.basename(tex))
            os.replace(tex, keep)
            notes.insert(0, f"Generated main.tex.j2 from {os.path.basename(tex)} (kept as {os.path.basename(keep)}). "
                            "Check the author block and test it with a sample paper.")
        for junk in os.listdir(tmp):
            if junk.endswith((".aux", ".log", ".out", ".synctex.gz", ".fls", ".fdb_latexmk")):
                os.remove(os.path.join(tmp, junk))
        if not os.path.exists(os.path.join(tmp, "template.yaml")):
            bst = [f[:-4] for f in os.listdir(tmp) if f.endswith(".bst")]
            cfg = {
                "name": tid.upper(),
                "engine": "pdflatex",
                "bibliography_style": bst[0] if bst else "unsrt",
                "citations": "numeric",
                "journal": {"name": tid.upper(), "short_name": tid.upper(), "issn": "", "website": "", "publisher": ""},
                "fields": {"article_type": "Research Article", "volume": "", "issue": "", "year": "", "doi": ""},
            }
            with open(os.path.join(tmp, "template.yaml"), "w", encoding="utf-8") as fh:
                yaml.safe_dump(cfg, fh, sort_keys=False, allow_unicode=True)
            notes.append("Created a basic template.yaml: set the journal name, ISSN and engine.")
        shutil.rmtree(dest)
        shutil.move(tmp, dest)
        return Template(dest), notes
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _prepare_dest(root, tid, overwrite):
    dest = os.path.join(root, tid)
    if os.path.exists(dest):
        if not overwrite:
            raise TemplateError(f"A template called '{tid}' already exists. Tick 'replace' to update it.")
        shutil.rmtree(dest)
    os.makedirs(dest)
    return dest


def _extract(zip_path, tmp):
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith("__MACOSX/") or name.endswith("/"):
                continue
            target = os.path.abspath(os.path.join(tmp, name))
            if not target.startswith(os.path.abspath(tmp) + os.sep):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as s, open(target, "wb") as o:
                shutil.copyfileobj(s, o)
    entries = [e for e in os.listdir(tmp) if not e.startswith(".")]
    if len(entries) == 1 and os.path.isdir(os.path.join(tmp, entries[0])):
        inner = os.path.join(tmp, entries[0])
        for e in os.listdir(inner):
            shutil.move(os.path.join(inner, e), os.path.join(tmp, e))
        os.rmdir(inner)


def _pick_template_tex(folder):
    best = None
    for root, _, files in os.walk(folder):
        for f in files:
            if f.endswith(".tex"):
                p = os.path.join(root, f)
                with open(p, encoding="utf-8", errors="replace") as fh:
                    t = fh.read()
                if "\\documentclass" in t and "\\begin{document}" in t:
                    score = len(t) + (10 ** 6 if re.search(r"main|template|sample", f, re.I) else 0)
                    if best is None or score > best[0]:
                        best = (score, p)
    return best[1] if best else None


def zip_template(t: Template, out_path: str) -> str:
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(t.path):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join(t.id, os.path.relpath(full, t.path)))
    return out_path

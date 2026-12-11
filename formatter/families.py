"""Template families: one shared layout, many journals.

All Mesopotamian Academic Press journals use the same LaTeX layout and differ
only in journal name, logo, URL and DOI code. When a journal's original LaTeX
ZIP is uploaded, the formatter recognises the family, reads those values out
of the style files, and creates the journal's template from the shared,
parameterised layout in template_families/<family>/ plus the journal's logos.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import os
import re
import shutil

FAMILIES_DIR = os.environ.get("FAMILIES_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "template_families")


def _find(folder, name):
    for root, _, files in os.walk(folder):
        if name in files:
            return os.path.join(root, name)
    return None


def _read(p):
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def detect_family(folder: str):
    """Return 'map' if the unpacked ZIP is a MAP journal template, else None."""
    more = _find(folder, "morestyles.sty")
    extra = _find(folder, "extrastyles.sty")
    if more and extra and "\\journalTitle" in _read(more) and "\\thelogoright" in _read(extra):
        return "map"
    return None


def map_values(folder: str) -> dict:
    more = _read(_find(folder, "morestyles.sty"))
    extra = _read(_find(folder, "extrastyles.sty"))
    name = re.search(r"\\def\\journalTitle\{([^{}]+)\}", more)
    doi = re.search(r"doi\.org/(10\.\d+)/([A-Za-z0-9\-]+)/", more)
    url = re.search(r"\\thelogoright\{\\href\{([^{}]+)\}", extra) or re.search(r"\\href\{(https?://[^{}]+/index)\}", more)
    issn = re.search(r"ISSN:\s*([0-9Xx]{4}-[0-9Xx]{4})", more)
    issn_val = issn.group(1) if issn and "x" not in issn.group(1).lower()[:4] else ""
    short = doi.group(2).upper() if doi else ""
    if not short and url:
        m = re.search(r"index\.php/([^/]+)/", url.group(1))
        short = m.group(1).upper() if m else ""
    return {
        "name": name.group(1).strip() if name else "",
        "short_name": short,
        "doi_prefix": doi.group(1) if doi else "10.58496",
        "website": url.group(1).strip() if url else "",
        "issn": issn_val,
        "year": str(_dt.date.today().year),
    }


def _normalise(text, values):
    t = text
    for v in (values.get("name"), values.get("website")):
        if v:
            t = t.replace(v, "<VALUE>")
    t = re.sub(r"https?://\S+", "<URL>", t)
    t = re.sub(r"10\.\d+/[A-Za-z0-9\-]+/\d{4}/\d+", "<DOI>", t)
    t = re.sub(r"Vol\.\d{4}|\d+-\d+\}|xxxx-xxxx|XXXX@XXXX\.com|[0-9X]{4}-[0-9X]{4}", "<V>", t)
    return [re.sub(r"\s+", " ", l).strip() for l in t.split("\n") if l.strip()]


def layout_differences(folder: str, values: dict) -> list:
    """Compare the uploaded style files with the family's reference copies."""
    notes = []
    fam = os.path.join(FAMILIES_DIR, "map")
    ref_values = {"name": "Babylonian Journal of Artificial Intelligence",
                  "website": "https://mesopotamian.press/journals/index.php/BJAI/index"}
    for f in ("morestyles.sty", "extrastyles.sty"):
        up = _find(folder, f)
        ref = os.path.join(fam, "original_" + f)
        a = _normalise(_read(ref), ref_values)
        b = _normalise(_read(up), values)
        diff = [l for l in difflib.unified_diff(a, b, lineterm="", n=0) if l[:1] in "+-" and not l.startswith(("+++", "---"))]
        if diff:
            notes.append(f"{f} differs from the standard MAP layout in {len(diff)} line(s); the standard layout was used. "
                         "Compare the PDF with the journal's sample, or install this ZIP as a custom template.")
    return notes


def build_map_template(folder: str, dest: str, values: dict | None = None) -> list:
    """Create a ready template folder at dest from an unpacked MAP ZIP in folder."""
    values = values or map_values(folder)
    fam = os.path.join(FAMILIES_DIR, "map")
    os.makedirs(dest, exist_ok=True)
    for f in os.listdir(fam):
        if f.startswith("original_") or f.endswith(".tmpl"):
            continue
        shutil.copy(os.path.join(fam, f), os.path.join(dest, f))
    # the journal's own logos / icons override the family defaults
    for f in ("l1.png", "l2.png", "ey.png", "orcid.png"):
        p = _find(folder, f)
        if p:
            shutil.copy(p, os.path.join(dest, f))
    with open(os.path.join(fam, "template.yaml.tmpl"), encoding="utf-8") as fh:
        yml = fh.read()
    for k, v in values.items():
        yml = yml.replace("{" + k + "}", str(v).replace('"', "'"))
    with open(os.path.join(dest, "template.yaml"), "w", encoding="utf-8") as fh:
        fh.write(yml)
    # keep the journal's original sample for reference
    sample = _find(folder, "template.pdf")
    if sample:
        shutil.copy(sample, os.path.join(dest, "preview.pdf"))
    notes = [f"Recognised a Mesopotamian Academic Press template: {values['name']} ({values['short_name']})."]
    if not values.get("issn"):
        notes.append("ISSN not found in the template (it shows xxxx-xxxx); add it under Templates > Settings.")
    if not os.path.exists(os.path.join(dest, "l2.png")):
        notes.append("No journal logo (l2.png) in the ZIP.")
    notes += layout_differences(folder, values)
    return notes

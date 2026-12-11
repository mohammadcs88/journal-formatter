"""Export the formatted paper as a Word (.docx) file.

Runs after the LaTeX build so it can reuse LaTeX's numbering: figure, table
and equation numbers come from main.aux and the bibliography from main.bbl.
The Word layout follows reference.docx (the template's own, or the default in
formatter/assets), so it approximates the journal look rather than copying it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile

from . import pandoc as pd
from .latex_utils import find_environment, read_group

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


# ---------------------------------------------------------------------------
# reading LaTeX build products
# ---------------------------------------------------------------------------

def parse_aux(path: str) -> dict:
    labels = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            aux = fh.read()
    except FileNotFoundError:
        return labels
    for m in re.finditer(r"\\newlabel\{([^{}]+)\}\{\{((?:[^{}]|\{[^{}]*\})*)\}\{([^{}]*)\}(.*)$", aux, flags=re.M):
        key, num, rest = m.group(1), m.group(2), m.group(4)
        num = re.sub(r"\\[A-Za-z@]+\s*|[{}]", "", num).strip()
        kind = ""
        km = re.search(r"\{(figure|table|equation|section|subsection|subsubsection|algocf|algorithm|AMS|Item|theorem|lemma|appendix)[.*]", rest)
        if km:
            kind = km.group(1)
        labels[key] = {"num": num, "kind": kind}
    return labels


def parse_bbl(path: str) -> list:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            bbl = fh.read()
    except FileNotFoundError:
        return []
    env = find_environment(bbl, "thebibliography")
    if env:
        bbl = bbl[env[1] : env[2]]
        bbl = re.sub(r"^\s*\{[^{}]*\}", "", bbl)
    items = []
    pos = 0
    starts = []
    while True:
        m = re.search(r"\\bibitem", bbl[pos:])
        if not m:
            break
        s = pos + m.start()
        p = s + len("\\bibitem")
        label = None
        while p < len(bbl) and bbl[p] in " \n":
            p += 1
        if p < len(bbl) and bbl[p] == "[":
            label, p = read_group(bbl, p, "[", "]")
        key, p = read_group(bbl, p)
        starts.append((s, p, label, key))
        pos = p
    for i, (s, p, label, key) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(bbl)
        items.append({"key": (key or "").strip(), "label": label, "text": clean_bbl_text(bbl[p:end])})
    return items


def clean_bbl_text(t: str) -> str:
    t = re.sub(r"\\providecommand.*?\n", "", t)
    t = re.sub(r"\\newblock\s*", " ", t)
    t = re.sub(r"\\penalty0\s*", " ", t)
    t = re.sub(r"\\BIBentry\w+", "", t)
    t = re.sub(r"\\natexlab\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"\\bibinfo\{[^{}]*\}\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", t)
    t = re.sub(r"\\bibnamefont\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", t)
    t = re.sub(r"\\bibfnamefont\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", t)
    t = re.sub(r"\\urlprefix", "URL ", t)
    t = re.sub(r"\\doi\{([^{}]*)\}", r"doi:\1", t)
    t = re.sub(r"\\enquote\{((?:[^{}]|\{[^{}]*\})*)\}", r"``\1''", t)
    t = t.replace("\\&", "\\&")
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------------------
# rewriting LaTeX so pandoc's reader gets plain, resolved text
# ---------------------------------------------------------------------------

def _compress(nums):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if j - i < 2 else f"{nums[i]}--{nums[j]}")
        if j - i == 1:
            out.append(str(nums[j]))
        i = j + 1
    return ", ".join(out)


def _author_year(label: str):
    """natbib label 'Chandola et~al.(2009)Chandola, Banerjee, and Kumar' -> ('Chandola et al.', '2009')."""
    m = re.match(r"\{?(.*?)\((\d{4}[a-z]?|n\.d\.)\)", label or "")
    if not m:
        return None
    return m.group(1).replace("~", " ").strip(" {}"), m.group(2)


class Resolver:
    def __init__(self, labels, refs, numeric):
        self.labels = labels
        self.numeric = numeric
        self.refs = refs
        self.index = {r["key"]: i + 1 for i, r in enumerate(refs)}

    def cite(self, cmd, keys):
        keys = [k.strip() for k in keys.split(",") if k.strip()]
        if self.numeric or not any(r.get("label") for r in self.refs):
            nums = [self.index[k] for k in keys if k in self.index]
            if not nums:
                return "{[}?{]}"
            return "{[}" + _compress(nums) + "{]}"
        parts = []
        for k in keys:
            r = self.refs[self.index[k] - 1] if k in self.index else None
            ay = _author_year(r.get("label")) if r else None
            if not ay:
                parts.append(k)
            elif cmd in ("citet", "textcite"):
                parts.append(f"{ay[0]} ({ay[1]})")
            else:
                parts.append(f"{ay[0]}, {ay[1]}")
        joined = "; ".join(parts)
        return joined if cmd in ("citet", "textcite") else f"({joined})"

    def ref(self, cmd, keys):
        outs = []
        for k in [x.strip() for x in keys.split(",")]:
            lab = self.labels.get(k)
            num = lab["num"] if lab else "??"
            if cmd == "eqref":
                outs.append(f"({num})")
            elif cmd in ("autoref", "cref", "Cref"):
                kind = (lab or {}).get("kind", "")
                word = {"figure": "Figure", "table": "Table", "equation": "Eq.", "section": "Section",
                        "subsection": "Section", "subsubsection": "Section", "algocf": "Algorithm",
                        "algorithm": "Algorithm"}.get(kind, "")
                outs.append(f"{word}~{num}".strip("~") if word else num)
            else:
                outs.append(num)
        return " and ".join(outs)


def _graphics_for_word(latex, build_dir, tmp):
    def png_for(path):
        src = os.path.join(build_dir, path)
        cand = [src] + [src + e for e in (".png", ".jpg", ".pdf", ".eps")]
        real = next((c for c in cand if os.path.isfile(c)), None)
        if not real:
            return path
        ext = os.path.splitext(real)[1].lower()
        if ext in (".png", ".jpg", ".jpeg"):
            return os.path.relpath(real, build_dir)
        if ext in (".pdf", ".eps") and shutil.which("pdftoppm"):
            pdf = real
            if ext == ".eps" and shutil.which("epstopdf"):
                pdf = os.path.join(tmp, os.path.basename(real) + ".pdf")
                subprocess.run(["epstopdf", real, f"--outfile={pdf}"], capture_output=True, timeout=60)
            out = os.path.join(tmp, re.sub(r"[^A-Za-z0-9]", "_", path))
            subprocess.run(["pdftoppm", "-png", "-r", "200", "-singlefile", pdf, out], capture_output=True, timeout=60)
            if os.path.exists(out + ".png"):
                return out + ".png"
        return os.path.relpath(real, build_dir)

    def repl(m):
        opts = m.group(2) or ""
        opts = re.sub(r"height=[^,\]]*,?|keepaspectratio,?", "", opts)
        opts = "" if opts in ("[]", "[,]") else opts
        return f"\\includegraphics{opts}{{{png_for(m.group(3))}}}"

    return re.sub(r"\\(jfgraphics|includegraphics)(\[[^\]]*\])?\{([^{}]+)\}", repl, latex)


def _number_floats(latex, labels):
    for env, word in (("figure", "Figure"), ("figure*", "Figure"), ("table", "Table"), ("table*", "Table")):
        pos = 0
        while True:
            span = find_environment(latex, env, pos)
            if not span:
                break
            s, cs, ce, e = span
            inner = latex[cs:ce]
            lm = re.search(r"\\label\{([^{}]+)\}", inner)
            num = labels.get(lm.group(1), {}).get("num") if lm else None
            cm = re.search(r"\\caption(\[[^\]]*\])?", inner)
            if cm and num:
                cap, end = read_group(inner, cm.end())
                if cap is not None:
                    inner = inner[: cm.start()] + f"\\caption{{\\textbf{{{word} {num}.}} {cap}}}" + inner[end:]
            new = latex[s:cs] + inner + latex[ce:e]
            latex = latex[:s] + new + latex[e:]
            pos = s + len(new)
    return latex


def _number_equations(latex, labels):
    counter = [0]

    def repl(m):
        body = m.group(2)
        lm = re.search(r"\\label\{([^{}]+)\}", body)
        num = None
        if lm and lm.group(1) in labels:
            num = labels[lm.group(1)]["num"]
            try:
                counter[0] = int(re.sub(r"\D", "", num) or counter[0])
            except ValueError:
                pass
        elif m.group(1) == "equation":
            counter[0] += 1
            num = str(counter[0])
        body = re.sub(r"\\label\{[^{}]*\}", "", body).strip()
        tag = f" \\qquad ({num})" if num else ""
        return f"\\[ {body}{tag} \\]"

    return re.sub(r"\\begin\{(equation\*?)\}(.*?)\\end\{\1\}", repl, latex, flags=re.S)


def _resolve(latex, resolver):
    latex = re.sub(
        r"\\(cite|citep|citet|parencite|textcite|autocite|citealp|citenum)\*?(?:\[[^\]]*\]){0,2}\{([^{}]+)\}",
        lambda m: resolver.cite(m.group(1), m.group(2)), latex)
    latex = re.sub(r"\\(ref|eqref|autoref|cref|Cref|pageref)\*?\{([^{}]+)\}",
                   lambda m: resolver.ref(m.group(1), m.group(2)), latex)
    return latex


def _pandoc_preamble(extra: str) -> str:
    lines = []
    for line in extra.split("\n"):
        s = line.strip()
        if not s or s.startswith("%") or s.startswith("\\jfusepackage"):
            continue
        s = re.sub(r"^\\jfifundefined\{[^{}]*\}\{(.*)\}$", r"\1", s)
        s = s.replace("\\providecommand", "\\newcommand")
        lines.append(s)
    return "\\documentclass{article}\n" + "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------

def _txt(s):
    out = []
    for i, w in enumerate(re.split(r"(\s+)", s)):
        if not w:
            continue
        out.append({"t": "Space"} if w.isspace() else {"t": "Str", "c": w})
    return out


def _styled(blocks_or_inlines, style, is_inlines=True):
    blocks = [{"t": "Para", "c": blocks_or_inlines}] if is_inlines else blocks_or_inlines
    return {"t": "Div", "c": [["", [], [["custom-style", style]]], blocks]}


def _first_inlines(blocks):
    out = []
    for b in blocks:
        if b.get("t") in ("Para", "Plain"):
            if out:
                out.append({"t": "Space"})
            out.extend(b["c"])
    return out


def _header(text, level=1):
    return {"t": "Header", "c": [level, ["", ["unnumbered"], []], _txt(text)]}


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------

def export_docx(paper, template, production, build_dir, out_path):
    from .render import build_context

    labels = parse_aux(os.path.join(build_dir, "main.aux"))
    if paper.bib_files:
        refs = parse_bbl(os.path.join(build_dir, "main.bbl"))
    else:
        refs = [dict(r) for r in paper.references]
    numeric = str(template.config.get("citations", "numeric")).lower().startswith("num")
    if not paper.references_numbered and not paper.bib_files:
        numeric = False
    resolver = Resolver(labels, refs, numeric)
    ctx = build_context(paper, template, production)

    with tempfile.TemporaryDirectory() as tmp:
        def fix(latex):
            latex = re.sub(r"\\centering\b|\\hfill\b", "", latex)
            latex = _graphics_for_word(latex, build_dir, tmp)
            latex = _number_floats(latex, labels)
            latex = _number_equations(latex, labels)
            latex = _resolve(latex, resolver)
            return latex

        segments = [paper.title, paper.abstract, fix(paper.body)]
        segments += [fix(b["content"]) for b in paper.back_matter]
        segments += list(paper.affiliations)
        segments += [_resolve(r["text"], resolver) for r in refs]
        blocks, api = pd.latex_segments_to_blocks(segments, _pandoc_preamble(paper.extra_preamble))
        it = iter(blocks)
        title_b, abstract_b, body_b = next(it), next(it), next(it)
        back_b = [next(it) for _ in paper.back_matter]
        aff_b = [next(it) for _ in paper.affiliations]
        ref_b = [next(it) for _ in refs]

        doc = []
        prod = ctx["production_raw"]
        journal = template.journal
        info = [journal.get("name", "")]
        vol = ", ".join(x for x in (f"Vol. {prod['volume']}" if prod.get("volume") else "",
                                     f"No. {prod['issue']}" if prod.get("issue") else "") if x)
        if vol:
            info.append(f"{vol} ({prod.get('year', '')})")
        if journal.get("issn"):
            info.append(f"ISSN {journal['issn']}")
        if prod.get("doi"):
            info.append(f"DOI: {prod['doi']}")
        doc.append(_styled(_txt("  |  ".join(x for x in info if x)), "Journal Info"))
        if prod.get("article_type"):
            doc.append(_styled(_txt(prod["article_type"]), "Article Type"))
        doc.append(_styled(_first_inlines(title_b), "Title"))

        inl = []
        for i, a in enumerate(paper.authors):
            if i:
                inl += [{"t": "Str", "c": ","}, {"t": "Space"}]
            inl += _txt(a.name)
            marks = [str(x) for x in a.affiliations] + (["*"] if a.corresponding else [])
            if marks:
                inl.append({"t": "Superscript", "c": [{"t": "Str", "c": ",".join(marks)}]})
        if inl:
            doc.append(_styled(inl, "Author"))
        for i, ab in enumerate(aff_b):
            doc.append(_styled([{"t": "Superscript", "c": [{"t": "Str", "c": str(i + 1)}]}, {"t": "Space"}] + _first_inlines(ab), "Affiliation"))
        corr = [a for a in paper.authors if a.corresponding and a.email]
        if corr:
            text = "; ".join(f"{a.name} ({a.email})" for a in corr)
            doc.append(_styled([{"t": "Str", "c": "*Corresponding"}, {"t": "Space"}, {"t": "Str", "c": "author:"}, {"t": "Space"}] + _txt(text), "Correspondence"))
        hist = "; ".join(f"{k.capitalize()}: {prod[k]}" for k in ("received", "revised", "accepted", "published") if prod.get(k))
        if hist:
            doc.append(_styled(_txt(hist), "Article History"))
        doc.append(_styled(_txt("Abstract"), "Abstract Title"))
        doc.append(_styled(abstract_b or [{"t": "Para", "c": []}], "Abstract", is_inlines=False))
        if paper.keywords:
            doc.append(_styled([{"t": "Strong", "c": _txt("Keywords:")}, {"t": "Space"}] + _txt("; ".join(paper.keywords)), "Keywords"))
        doc.extend(body_b)
        for b, blocks_ in zip(paper.back_matter, back_b):
            doc.append(_header(b["title"]))
            doc.extend(blocks_)
        if ref_b:
            doc.append(_header(template.config.get("references_title", "References")))
            for i, rb in enumerate(ref_b):
                prefix = [{"t": "Str", "c": f"[{i + 1}]"}, {"t": "Space"}] if numeric else []
                doc.append(_styled(prefix + _first_inlines(rb), "Reference"))

        ast = {"pandoc-api-version": api, "meta": {}, "blocks": doc}
        ref_docx = template.reference_docx or os.path.join(ASSETS, "reference.docx")
        args = ["-f", "json", "-t", "docx", "-o", os.path.abspath(out_path), "--number-sections",
                f"--resource-path={build_dir}:{tmp}"]
        if os.path.exists(ref_docx):
            args.append(f"--reference-doc={ref_docx}")
        pd.run(args, json.dumps(ast), cwd=build_dir)
    _finish_docx(out_path, template, prod)
    return out_path


def _finish_docx(path, template, prod):
    """Running header with the journal name and a page-number footer."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document(path)
    # pandoc puts each figure in a one-cell table; unwrap it so every viewer centres it
    body = doc.element.body
    for tbl in list(body.iter(qn("w:tbl"))):
        style = tbl.find(qn("w:tblPr") + "/" + qn("w:tblStyle"))
        is_fig = style is not None and style.get(qn("w:val")) == "FigureTable"
        if not is_fig or not list(tbl.iter(qn("w:drawing"))):
            continue
        parent = tbl.getparent()
        idx = parent.index(tbl)
        for p in tbl.iter(qn("w:p")):
            if not list(p.iter(qn("w:drawing"))) and not "".join(p.itertext()).strip():
                continue
            pPr = p.find(qn("w:pPr"))
            if pPr is None:
                pPr = OxmlElement("w:pPr")
                p.insert(0, pPr)
            if pPr.find(qn("w:jc")) is None:
                jc = OxmlElement("w:jc")
                jc.set(qn("w:val"), "center")
                pPr.append(jc)
            parent.insert(idx, p)
            idx += 1
        parent.remove(tbl)
    journal = template.journal.get("name", "")
    for section in doc.sections:
        hp = section.header.paragraphs[0] if section.header.paragraphs else section.header.add_paragraph()
        hp.text = journal + (f"  |  Vol. {prod['volume']}" if prod.get("volume") else "") + (f" ({prod.get('year')})" if prod.get("year") else "")
        for r in hp.runs:
            r.font.size = Pt(8)
        fp = section.footer.paragraphs[0] if section.footer.paragraphs else section.footer.add_paragraph()
        fp.text = ""
        fp.alignment = 2
        run = fp.add_run()
        for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
            if tag:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), tag)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            run._r.append(el)
        run.font.size = Pt(8)
    doc.save(path)

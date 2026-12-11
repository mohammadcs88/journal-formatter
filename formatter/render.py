"""Fill a journal template (main.tex.j2) with a Paper.

Jinja2 is used with LaTeX-friendly delimiters so that braces stay free:

    ((( title )))                     value
    ((* for a in authors *)) ... ((* endfor *))   logic
    ((= comment =))                   comment
"""
from __future__ import annotations

import datetime as _dt
import re

from jinja2 import ChainableUndefined
from jinja2.sandbox import SandboxedEnvironment

from .latex_utils import latex_escape
from .model import Paper, running_authors, surname

# Characters pdflatex does not know out of the box -> LaTeX replacements.
UNICODE_MAP = {
    "\u03b1": r"\ensuremath{\alpha}", "\u03b2": r"\ensuremath{\beta}", "\u03b3": r"\ensuremath{\gamma}",
    "\u03b4": r"\ensuremath{\delta}", "\u03b5": r"\ensuremath{\varepsilon}", "\u03b6": r"\ensuremath{\zeta}",
    "\u03b7": r"\ensuremath{\eta}", "\u03b8": r"\ensuremath{\theta}", "\u03b9": r"\ensuremath{\iota}",
    "\u03ba": r"\ensuremath{\kappa}", "\u03bb": r"\ensuremath{\lambda}", "\u03bc": r"\ensuremath{\mu}",
    "\u03bd": r"\ensuremath{\nu}", "\u03be": r"\ensuremath{\xi}", "\u03c0": r"\ensuremath{\pi}",
    "\u03c1": r"\ensuremath{\rho}", "\u03c3": r"\ensuremath{\sigma}", "\u03c2": r"\ensuremath{\varsigma}",
    "\u03c4": r"\ensuremath{\tau}", "\u03c5": r"\ensuremath{\upsilon}", "\u03c6": r"\ensuremath{\phi}",
    "\u03d5": r"\ensuremath{\phi}", "\u03c7": r"\ensuremath{\chi}", "\u03c8": r"\ensuremath{\psi}",
    "\u03c9": r"\ensuremath{\omega}", "\u0393": r"\ensuremath{\Gamma}", "\u0394": r"\ensuremath{\Delta}",
    "\u0398": r"\ensuremath{\Theta}", "\u039b": r"\ensuremath{\Lambda}", "\u039e": r"\ensuremath{\Xi}",
    "\u03a0": r"\ensuremath{\Pi}", "\u03a3": r"\ensuremath{\Sigma}", "\u03a6": r"\ensuremath{\Phi}",
    "\u03a8": r"\ensuremath{\Psi}", "\u03a9": r"\ensuremath{\Omega}", "\u2126": r"\ensuremath{\Omega}",
    "\u00b5": r"\ensuremath{\mu}",
    "\u2264": r"\ensuremath{\leq}", "\u2265": r"\ensuremath{\geq}", "\u2260": r"\ensuremath{\neq}",
    "\u00b1": r"\ensuremath{\pm}", "\u2213": r"\ensuremath{\mp}", "\u00d7": r"\ensuremath{\times}",
    "\u00f7": r"\ensuremath{\div}", "\u221e": r"\ensuremath{\infty}", "\u2248": r"\ensuremath{\approx}",
    "\u2245": r"\ensuremath{\cong}", "\u2261": r"\ensuremath{\equiv}", "\u221d": r"\ensuremath{\propto}",
    "\u2211": r"\ensuremath{\sum}", "\u220f": r"\ensuremath{\prod}", "\u222b": r"\ensuremath{\int}",
    "\u221a": r"\ensuremath{\surd}", "\u2202": r"\ensuremath{\partial}", "\u2207": r"\ensuremath{\nabla}",
    "\u2208": r"\ensuremath{\in}", "\u2209": r"\ensuremath{\notin}", "\u2282": r"\ensuremath{\subset}",
    "\u2286": r"\ensuremath{\subseteq}", "\u222a": r"\ensuremath{\cup}", "\u2229": r"\ensuremath{\cap}",
    "\u2205": r"\ensuremath{\emptyset}", "\u2200": r"\ensuremath{\forall}", "\u2203": r"\ensuremath{\exists}",
    "\u2192": r"\ensuremath{\rightarrow}", "\u2190": r"\ensuremath{\leftarrow}", "\u2194": r"\ensuremath{\leftrightarrow}",
    "\u21d2": r"\ensuremath{\Rightarrow}", "\u21d4": r"\ensuremath{\Leftrightarrow}", "\u2191": r"\ensuremath{\uparrow}",
    "\u2193": r"\ensuremath{\downarrow}", "\u2227": r"\ensuremath{\wedge}", "\u2228": r"\ensuremath{\vee}",
    "\u00ac": r"\ensuremath{\neg}", "\u2295": r"\ensuremath{\oplus}", "\u2297": r"\ensuremath{\otimes}",
    "\u22c5": r"\ensuremath{\cdot}", "\u2219": r"\ensuremath{\cdot}", "\u00b7": r"\ensuremath{\cdot}",
    "\u2026": r"\ldots{}", "\u2032": r"\ensuremath{'}", "\u2033": r"\ensuremath{''}", "\u2212": r"\ensuremath{-}",
    "\u00b0": r"\ensuremath{^\circ}", "\u2103": r"\ensuremath{^\circ}C", "\u2030": r"\textperthousand{}",
    "\u2022": r"\textbullet{}", "\u2713": r"\ensuremath{\checkmark}", "\u2714": r"\ensuremath{\checkmark}",
    "\u2717": r"\ensuremath{\times}", "\u2718": r"\ensuremath{\times}", "\u2709": r"\Letter{}",
    "\u00b2": r"\textsuperscript{2}", "\u00b3": r"\textsuperscript{3}", "\u00b9": r"\textsuperscript{1}",
    "\u2070": r"\textsuperscript{0}", "\u2074": r"\textsuperscript{4}", "\u2075": r"\textsuperscript{5}",
    "\u2076": r"\textsuperscript{6}", "\u2077": r"\textsuperscript{7}", "\u2078": r"\textsuperscript{8}",
    "\u2079": r"\textsuperscript{9}", "\u207b": r"\textsuperscript{\textendash}", "\u2080": r"\textsubscript{0}",
    "\u2081": r"\textsubscript{1}", "\u2082": r"\textsubscript{2}", "\u2083": r"\textsubscript{3}",
    "\u2084": r"\textsubscript{4}", "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "", "\u00ad": r"\-",
    "\u2010": "-", "\u2011": "-", "\u2012": r"\textendash{}", "\u2002": " ", "\u2003": " ", "\u2009": r"\,",
    "\u202f": r"\,", "\ufb01": "fi", "\ufb02": "fl", "\u2122": r"\texttrademark{}", "\u20ac": r"\texteuro{}",
    "\u2116": r"No.", "\u25a0": r"\ensuremath{\blacksquare}", "\u25cf": r"\ensuremath{\bullet}",
    "\u2610": r"\ensuremath{\square}", "\u2605": r"\ensuremath{\star}", "\u2606": r"\ensuremath{\star}",
}

COMPAT = r"""
%% ---------------- added by journal-formatter ----------------
\makeatletter
\providecommand{\tightlist}{\setlength{\itemsep}{0pt}\setlength{\parskip}{0pt}}
\@ifpackageloaded{graphicx}{}{\usepackage{graphicx}}
\@ifpackageloaded{amsmath}{}{\usepackage{amsmath}}
\@ifpackageloaded{amssymb}{}{\usepackage{amssymb}}
\@ifpackageloaded{booktabs}{}{\usepackage{booktabs}}
\@ifpackageloaded{array}{}{\usepackage{array}}
\@ifpackageloaded{calc}{}{\usepackage{calc}}
\@ifpackageloaded{longtable}{}{\usepackage{longtable}}
\@ifpackageloaded{hyperref}{}{\usepackage[hidelinks]{hyperref}}
\newcommand{\jfusepackage}[2][]{\@ifpackageloaded{#2}{}{\usepackage[#1]{#2}}}
\newcommand{\jfifundefined}[2]{\@ifundefined{#1}{#2}{}}
\newlength{\jf@gw}
\newcommand{\jfgraphics}[2][\linewidth]{%
  \setbox\z@\hbox{\includegraphics{#2}}%
  \setlength{\jf@gw}{\wd\z@}%
  \ifdim\jf@gw>#1\relax\setlength{\jf@gw}{#1}\fi
  \includegraphics[width=\jf@gw,height=0.42\textheight,keepaspectratio]{#2}}
\providecommand{\pandocbounded}[1]{#1}
\providecommand{\Letter}{\ensuremath{\boxtimes}}
\providecommand{\refname}{References}
\AtBeginDocument{%
  \providecommand{\citep}{\cite}\providecommand{\citet}{\cite}%
  \providecommand{\parencite}{\cite}\providecommand{\textcite}{\cite}%
  \providecommand{\autocite}{\cite}\providecommand{\citeauthor}[1]{\cite{#1}}%
}
\makeatother
"""


def make_env() -> SandboxedEnvironment:
    env = SandboxedEnvironment(
        block_start_string="((*",
        block_end_string="*))",
        variable_start_string="(((",
        variable_end_string=")))",
        comment_start_string="((=",
        comment_end_string="=))",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
        keep_trailing_newline=True,
        undefined=ChainableUndefined,
    )
    env.filters["e"] = latex_escape
    env.filters["latex_escape"] = latex_escape
    env.filters["join_and"] = lambda items, sep=", ", last=" and ": (
        "" if not items else items[0] if len(items) == 1 else sep.join(items[:-1]) + last + items[-1]
    )
    env.filters["surname"] = surname
    env.filters["urlsafe"] = lambda v: re.sub(r"[\s{}\\%#^~<>\"]", "", str(v or ""))
    return env


def _bibliography(paper: Paper, style: str, title: str | None = None) -> str:
    if paper.bib_files:
        names = ",".join(b[:-4] if b.endswith(".bib") else b for b in paper.bib_files)
        return f"\\bibliographystyle{{{style}}}\n\\bibliography{{{names}}}"
    if not paper.references:
        return ""
    if paper.references_numbered or any(r.get("label") for r in paper.references):
        width = "99" if len(paper.references) < 100 else "999"
        lines = [f"\\begin{{thebibliography}}{{{width}}}"]
        for r in paper.references:
            lab = f"[{r['label']}]" if r.get("label") else ""
            lines.append(f"\\bibitem{lab}{{{r['key']}}} {r['text']}")
        lines.append("\\end{thebibliography}")
        return "\n".join(lines)
    heading = title or "\\refname"
    lines = [f"\\section*{{{heading}}}",
             "\\begin{list}{}{\\setlength{\\leftmargin}{1.5em}\\setlength{\\itemindent}{-1.5em}\\setlength{\\itemsep}{2pt}\\small}"]
    for r in paper.references:
        lines.append(f"\\item {r['text']}")
    lines.append("\\end{list}")
    return "\n".join(lines)


def build_context(paper: Paper, template, production: dict) -> dict:
    fields = template.fields
    prod_raw = {**fields, **{k: v for k, v in (production or {}).items() if v is not None}}
    if not prod_raw.get("year"):
        prod_raw["year"] = str(_dt.date.today().year)
    if not prod_raw.get("article_type") and paper.article_type:
        prod_raw["article_type"] = paper.article_type
    prod = {k: latex_escape(str(v)) for k, v in prod_raw.items()}

    authors = []
    for i, a in enumerate(paper.authors):
        authors.append({
            "index": i + 1,
            "name": latex_escape(a.name),
            "name_raw": a.name,
            "surname": latex_escape(surname(a.name)),
            "affiliations": list(a.affiliations),
            "aff_labels": ",".join(str(x) for x in a.affiliations),
            "markers": ",".join([str(x) for x in a.affiliations] + (["*"] if a.corresponding else [])),
            "email": latex_escape(a.email),
            "email_raw": a.email,
            "orcid": a.orcid,
            "corresponding": a.corresponding,
            "is_first": i == 0,
            "is_last": i == len(paper.authors) - 1,
        })
    corr = [x for x in authors if x["corresponding"]] or authors[:1]
    affs = [{"index": i + 1, "text": t} for i, t in enumerate(paper.affiliations)]
    back = {b["key"]: b["content"] for b in paper.back_matter}
    back_latex = "\n\n".join(f"\\section*{{{b['title']}}}\n{b['content']}" for b in paper.back_matter)
    journal = template.journal
    return {
        "paper": paper,
        "title": paper.title,
        "short_title": paper.short_title or paper.title,
        "running_title": paper.short_title or paper.title,
        "authors": authors,
        "corresponding_authors": corr,
        "corresponding": corr[0] if corr else {},
        "affiliations": affs,
        "running_authors": latex_escape(running_authors(paper.authors)),
        "abstract": paper.abstract,
        "keywords": [latex_escape(k) for k in paper.keywords],
        "keywords_raw": list(paper.keywords),
        "body": paper.body,
        "back_matter": paper.back_matter,
        "back": back,
        "back_matter_latex": back_latex,
        "references": paper.references,
        "bib_files": paper.bib_files,
        "bibliography_style": template.bibliography_style,
        "bibliography": _bibliography(paper, template.bibliography_style, template.config.get("references_title")),
        "journal": journal,
        "production": prod,
        "production_raw": prod_raw,
        "article_type": prod.get("article_type", ""),
        "today": _dt.date.today().isoformat(),
        "preamble_extras": "",  # filled in render_tex
    }


def compat_preamble(paper: Paper, engine: str, rendered: str) -> str:
    parts = [COMPAT]
    if re.search(r"\\(st|ul|hl)\{", paper.body):
        parts.append("\\makeatletter\\@ifpackageloaded{soul}{}{\\usepackage{soul}}\\makeatother")
    if engine == "pdflatex":
        used = sorted({ch for ch in rendered if ch in UNICODE_MAP})
        if used:
            parts.append("%% unicode characters found in the paper")
            for ch in used:
                parts.append(f"\\DeclareUnicodeCharacter{{{ord(ch):04X}}}{{{UNICODE_MAP[ch]}}}")
    if paper.extra_preamble.strip():
        parts.append("%% from the author's manuscript")
        parts.append(paper.extra_preamble)
    parts.append("%% ------------------------------------------------------------")
    return "\n".join(parts) + "\n"


def unsupported_characters(text: str, engine: str) -> list:
    """Characters pdflatex will likely fail on (Arabic, CJK, rare symbols)."""
    if engine != "pdflatex":
        return []
    bad = set()
    for ch in text:
        o = ord(ch)
        if o < 0x250 or ch in UNICODE_MAP:
            continue
        if 0x2000 <= o <= 0x206F:  # general punctuation mostly fine via utf8.def
            continue
        bad.add(ch)
    return sorted(bad)


def render_tex(paper: Paper, template, production: dict) -> tuple:
    """Return (tex_source, notes)."""
    env = make_env()
    src = template.source
    notes = []
    ctx = build_context(paper, template, production)
    uses_back = bool(re.search(r"back_matter|back\.", src))
    if not uses_back and paper.back_matter:
        ctx["body"] = ctx["body"].rstrip() + "\n\n" + ctx["back_matter_latex"] + "\n"
    if "bibliography" not in src and "references" not in src and ctx["bibliography"]:
        ctx["body"] = ctx["body"].rstrip() + "\n\n" + ctx["bibliography"] + "\n"
        notes.append("The template has no ((( bibliography ))) placeholder; references were added after the body.")
    # First pass to know which characters end up in the document.
    first = env.from_string(src).render(**ctx)
    ctx["preamble_extras"] = compat_preamble(paper, template.engine, first)
    tex = env.from_string(src).render(**ctx)
    if "preamble_extras" not in src:
        m = re.search(r"\\begin\{document\}", tex)
        if m:
            tex = tex[: m.start()] + ctx["preamble_extras"] + tex[m.start():]
    bad = unsupported_characters(tex, template.engine)
    if bad:
        notes.append("Characters pdflatex may not print: " + " ".join(bad[:30]) +
                     " — use engine: xelatex in template.yaml for Arabic or other scripts.")
    return tex, notes

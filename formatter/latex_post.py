"""Post-processing of the LaTeX that pandoc writes for a Word manuscript.

* puts figures (image + "Figure N." caption) into figure floats
* turns pandoc's longtables into table floats (journal classes are often
  two-column, where longtable does not work)
* turns [1], [2, 3], [4]-[6] into \\cite{ref1}, ... when the reference list is numbered
* turns "Figure 2", "Table 1", "Eq. (3)" into \\ref / \\eqref
"""
from __future__ import annotations

import re

from .latex_utils import read_group

LONG_TABLE_ROWS = 40


def postprocess_body(latex: str, figures, table_ids, n_refs: int) -> str:
    latex = _unwrap_hypertargets(latex)
    latex = _insert_figures(latex, figures)
    latex = convert_longtables(latex)
    latex = re.sub(r"\\includegraphics\{([^{}]+)\}", r"\\jfgraphics{\1}", latex)
    if n_refs:
        latex = convert_numeric_citations(latex, n_refs)
    latex = link_cross_references(latex, {f["label"] for f in figures}, table_ids)
    # "where x is ..." continuing after a display equation is not a new paragraph
    latex = re.sub(r"(\\end\{equation\*?\}|\\\])\n\s*\n(?=[a-z])", r"\1\n", latex)
    latex = re.sub(r"\n{3,}", "\n\n", latex)
    return latex.strip() + "\n"


def _unwrap_hypertargets(latex: str) -> str:
    pat = re.compile(
        r"\\hypertarget\{[^{}]*\}\{%\n(\\(?:sub)*section\*?\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}\\label\{[^{}]*\})\}"
    )
    return pat.sub(lambda m: m.group(1), latex)


def figure_latex(paths, caption, label) -> str:
    lines = ["\\begin{figure}[htbp]", "\\centering"]
    if len(paths) == 1:
        lines.append(f"\\jfgraphics{{{paths[0]}}}")
    else:
        width = "0.48" if len(paths) in (2, 4) else "0.32"
        parts = [f"\\jfgraphics[{width}\\linewidth]{{{p}}}" for p in paths]
        per_row = 2 if width == "0.48" else 3
        rows = [parts[i : i + per_row] for i in range(0, len(parts), per_row)]
        lines.append("\\\\[4pt]\n".join("\\hfill\n".join(r) for r in rows))
    if caption:
        lines.append(f"\\caption{{{caption}}}")
    lines.append(f"\\label{{{label}}}")
    lines.append("\\end{figure}")
    return "\n".join(lines)


def _insert_figures(latex, figures):
    for f in figures:
        token = f"JFFIGURE{f['n']:04d}"
        latex = latex.replace(token, figure_latex(f["paths"], f.get("caption_latex", ""), f["label"]))
    return latex


# ---------------------------------------------------------------------------
# longtable -> table + tabular
# ---------------------------------------------------------------------------

def convert_longtables(latex: str, keep_long: bool = True) -> str:
    out = []
    pos = 0
    begin = re.compile(r"\\begin\{longtable\}(\[[^\]]*\])?")
    while True:
        m = begin.search(latex, pos)
        if not m:
            out.append(latex[pos:])
            break
        spec, after_spec = read_group(latex, m.end())
        end = latex.find("\\end{longtable}", after_spec)
        if spec is None or end < 0:
            out.append(latex[pos:])
            break
        content = latex[after_spec:end]
        converted = _longtable_to_tabular(spec, content, keep_long)
        out.append(latex[pos : m.start()])
        out.append(converted if converted is not None else latex[m.start() : end + len("\\end{longtable}")])
        pos = end + len("\\end{longtable}")
    return "".join(out)


def _longtable_to_tabular(spec, content, keep_long):
    c = content.strip("\n")
    caption, label = None, None
    cm = re.match(r"\s*\\caption", c)
    if cm:
        cap, p = read_group(c, cm.end())
        caption = cap
        rest = c[p:]
        lm = re.match(r"\s*\\label\{([^{}]*)\}", rest)
        if lm:
            label = lm.group(1)
            rest = rest[lm.end():]
        rest = re.sub(r"^\s*\\tabularnewline", "", rest)
        c = rest
    if "\\endfirsthead" in c:
        head, remainder = c.split("\\endfirsthead", 1)
        remainder = remainder.split("\\endhead", 1)[1] if "\\endhead" in remainder else remainder
    elif "\\endhead" in c:
        head, remainder = c.split("\\endhead", 1)
    else:
        head, remainder = "", c
    foot = ""
    if "\\endlastfoot" in remainder:
        foot, body = remainder.split("\\endlastfoot", 1)
        foot = foot.replace("\\endfoot", "")
    else:
        body = remainder
    n_rows = body.count("\\\\")
    if keep_long and n_rows > LONG_TABLE_ROWS:
        return None
    tabular = "\\begin{tabular}{" + spec + "}\n" + head.strip("\n") + "\n" + body.strip("\n") + "\n" + foot.strip("\n") + "\n\\end{tabular}"
    if caption is None:
        return "\\begin{center}\n" + tabular + "\n\\end{center}"
    lab = f"\\label{{{label}}}" if label else ""
    return "\\begin{table}[htbp]\n\\centering\n\\caption{" + caption + "}" + lab + "\n" + tabular + "\n\\end{table}"


# ---------------------------------------------------------------------------
# citations and cross references
# ---------------------------------------------------------------------------

_DASH = r"(?:---|--|\u2013|\u2014|-)"


def _expand(group: str, n: int):
    nums = []
    for part in re.split(r"\s*[,;]\s*", group.strip()):
        if not part:
            continue
        rm = re.fullmatch(r"(\d+)\s*" + _DASH + r"\s*(\d+)", part)
        if rm:
            a, b = int(rm.group(1)), int(rm.group(2))
            if not (1 <= a < b <= n and b - a < 60):
                return None
            nums.extend(range(a, b + 1))
        elif part.isdigit():
            k = int(part)
            if not 1 <= k <= n:
                return None
            nums.append(k)
        else:
            return None
    return nums or None


def convert_numeric_citations(latex: str, n: int) -> str:
    def cite(nums):
        return "\\cite{" + ",".join(f"ref{k}" for k in nums) + "}"

    def rng(m):
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= a < b <= n and b - a < 60:
            return cite(range(a, b + 1))
        return m.group(0)

    latex = re.sub(r"\{\[\}(\d+)\{\]\}\s*" + _DASH + r"\s*\{\[\}(\d+)\{\]\}", rng, latex)

    def grp(m):
        nums = _expand(m.group(1), n)
        return cite(nums) if nums else m.group(0)

    latex = re.sub(r"\{\[\}\s*(\d+(?:\s*(?:,|;|" + _DASH + r")\s*\d+)*)\s*\{\]\}", grp, latex)
    # "\cite{ref1}, \cite{ref2}" -> "\cite{ref1,ref2}"
    latex = re.sub(r"\\cite\{([^{}]+)\}\s*,\s*\\cite\{([^{}]+)\}", r"\\cite{\1,\2}", latex)
    return latex


def link_cross_references(latex: str, fig_labels, table_ids) -> str:
    eq_labels = set(re.findall(r"\\label\{(eq:[^{}]+)\}", latex))

    def fig(m):
        lab = f"fig:{m.group(3)}"
        return f"{m.group(1)}~\\ref{{{lab}}}" if lab in fig_labels else m.group(0)

    def tab(m):
        lab = f"tab:{m.group(3)}"
        return f"{m.group(1)}~\\ref{{{lab}}}" if lab in table_ids else m.group(0)

    def eq(m):
        lab = f"eq:{m.group(3)}"
        return f"{m.group(1)}~\\eqref{{{lab}}}" if lab in eq_labels else m.group(0)

    latex = re.sub(r"\b(Figures?|Figs?\.|figures?|figs?\.)(\s|~)+(\d+)(?![\d.]*\d)", fig, latex)
    latex = re.sub(r"\b(Tables?|tables?)(\s|~)+(\d+|[IVX]+)\b", tab, latex)
    latex = re.sub(r"\b(Eqs?\.|Equations?|equations?|eqs?\.)(\s|~)*\((\d+[a-z]?)\)", eq, latex)
    return latex

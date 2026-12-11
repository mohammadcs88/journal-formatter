"""Read a LaTeX manuscript (.tex, or .zip with figures and .bib) into a Paper.

Handles the common ways authors write front matter: authblk (\\author[1]{}
\\affil[1]{}), elsarticle (\\author[a]{} \\address[a]{} / \\affiliation{} \\ead{}),
Springer Nature (\\author*[1]{\\fnm{} \\sur{}} \\affil*[1]{\\orgname{}}), LNCS
(\\inst{} \\institute{}), IEEE (\\IEEEauthorblockN/A), and plain \\author{... \\and ...}.
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile

from .latex_utils import (
    all_commands,
    find_environment,
    latex_to_plain,
    parse_command,
    read_group,
    remove_spans,
    strip_comments,
)
from .model import Author, Paper

# Packages from the author's preamble that are safe to load on top of a journal class.
SAFE_PACKAGES = {
    "amsmath", "amssymb", "amsfonts", "amsthm", "mathtools", "bm", "mathrsfs", "upgreek", "dsfont", "bbm",
    "graphicx", "subcaption", "subfig", "booktabs", "multirow", "makecell", "array", "tabularx", "longtable",
    "threeparttable", "threeparttablex", "siunitx", "algorithm", "algorithmic", "algorithmicx", "algpseudocode",
    "algorithm2e", "listings", "xcolor", "color", "url", "float", "placeins", "soul", "ulem", "textcomp",
    "xspace", "cancel", "physics", "diagbox", "colortbl", "rotating", "pdflscape", "lscape", "wrapfig",
    "adjustbox", "tikz", "pgfplots", "mhchem", "chemfig", "enumitem", "comment", "verbatim", "fancyvrb",
    "nicefrac", "xfrac", "stmaryrd", "esint", "mathabx", "pifont", "wasysym", "gensymb", "units", "tabulary",
    "hhline", "arydshln", "dcolumn", "ragged2e", "csquotes", "cleveref", "framed", "mdframed", "tcolorbox",
    "pgfplotstable", "circuitikz", "forest", "qtree", "tikz-cd", "braket", "bbold", "eucal", "accents",
    "amsbsy", "amscd", "mathdots", "steinmetz", "empheq", "tensor", "xparse", "etoolbox", "calc", "ifthen",
}
# Packages the journal template decides on; never copied from the manuscript.
TEMPLATE_PACKAGES = {
    "geometry", "fancyhdr", "titlesec", "titling", "natbib", "cite", "biblatex", "hyperref", "inputenc",
    "fontenc", "times", "mathptmx", "newtxtext", "newtxmath", "lmodern", "helvet", "authblk", "lineno",
    "setspace", "caption", "babel", "polyglossia", "fontspec", "microtype", "lastpage", "sectsty",
    "abstract", "multicol", "balance", "orcidlink", "parskip", "indentfirst", "footmisc", "bookmark",
    "showframe", "layout", "vmargin", "a4wide", "fullpage", "anysize", "draftwatermark", "background",
}
MACRO_COMMANDS = [
    "newcommand", "providecommand", "DeclareMathOperator", "newtheorem", "newenvironment", "def", "gdef",
    "let", "newcolumntype", "definecolor", "graphicspath", "theoremstyle", "DeclareMathAlphabet",
    "DeclarePairedDelimiter", "DeclareRobustCommand", "newcounter", "newlength", "newif", "SetKwInOut",
    "SetKwInput", "SetKw", "SetKwFunction", "algnewcommand", "renewcommand", "crefname", "Crefname",
    "tikzset", "pgfplotsset", "sisetup", "lstset", "lstdefinestyle", "captionsetup",
]
FRONT_COMMANDS = [
    "title", "author", "affil", "affiliation", "address", "institute", "email", "ead", "date", "keywords",
    "keyword", "corres", "cortext", "fntext", "tnotetext", "orcid", "markboth", "maketitle", "thanks",
    "IEEEpeerreviewmaketitle", "IEEEoverridecommandlockouts", "IEEEtitleabstractindextext", "titlerunning",
    "authorrunning", "linenumbers", "nolinenumbers", "pagestyle", "thispagestyle", "tnoteref", "runningtitle",
    "shorttitle", "shortauthors", "dates", "received", "accepted", "abbrev", "pacs", "msc", "jyear", "jvol",
    "jnum", "subtitle", "pubyear", "doi", "articletype", "graphicalabstract", "highlights", "abstract",
]


def read_latex(path: str, asset_dir: str) -> Paper:
    os.makedirs(asset_dir, exist_ok=True)
    src_dir = os.path.join(asset_dir, "_source")
    if os.path.isdir(src_dir):
        shutil.rmtree(src_dir)
    os.makedirs(src_dir)
    if path.lower().endswith(".zip"):
        _safe_extract(path, src_dir)
    else:
        shutil.copy(path, os.path.join(src_dir, os.path.basename(path)))
    main = _find_main(src_dir)
    if not main:
        raise ValueError("No .tex file with \\documentclass and \\begin{document} was found.")
    main_dir = os.path.dirname(main)
    paper = Paper(source_type="latex", source_name=os.path.basename(path))

    text = _read(main)
    text = _expand_inputs(text, main_dir, depth=0)
    text = strip_comments(text)
    b = re.search(r"\\begin\{document\}", text)
    e = re.search(r"\\end\{document\}", text)
    preamble = text[: b.start()] if b else ""
    body = text[b.end() : e.start() if e else len(text)] if b else text

    # ---- front matter ----------------------------------------------------
    first_section = re.search(r"\\(section|chapter)\*?\s*[\[{]", body)
    front_limit = first_section.start() if first_section else len(body)
    # front matter can sit in the preamble or before the first \section
    front_src = preamble + "\n\\JFBODYSTART\n" + body[:front_limit]
    rest = body[front_limit:]

    paper.title, paper.short_title = _title(front_src)
    _authors(front_src, paper)
    paper.abstract = _abstract(front_src, paper)
    paper.keywords, kw_spans = _keywords(front_src)

    # whatever is left in the front part (after removing front matter) belongs to the body
    split = front_src.index("\\JFBODYSTART") + len("\\JFBODYSTART")
    front_body = _remove_front_matter(front_src[split:], kw_spans, offset=split)
    body = front_body.strip() + "\n\n" + rest

    # ---- bibliography ----------------------------------------------------
    body, bib_names = _take_bibliography(body, preamble, paper)
    for name in bib_names:
        cand = os.path.join(main_dir, name if name.endswith(".bib") else name + ".bib")
        if os.path.exists(cand):
            dest = os.path.basename(cand)
            shutil.copy(cand, os.path.join(asset_dir, dest))
            paper.bib_files.append(dest)
        else:
            paper.warn(f"Bibliography file {name}.bib is missing from the upload.")
    if bib_names and not paper.bib_files and not paper.references:
        bbl = _find_bbl(main, main_dir)
        if bbl:
            paper.references = _thebibliography_items(_read(bbl))
            paper.warn("Used the .bbl file because the .bib file was missing.")
    if not paper.bib_files and not paper.references:
        paper.warn("No references found (no .bib file or thebibliography).")

    body = re.sub(r"\\end\{frontmatter\}|\\begin\{frontmatter\}", "", body)
    paper.body = re.sub(r"\n{3,}", "\n\n", body).strip() + "\n"

    # ---- macros & packages ----------------------------------------------
    paper.extra_preamble = _extra_preamble(preamble, paper)

    # ---- assets: copy everything next to the main file -------------------
    for root, dirs, files in os.walk(main_dir):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, main_dir)
            if os.path.abspath(full) == os.path.abspath(main):
                continue
            if f.lower().endswith((".aux", ".log", ".out", ".bbl", ".blg", ".fls", ".fdb_latexmk", ".synctex.gz",
                                   ".toc", ".lof", ".lot", ".run.xml", ".bcf", ".cls", ".bst")):
                continue
            dest = os.path.join(asset_dir, rel)
            if os.path.exists(dest):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy(full, dest)
    shutil.rmtree(src_dir, ignore_errors=True)
    if not paper.title:
        paper.warn("Could not find \\title{...}.")
    if not paper.authors:
        paper.warn("Could not find the authors.")
    return paper


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------

def _safe_extract(zip_path, dest):
    with zipfile.ZipFile(zip_path) as z:
        total = 0
        for info in z.infolist():
            name = info.filename
            if name.startswith("__MACOSX/") or name.endswith("/"):
                continue
            target = os.path.abspath(os.path.join(dest, name))
            if not target.startswith(os.path.abspath(dest) + os.sep):
                continue  # zip-slip
            total += info.file_size
            if total > 300 * 1024 * 1024:
                raise ValueError("ZIP is too large (over 300 MB uncompressed).")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _read(path):
    with open(path, "rb") as fh:
        data = fh.read()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _find_main(src_dir):
    cands = []
    for root, _, files in os.walk(src_dir):
        for f in files:
            if f.lower().endswith(".tex"):
                p = os.path.join(root, f)
                t = _read(p)
                if re.search(r"\\documentclass", t) and re.search(r"\\begin\{document\}", t):
                    score = len(t)
                    if os.path.splitext(f)[0].lower() in ("main", "manuscript", "paper", "article"):
                        score += 10 ** 7
                    if "template" in p.lower() or "sample" in f.lower():
                        score -= 10 ** 7
                    cands.append((score, p))
    if not cands:
        return None
    return sorted(cands)[-1][1]


def _expand_inputs(text, base_dir, depth):
    if depth > 6:
        return text

    def repl(m):
        name = m.group(2).strip()
        for cand in (name, name + ".tex"):
            p = os.path.normpath(os.path.join(base_dir, cand))
            if p.startswith(os.path.abspath(base_dir)) and os.path.isfile(p):
                return _expand_inputs(_read(p), base_dir, depth + 1)
        return m.group(0)

    return re.sub(r"\\(input|include|subfile)\{([^{}]+)\}", repl, text)


def _find_bbl(main, main_dir):
    cand = os.path.splitext(main)[0] + ".bbl"
    if os.path.exists(cand):
        return cand
    for f in os.listdir(main_dir):
        if f.endswith(".bbl"):
            return os.path.join(main_dir, f)
    return None


# ---------------------------------------------------------------------------
# front matter
# ---------------------------------------------------------------------------

def _clean(s):
    s = s or ""
    s = re.sub(r"\\\\(\[[^\]]*\])?", " ", s)
    s = re.sub(r"\\newline\b", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _strip_cmds(s, names):
    for n in names:
        while True:
            c = parse_command(s, n, 0, 1)
            if not c:
                break
            s = s[: c["start"]] + s[c["end"] :]
    return s


def _title(src):
    c = parse_command(src, "title", 0, 1)
    if not c or not c["args"]:
        return "", ""
    title = _strip_cmds(c["args"][0], ["thanks", "tnoteref", "footnote"])
    short = c["optional"] or ""
    rt = parse_command(src, "titlerunning", 0, 1) or parse_command(src, "runningtitle", 0, 1) or parse_command(src, "shorttitle", 0, 1)
    if rt and rt["args"] and not short:
        short = rt["args"][0]
    return _clean(title), _clean(short)


def _affil_text(s):
    # Springer Nature: \orgdiv{..}, \orgname{..}, \orgaddress{\street{..}, \city{..}, ...}
    s = re.sub(r"\\(orgdiv|orgname|street|city|postcode|state|country|orgaddress)\s*\{", "{", s)
    # elsarticle key=value form
    if re.search(r"\b(organization|city|country|addressline)\s*=", s):
        vals = re.findall(r"(?:organization|addressline|city|postcode|state|country)\s*=\s*\{([^{}]*)\}", s)
        if vals:
            s = ", ".join(v.strip() for v in vals if v.strip())
    s = _strip_cmds(s, ["email", "ead", "thanks"])
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s*,\s*,", ",", s)
    return _clean(s).strip(" ,;")


_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+")


def _emails_in(s):
    s = s.replace("\\_", "_")
    return [m.group(0) for m in _EMAIL.finditer(s)]


def _orcid_in(s):
    m = re.search(r"\b(\d{4}-\d{4}-\d{4}-\d{3}[\dX])\b", s)
    return m.group(1) if m else ""


def _authors(src, paper):
    author_cmds = list(all_commands(src, "author", 1))
    aff_cmds = []
    for name in ("affil", "affiliation", "address"):
        aff_cmds += list(all_commands(src, name, 1))
    aff_cmds.sort(key=lambda c: c["start"])
    ieee = "\\IEEEauthorblockN" in src
    institute = parse_command(src, "institute", 0, 1)

    if ieee:
        _authors_ieee(src, paper)
    elif len(author_cmds) > 1 or (author_cmds and author_cmds[0]["optional"] is not None) or (author_cmds and aff_cmds):
        _authors_labelled(src, author_cmds, aff_cmds, paper)
    elif author_cmds:
        _authors_single(author_cmds[0]["args"][0] if author_cmds[0]["args"] else "", institute, paper)

    # e-mails written as \ead{} / \email{} outside author blocks (elsarticle)
    for c in list(all_commands(src, "ead", 1)) + list(all_commands(src, "email", 1)):
        if not c["args"]:
            continue
        e = c["args"][0].replace("\\_", "_").strip()
        owner = None
        for a, (s, _) in zip(paper.authors, getattr(paper, "_author_spans", [])):
            if s < c["start"]:
                owner = a
        if owner and not owner.email and _EMAIL.search(e):
            owner.email = e
    if hasattr(paper, "_author_spans"):
        del paper._author_spans
    # \cortext / \thanks with "correspond" and an e-mail
    if paper.authors and not any(a.corresponding for a in paper.authors):
        with_mail = [a for a in paper.authors if a.email]
        (with_mail or paper.authors)[0].corresponding = True
    if paper.authors and not any(a.email for a in paper.authors):
        paper.warn("No e-mail found for the corresponding author.")


def _parse_name(raw):
    """Return (name, markers, email, orcid, corresponding) from an author name argument."""
    corr = bool(re.search(r"\\corref|\\cormark|correspond", raw, re.I))
    emails = _emails_in(raw)
    orcid = _orcid_in(raw)
    markers = []
    for pat in (r"\\inst\{([^{}]*)\}", r"\\textsuperscript\{([^{}]*)\}", r"\$\^\{?([^${}]*)\}?\$", r"\\IEEEauthorrefmark\{([^{}]*)\}"):
        for m in re.finditer(pat, raw):
            markers += [x.strip() for x in re.split(r"[,;]", m.group(1).replace("\\ast", "*")) if x.strip()]
    if any(mk in ("*", "\\ast") for mk in markers):
        corr = True
    markers = [m for m in markers if m not in ("*", "\\ast", "\\dagger", "\u2020")]
    raw = re.sub(r"\\(inst|textsuperscript|IEEEauthorrefmark)\{[^{}]*\}|\$\^[^$]*\$", "", raw)
    name = latex_to_plain(_strip_cmds(raw, ["thanks", "footnote", "corref", "fnref", "ead", "email", "orcidlink", "orcid", "cormark"]))
    return name, markers, (emails[0] if emails else ""), orcid, corr


def _authors_labelled(src, author_cmds, aff_cmds, paper):
    labels = {}
    affs = []
    for c in aff_cmds:
        text = _affil_text(c["args"][0]) if c["args"] else ""
        if not text:
            continue
        affs.append(text)
        if c["optional"]:
            labels[c["optional"].strip()] = len(affs)
    paper.affiliations = affs
    paper._author_spans = []
    for c in author_cmds:
        if not c["args"]:
            continue
        name, markers, email, orcid, corr = _parse_name(c["args"][0])
        if c["starred"]:
            corr = True
        idx = []
        if c["optional"]:
            for lab in re.split(r"[,;]", c["optional"]):
                lab = lab.strip()
                if lab in labels:
                    idx.append(labels[lab])
                elif lab.isdigit() and not labels and int(lab) <= len(affs):
                    idx.append(int(lab))
                elif lab in ("*",):
                    corr = True
        for mk in markers:
            if mk in labels:
                idx.append(labels[mk])
        if not idx and aff_cmds and not labels:
            # authblk without labels: the next \affil after this author
            nxt = [i for i, a in enumerate(aff_cmds) if a["start"] > c["start"]]
            if nxt:
                idx = [nxt[0] + 1]
        if name:
            paper.authors.append(Author(name=name, affiliations=sorted(set(idx)), email=email, orcid=orcid, corresponding=corr))
            paper._author_spans.append((c["start"], c["end"]))
    if len(affs) == 1:
        for a in paper.authors:
            a.affiliations = a.affiliations or [1]


def _authors_single(arg, institute, paper):
    chunks = re.split(r"\\and\b|\\AND\b", arg)
    insts, inst_emails = [], []
    if institute and institute["args"]:
        for x in re.split(r"\\and\b", institute["args"][0]):
            t = _affil_text(x)
            if t:
                insts.append(t)
                inst_emails.append(_emails_in(x))
    affs = list(insts)
    for chunk in chunks:
        lines = [l for l in re.split(r"\\\\(?:\[[^\]]*\])?|\\newline", chunk) if l.strip()]
        if not lines:
            continue
        # a single line may hold several comma-separated names with markers
        names_line = lines[0]
        parts = [names_line]
        if re.search(r"\\textsuperscript|\$\^|\\inst", names_line) and "," in latex_to_plain(names_line):
            parts = re.split(r",(?![^{]*\})", names_line)
        new_authors = []
        for part in parts:
            name, markers, email, orcid, corr = _parse_name(part)
            if not name:
                continue
            idx = [int(m) for m in markers if m.isdigit()]
            new_authors.append(Author(name=name, affiliations=idx, email=email, orcid=orcid, corresponding=corr))
        aff_lines, emails = [], []
        for l in lines[1:]:
            em = _emails_in(l)
            if em and len(latex_to_plain(_strip_cmds(l, ["texttt", "email", "href", "url"]))) < 4:
                emails += em
                continue
            emails += em
            t = _affil_text(_strip_cmds(l, ["texttt", "email", "href", "url"]))
            if t:
                aff_lines.append(t)
        if aff_lines:
            text = ", ".join(aff_lines)
            if text not in affs:
                affs.append(text)
            ai = affs.index(text) + 1
            for a in new_authors:
                if not a.affiliations:
                    a.affiliations = [ai]
        for a, e in zip(new_authors, emails):
            a.email = a.email or e
        paper.authors.extend(new_authors)
    paper.affiliations = affs
    if len(affs) == 1:
        for a in paper.authors:
            a.affiliations = a.affiliations or [1]
    for i, ems in enumerate(inst_emails):
        for e in ems:
            for a in paper.authors:
                if not a.email and (i + 1) in a.affiliations:
                    a.email = e
                    break


def _authors_ieee(src, paper):
    pos = 0
    affs = []
    while True:
        n = parse_command(src, "IEEEauthorblockN", pos, 1)
        if not n:
            break
        names_raw = n["args"][0] if n["args"] else ""
        a = parse_command(src, "IEEEauthorblockA", n["end"], 1)
        aff_text, emails = "", []
        if a and a["args"] and a["start"] - n["end"] < 40:
            lines = [l for l in re.split(r"\\\\", a["args"][0]) if l.strip()]
            keep = []
            for l in lines:
                em = _emails_in(l)
                if em:
                    emails += em
                    continue
                t = _affil_text(l)
                if t:
                    keep.append(t)
            aff_text = ", ".join(keep)
            pos = a["end"]
        else:
            pos = n["end"]
        if aff_text and aff_text not in affs:
            affs.append(aff_text)
        for i, raw in enumerate(re.split(r",(?![^{]*\})|\\and\b", names_raw)):
            name, markers, email, orcid, corr = _parse_name(raw)
            if not name:
                continue
            idx = [affs.index(aff_text) + 1] if aff_text else []
            paper.authors.append(Author(name=name, affiliations=idx, email=email or (emails[i] if i < len(emails) else ""), orcid=orcid, corresponding=corr))
    paper.affiliations = affs


def _abstract(src, paper):
    env = find_environment(src, "abstract")
    if env:
        return _strip_cmds(src[env[1] : env[2]], ["keywords"]).strip()
    c = parse_command(src, "abstract", 0, 1)
    if c and c["args"]:
        return _strip_cmds(c["args"][0], ["keywords"]).strip()
    paper.warn("No abstract found.")
    return ""


def _keywords(src):
    spans = []
    for envname in ("keyword", "keywords", "IEEEkeywords", "kwd-group"):
        env = find_environment(src, envname)
        if env:
            spans.append((env[0], env[3]))
            return _split_keywords(src[env[1] : env[2]]), spans
    for cmd in ("keywords", "keyword", "kwd"):
        c = parse_command(src, cmd, 0, 1)
        if c and c["args"] and "JFBODYSTART" not in src[c["start"] : c["end"]]:
            spans.append((c["start"], c["end"]))
            return _split_keywords(c["args"][0]), spans
    m = re.search(
        r"(\\noindent\s*)?(\{\\bf\s*|\\textbf\{|\\textit\{|\\emph\{)?\s*(Key\s*words|Keywords|Index Terms)\s*[:.\u2014-]*\s*\}?\s*[:.\u2014-]*\s*(.+?)(\n\s*\n|\\par\b|$)",
        src,
        re.S,
    )
    if m:
        spans.append((m.start(), m.end()))
        return _split_keywords(m.group(4)), spans
    return [], spans


def _split_keywords(s):
    s = s.replace("\\sep", ";").replace("\\and", ";")
    s = re.sub(r"\\kwd\{([^{}]*)\}", r"\1;", s)
    plain = latex_to_plain(s)
    sep = ";" if ";" in plain else ","
    return [k.strip(" .") for k in plain.split(sep) if k.strip(" .")]


def _remove_front_matter(src, kw_spans, offset):
    """Remove title/author/abstract/keyword material from the start of the body."""
    spans = [(s - offset, e - offset) for s, e in kw_spans if s - offset >= 0]
    for envname in ("abstract", "IEEEkeywords", "keyword", "keywords", "graphicalabstract", "highlights"):
        pos = 0
        while True:
            env = find_environment(src, envname, pos)
            if not env:
                break
            spans.append((env[0], env[3]))
            pos = env[3]
    zero_arg = {"maketitle", "IEEEpeerreviewmaketitle", "IEEEoverridecommandlockouts", "linenumbers", "nolinenumbers"}
    for name in FRONT_COMMANDS + ["IEEEauthorblockN", "IEEEauthorblockA"]:
        n_args = 2 if name == "markboth" else (0 if name in zero_arg else 1)
        for c in all_commands(src, name, n_args):
            spans.append((c["start"], c["end"]))
    return remove_spans(src, spans)


# ---------------------------------------------------------------------------
# bibliography
# ---------------------------------------------------------------------------

def _take_bibliography(body, preamble, paper):
    names = []
    for c in list(all_commands(body, "bibliography", 1)):
        names += [n.strip() for n in c["args"][0].split(",") if n.strip()] if c["args"] else []
    for c in list(all_commands(preamble, "addbibresource", 1)) + list(all_commands(body, "addbibresource", 1)):
        if c["args"]:
            names.append(c["args"][0].strip())
    body = re.sub(r"\\bibliographystyle\{[^{}]*\}", "", body)
    body = re.sub(r"\\bibliography\{[^{}]*\}", "", body)
    body = re.sub(r"\\printbibliography(\[[^\]]*\])?", "", body)
    body = re.sub(r"\\addbibresource\{[^{}]*\}", "", body)
    env = find_environment(body, "thebibliography")
    if env:
        paper.references = _thebibliography_items(body[env[0] : env[3]])
        body = body[: env[0]] + body[env[3] :]
    names = [n[:-4] if n.endswith(".bib") else n for n in names]
    return body, list(dict.fromkeys(names))


def _thebibliography_items(src):
    env = find_environment(src, "thebibliography")
    if env:
        src = src[env[1] : env[2]]
        src = re.sub(r"^\s*\{[^{}]*\}", "", src)  # widest label
    items = []
    for m in re.finditer(r"\\bibitem\s*(\[[^\]]*\])?\s*\{([^{}]+)\}", src):
        items.append((m.start(), m.end(), m.group(1), m.group(2)))
    refs = []
    for i, (s, e, label, key) in enumerate(items):
        end = items[i + 1][0] if i + 1 < len(items) else len(src)
        text = src[e:end].strip()
        text = re.sub(r"\\newblock\s*", "", text)
        ref = {"key": key.strip(), "text": re.sub(r"\s+", " ", text)}
        if label:
            ref["label"] = label[1:-1]
        refs.append(ref)
    return refs


# ---------------------------------------------------------------------------
# preamble
# ---------------------------------------------------------------------------

def _consume_definition(src, start, name):
    """Return end index of a macro definition starting at src[start] (the backslash)."""
    pos = start + 1 + len(name)
    n = len(src)

    def skip_ws(p):
        while p < n and src[p] in " \t\n":
            p += 1
        return p

    def read_cs_or_group(p):
        p = skip_ws(p)
        if p < n and src[p] == "{":
            _, p2 = read_group(src, p)
            return p2
        if p < n and src[p] == "\\":
            m = re.match(r"\\([A-Za-z@]+|.)", src[p:])
            return p + m.end()
        return p

    if pos < n and src[pos] == "*":
        pos += 1
    if name in ("def", "gdef"):
        pos = read_cs_or_group(pos)
        brace = src.find("{", pos)
        if brace < 0:
            return pos
        _, end = read_group(src, brace)
        return end
    if name == "let":
        m = re.match(r"\s*\\[A-Za-z@]+\s*=?\s*(\\[A-Za-z@]+|.)", src[pos:])
        return pos + (m.end() if m else 0)
    mandatory = {
        "newcommand": 2, "providecommand": 2, "renewcommand": 2, "DeclareRobustCommand": 2,
        "DeclareMathOperator": 2, "newenvironment": 3, "newtheorem": 2, "newcolumntype": 2,
        "definecolor": 3, "graphicspath": 1, "theoremstyle": 1, "DeclareMathAlphabet": 5,
        "DeclarePairedDelimiter": 3, "newcounter": 1, "newlength": 1, "newif": 1, "SetKwInOut": 2,
        "SetKwInput": 2, "SetKw": 2, "SetKwFunction": 2, "algnewcommand": 2, "crefname": 3, "Crefname": 3,
        "tikzset": 1, "pgfplotsset": 1, "sisetup": 1, "lstset": 1, "lstdefinestyle": 2, "captionsetup": 1,
    }.get(name, 1)
    got = 0
    while got < mandatory:
        p = skip_ws(pos)
        if p < n and src[p] == "[":
            _, pos = read_group(src, p, "[", "]")
            continue
        if got == 0 and name in ("newcommand", "providecommand", "renewcommand", "DeclareRobustCommand",
                                 "DeclareMathOperator", "newif", "newlength", "algnewcommand"):
            pos = read_cs_or_group(p)
            got += 1
            continue
        if p < n and src[p] == "{":
            _, pos = read_group(src, p)
            got += 1
            continue
        break
    # trailing optional args (e.g. \newtheorem{thm}{Theorem}[section])
    p = skip_ws(pos)
    if name == "newtheorem" and p < n and src[p] == "[":
        _, pos = read_group(src, p, "[", "]")
    return pos


def _extra_preamble(preamble, paper):
    lines = []
    skipped_pkgs = []
    for m in re.finditer(r"\\usepackage\s*(\[[^\]]*\])?\s*\{([^{}]+)\}", preamble):
        opts = m.group(1) or ""
        for pkg in [p.strip() for p in m.group(2).split(",") if p.strip()]:
            if pkg in SAFE_PACKAGES:
                lines.append(f"\\jfusepackage{opts}{{{pkg}}}")
            elif pkg not in TEMPLATE_PACKAGES:
                skipped_pkgs.append(pkg)
                lines.append(f"% \\usepackage{opts}{{{pkg}}}  % not loaded automatically; uncomment if needed")
    defs = []
    for name in MACRO_COMMANDS:
        for m in re.finditer(r"\\" + re.escape(name) + r"(?![A-Za-z@])", preamble):
            end = _consume_definition(preamble, m.start(), name)
            defs.append((m.start(), end, name))
    defs.sort()
    last = -1
    renewed = []
    for s, e, name in defs:
        if s < last:
            continue
        text = preamble[s:e].strip()
        last = e
        if name == "renewcommand":
            renewed.append(text)
            lines.append("% " + text.replace("\n", " ") + "  % author's \\renewcommand (disabled)")
            continue
        if name == "newcommand":
            text = re.sub(r"^\\newcommand", r"\\providecommand", text)
        elif name in ("DeclareMathOperator", "newtheorem", "newenvironment", "newcounter", "newlength", "newif"):
            target = re.search(r"^\\" + name + r"\*?\s*\{?\\?([A-Za-z@]+)", text)
            if target:
                text = f"\\jfifundefined{{{target.group(1)}}}{{{text}}}"
        lines.append(text)
    if skipped_pkgs:
        paper.warn("Packages not loaded from the manuscript (check if the body needs them): " + ", ".join(sorted(set(skipped_pkgs))))
    if renewed:
        paper.warn(f"{len(renewed)} \\renewcommand line(s) from the manuscript were disabled to protect the journal layout.")
    return "\n".join(lines)

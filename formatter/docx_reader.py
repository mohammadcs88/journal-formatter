"""Read a Word manuscript (.docx) into a Paper.

pandoc parses the file into its AST; this module then works out which blocks
are the title, author lines, affiliations, abstract, keywords, body, back
matter and references, using the patterns authors actually use (bold numbered
headings, superscript affiliation markers, "Figure 1." captions typed as text,
"(1)" equation numbers, [n] citations). Each part is converted to LaTeX in a
single pandoc call and then post-processed.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess

from . import pandoc as pd
from .latex_utils import latex_escape
from .latex_post import postprocess_body
from .model import Author, Paper, find_back_matter_kind

ARTICLE_TYPE_RE = re.compile(
    r"^(original\s+)?(research|review|original|short|case|technical|systematic\s+review|survey|letter|editorial)"
    r"(\s+(article|paper|communication|report|note|study))?$",
    re.I,
)
ABSTRACT_RE = r"abstract|summary"
KEYWORDS_RE = r"key\s*-?\s*words?|index\s+terms|key\s+terms"
REFERENCES_RE = re.compile(
    r"^(\d+\.?\s*)?(references?|bibliography|literature\s+cited|reference\s+list|works\s+cited|references\s+and\s+notes|sources)$",
    re.I,
)
APPENDIX_RE = re.compile(r"^(appendix|appendices|supplementary)", re.I)
EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+")
ORCID_RE = re.compile(r"\b(\d{4}-\d{4}-\d{4}-\d{3}[\dXx])\b")
INSTITUTION_RE = re.compile(
    r"\b(universit\w*|univ\.|department|dept\.?|college|faculty|institut\w*|school|laborator\w*|lab\b|"
    r"cent(er|re)|ministry|hospital|academy|polytechnic|company|corporation|corp\.|inc\.|ltd|llc|gmbh|"
    r"directorate|agency|division|council|foundation|campus|research|technolog\w*)\b",
    re.I,
)
HEADING_NUM_RE = re.compile(r"^\s*((?:\d+\.)*\d+)\.?\s+(\S.*)$")
ROMAN_NUM_RE = re.compile(r"^\s*([IVXL]+)\.\s+(\S.*)$")
LETTER_NUM_RE = re.compile(r"^\s*([A-H]\.|\d+\))\s+([A-Z]\S*(\s+\S+){0,14})$")  # IEEE "A. Data", "1) Setup"
KNOWN_SECTIONS = re.compile(
    r"^(introduction|background|related\s+works?|literature\s+review|preliminaries|methodology|methods?|"
    r"materials\s+and\s+methods|proposed\s+(method|model|approach|system|framework)|system\s+model|"
    r"problem\s+(statement|formulation)|experiments?|experimental\s+(setup|results)|results?|discussion|"
    r"results\s+and\s+discussions?|evaluation|performance\s+evaluation|case\s+study|conclusions?|"
    r"conclusions?\s+and\s+future\s+works?|future\s+works?|limitations|abbreviations|nomenclature|appendix.*)$",
    re.I,
)
FIG_CAPTION_RE = re.compile(r"^\s*(figure|fig\.?)\s*(\d+)\s*[.:\-\u2013\u2014|]?\s*", re.I)
TAB_CAPTION_RE = re.compile(r"^\s*(table)\s*(\d+|[IVXL]+)\s*[.:\-\u2013\u2014|]?\s*", re.I)
EQ_NUM_RE = re.compile(r"^\s*\((\d+[a-z]?)\)\s*$")
CORRESPONDING_RE = re.compile(r"correspond|^\s*\*|^\s*\u2709|e-?mail", re.I)
CONVERTIBLE_IMAGES = {".emf", ".wmf", ".tif", ".tiff", ".bmp", ".gif", ".svg", ".webp", ".jfif"}


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def read_docx(path: str, asset_dir: str) -> Paper:
    os.makedirs(asset_dir, exist_ok=True)
    ast = pd.docx_to_ast(path, asset_dir)
    api = ast["pandoc-api-version"]
    blocks = _flatten(ast["blocks"])
    meta = ast.get("meta", {})
    paper = Paper(source_type="docx", source_name=os.path.basename(path))

    _convert_images(blocks, asset_dir, paper)

    # ---- locate the main parts --------------------------------------------
    texts = [pd.stringify(b).strip() for b in blocks]
    idx_abs = _find(blocks, texts, lambda b, t: _starts_with_label(t, ABSTRACT_RE) and _is_textual(b), limit=40)
    idx_kw = _find(blocks, texts, lambda b, t: _starts_with_label(t, KEYWORDS_RE) and _is_textual(b), limit=60)
    idx_refs = None
    for i in range(len(blocks) - 1, -1, -1):
        h = _heading_info(blocks[i])
        if h and REFERENCES_RE.match(h[1]):
            idx_refs = i
            break
        if not h and REFERENCES_RE.match(texts[i]) and len(texts[i]) < 40:
            idx_refs = i
            break

    after_front = max([i for i in (idx_abs, idx_kw) if i is not None], default=-1)
    idx_body = None
    for i in range(after_front + 1, len(blocks) if idx_refs is None else idx_refs):
        if _heading_info(blocks[i]):
            idx_body = i
            break
    if idx_body is None:
        idx_body = after_front + 1 if after_front >= 0 else 0

    front_end = min(i for i in (idx_abs, idx_kw, idx_body) if i is not None)
    front = blocks[:front_end]

    # ---- front matter ----------------------------------------------------
    title_inl = _meta_inlines(meta.get("title"))
    rest = front
    if not title_inl:
        title_inl, rest, art_type = _pick_title(front)
        paper.article_type = art_type
    else:
        title_inl = pd.unwrap_strong(title_inl)
    if not title_inl:
        paper.warn("Could not find the title. Please type it in.")

    _parse_people(rest, paper, meta)

    # ---- abstract & keywords --------------------------------------------
    abstract_blocks = []
    if meta.get("abstract"):
        abstract_blocks = _meta_blocks(meta["abstract"])
    elif idx_abs is not None:
        first = blocks[idx_abs]
        inl, _ = pd.strip_label(_inlines_of(first), ABSTRACT_RE)
        if inl:
            abstract_blocks.append(pd.para(inl))
        stop = [i for i in (idx_kw, idx_body, idx_refs) if i is not None and i > idx_abs]
        stop_at = min(stop) if stop else len(blocks)
        for b in blocks[idx_abs + 1 : stop_at]:
            if _heading_info(b):
                break
            abstract_blocks.append(b)
    else:
        paper.warn("No abstract found. Please paste it in.")

    if idx_kw is not None:
        inl, _ = pd.strip_label(_inlines_of(blocks[idx_kw]), KEYWORDS_RE)
        kw_text = pd.stringify(inl).strip().rstrip(".")
        sep = ";" if ";" in kw_text else ("\u2022" if "\u2022" in kw_text else ("\u00b7" if "\u00b7" in kw_text else ","))
        paper.keywords = [k.strip(" .") for k in kw_text.split(sep) if k.strip(" .")]
    else:
        paper.warn("No keywords found.")

    # blocks between abstract/keywords and the first heading that are neither
    gap_start = max([i for i in (idx_abs, idx_kw) if i is not None], default=front_end - 1) + 1
    if idx_abs is not None and (idx_kw is None or idx_kw < idx_abs):
        gap_start = idx_body  # abstract paragraphs already consumed up to the body
    gap = [b for b in blocks[gap_start:idx_body] if pd.stringify(b).strip()]

    # ---- body / back matter / references --------------------------------
    body_end = idx_refs if idx_refs is not None else len(blocks)
    body_blocks = gap + blocks[idx_body:body_end]
    ref_blocks, tail = [], []
    if idx_refs is not None:
        after = blocks[idx_refs + 1 :]
        for j, b in enumerate(after):
            h = _heading_info(b)
            if h and (APPENDIX_RE.match(h[1]) or j > 0 and b.get("t") == "Header"):
                tail = after[j:]
                break
            ref_blocks.append(b)
    else:
        paper.warn("No References section found.")
    body_blocks += tail

    body_blocks, back = _split_back_matter(body_blocks)
    body_blocks = _normalise_headings(body_blocks)
    body_blocks = _number_equations(body_blocks)
    body_blocks, figures = _collect_figures(body_blocks, paper)
    body_blocks, table_ids = _caption_tables(body_blocks, paper)
    _strip_image_sizes(body_blocks)
    for item in back:
        _strip_image_sizes(item["blocks"])

    refs = _split_references(ref_blocks, paper)

    # ---- one pandoc call for every fragment ------------------------------
    segments = [[pd.plain(title_inl)], abstract_blocks, body_blocks]
    segments += [item["blocks"] for item in back]
    segments += [[pd.plain(a)] for a in paper._aff_inlines]
    segments += [[pd.plain(f["caption"])] for f in figures]
    segments += [[pd.plain(r)] for r in refs]
    latex = pd.blocks_to_latex_segments(segments, api)

    it = iter(latex)
    paper.title = _clean_inline_latex(next(it))
    paper.abstract = next(it)
    body = next(it)
    for item in back:
        paper.back_matter.append({"key": item["key"], "title": item["title"], "content": next(it)})
    paper.affiliations = [_clean_inline_latex(next(it)) for _ in paper._aff_inlines]
    for f in figures:
        f["caption_latex"] = _clean_inline_latex(next(it))
    ref_latex = [_clean_inline_latex(next(it)) for _ in refs]
    paper.references = [{"key": f"ref{i + 1}", "text": t} for i, t in enumerate(ref_latex)]
    del paper._aff_inlines

    paper.body = postprocess_body(
        body,
        figures=figures,
        table_ids=table_ids,
        n_refs=len(paper.references) if paper.references_numbered else 0,
    )
    for item in paper.back_matter:
        item["content"] = postprocess_body(item["content"], figures=[], table_ids=set(),
                                           n_refs=len(paper.references) if paper.references_numbered else 0)
    if not paper.title:
        paper.warn("Title is empty.")
    return paper


# ---------------------------------------------------------------------------
# helpers: block structure
# ---------------------------------------------------------------------------

def _flatten(blocks):
    out = []
    for b in blocks:
        if b.get("t") == "Div":
            out.extend(_flatten(b["c"][1]))
        else:
            out.append(b)
    return out


def _inlines_of(b):
    t = b.get("t")
    if t in ("Para", "Plain"):
        return b["c"]
    if t == "Header":
        return b["c"][2]
    return []


def _is_textual(b):
    return b.get("t") in ("Para", "Plain", "Header")


def _find(blocks, texts, pred, limit=None):
    rng = range(len(blocks)) if limit is None else range(min(limit, len(blocks)))
    for i in rng:
        if pred(blocks[i], texts[i]):
            return i
    return None


def _starts_with_label(text, label_re):
    return re.match(r"\s*(" + label_re + r")\s*([:.\-\u2013\u2014]|$|\s)", text, flags=re.I) is not None


def _meta_inlines(m):
    if not m:
        return []
    if m.get("t") == "MetaInlines":
        return m["c"]
    if m.get("t") == "MetaBlocks":
        out = []
        for b in m["c"]:
            out.extend(_inlines_of(b))
        return out
    return []


def _meta_blocks(m):
    if m.get("t") == "MetaBlocks":
        return m["c"]
    if m.get("t") == "MetaInlines":
        return [pd.para(m["c"])]
    return []


def _heading_info(b):
    """Return (level or None, text without numbering, numbering) if b is a heading."""
    t = b.get("t")
    if t == "Header":
        text = pd.stringify(b["c"][2]).strip()
        num, rest = _split_number(text)
        return (b["c"][0], rest, num)
    if t not in ("Para", "Plain"):
        return None
    inl = pd.trim_inlines(b["c"])
    if not inl:
        return None
    text = pd.stringify(inl).strip()
    if not text or len(text) > 150 or "\n" in text:
        return None
    if TAB_CAPTION_RE.match(text) or FIG_CAPTION_RE.match(text):
        return None
    all_bold = len(inl) == 1 and inl[0].get("t") == "Strong"
    if not all_bold:
        # bold numbering + bold text split in several Strong runs
        all_bold = all(i.get("t") in ("Strong", "Space") for i in inl) and any(i.get("t") == "Strong" for i in inl)
    num, rest = _split_number(text)
    words = rest.split()
    if all_bold:
        if text.endswith((".", ":")) and not num and not KNOWN_SECTIONS.match(rest.rstrip(".:")) \
                and not find_back_matter_kind(rest) and not REFERENCES_RE.match(rest.rstrip(".:")):
            return None
        if len(words) > 20:
            return None
        return (None, rest.rstrip(":").strip(), num)
    # Plain (not bold) numbered lines like "1. Introduction" or upper-case lines
    if num and len(words) <= 12 and not text.endswith(".") and rest[:1].isupper() and not EQ_NUM_RE.match(text):
        return (None, rest, num)
    if KNOWN_SECTIONS.match(text) or REFERENCES_RE.match(text) or find_back_matter_kind(text):
        return (None, text, "")
    if text.isupper() and 1 <= len(words) <= 8 and len(text) > 3:
        return (None, text.title(), "")
    return None


def _split_number(text):
    m = LETTER_NUM_RE.match(text)
    if m:
        return m.group(1), m.group(2).strip()
    m = HEADING_NUM_RE.match(text)
    if m and not re.match(r"^\d+(\.\d+)?\s*(%|mm|cm|kg|ms|s\b)", text):
        return m.group(1), m.group(2).strip()
    m = ROMAN_NUM_RE.match(text)
    if m:
        return m.group(1), m.group(2).strip()
    return "", text


# ---------------------------------------------------------------------------
# helpers: front matter
# ---------------------------------------------------------------------------

def _pick_title(front):
    art_type = ""
    for i, b in enumerate(front):
        if b.get("t") not in ("Para", "Plain", "Header"):
            continue
        text = pd.stringify(b).strip()
        if not text:
            continue
        if ARTICLE_TYPE_RE.match(text.strip(" :")):
            art_type = text.strip(" :")
            continue
        if EMAIL_RE.search(text) or re.match(r"^(received|accepted|published|doi|vol)", text, re.I):
            continue
        if len(text.split()) < 2:
            continue
        inl = pd.unwrap_strong(_inlines_of(b))
        # drop line breaks inside titles
        inl = [{"t": "Space"} if i.get("t") in ("LineBreak", "SoftBreak") else i for i in inl]
        return inl, front[i + 1 :], art_type
    return [], front, art_type


def _tokens(inlines):
    """Flatten inlines to [(kind, text)] with kind in text|sup|orcid."""
    out = []
    for il in inlines:
        t = il.get("t")
        if t == "Str":
            out.append(("text", il["c"]))
        elif t in ("Space", "SoftBreak", "LineBreak"):
            out.append(("text", " "))
        elif t == "Superscript":
            out.append(("sup", pd.stringify(il["c"])))
        elif t in ("Strong", "Emph", "Underline", "SmallCaps"):
            out.extend(_tokens(il["c"]))
        elif t == "Span":
            out.extend(_tokens(il["c"][1]))
        elif t == "Link":
            url = il["c"][2][0]
            m = ORCID_RE.search(url) or ORCID_RE.search(pd.stringify(il["c"][1]))
            if m:
                out.append(("orcid", m.group(1)))
            else:
                out.extend(_tokens(il["c"][1]))
        elif t == "Math":
            s = il["c"][1].strip()
            if s.startswith("^"):
                out.append(("sup", re.sub(r"[\^{}\\\s]|ast", lambda m: "*" if m.group(0) == "ast" else "", s)))
        elif t == "Image":
            continue  # ORCID icons
        elif t == "Note":
            continue
    return out


_NAME_SPLIT = re.compile(r"\s*(?:,|;|\s+and\s+|\s*&\s*)\s*")


def _parse_author_line(inlines):
    toks = _tokens(inlines)
    has_sup = any(k == "sup" for k, _ in toks)
    authors = []
    cur = ""

    def close(name, markers=None, orcid=None):
        name = re.sub(r"\s+", " ", name).strip(" ,;")
        name = re.sub(r"^(and|&)\s+", "", name)
        if not name:
            if authors and (markers or orcid):
                if markers:
                    authors[-1]["markers"] += _markers(markers)
                if orcid:
                    authors[-1]["orcid"] = orcid
            return
        if not has_sup:
            m = re.match(r"^(.*?[A-Za-z.\)])\s*((?:\d+|[a-z])(?:\s*,\s*(?:\d+|[a-z]))*\s*[*\u2020\u2021]*|[*\u2020\u2021]+)$", name)
            if m and markers is None and re.search(r"[\d*\u2020]", m.group(2)):
                name, markers = m.group(1).strip(), m.group(2)
        authors.append({"name": name, "markers": _markers(markers or ""), "orcid": orcid or ""})

    for kind, s in toks:
        if kind == "text":
            parts = _NAME_SPLIT.split(s)
            cur += parts[0]
            for p in parts[1:]:
                close(cur)
                cur = p
        elif kind == "sup":
            close(cur, markers=s)
            cur = ""
        elif kind == "orcid":
            close(cur, orcid=s)
            cur = ""
    close(cur)
    return authors


def _markers(s):
    s = s.replace(" ", "")
    out = []
    for part in re.split(r"[,;]", s):
        if not part:
            continue
        # "1*" -> "1", "*"
        m = re.match(r"^([0-9]+|[a-z])?([*\u2020\u2021\u00a7#\u2709]*)$", part)
        if m:
            if m.group(1):
                out.append(m.group(1))
            out.extend(list(m.group(2)))
        else:
            out.append(part)
    return out


def _looks_like_affiliation(line_inl, text):
    first = pd.trim_inlines(line_inl)[:1]
    starts_sup = bool(first) and first[0].get("t") == "Superscript"
    if starts_sup or re.match(r"^\s*(\d{1,2}|[a-z])[\s.)]\s*\S", text):
        return True
    return bool(INSTITUTION_RE.search(text)) and not EMAIL_RE.search(text.split(",")[0] if "," in text else "")


def _parse_people(front, paper, meta):
    lines = []
    for b in front:
        if b.get("t") in ("Para", "Plain", "Header"):
            lines.extend(pd.split_lines(_inlines_of(b)))
        elif b.get("t") == "LineBlock":
            lines.extend(b["c"])
    raw_authors, affs, contacts = [], [], []
    seen_aff = False
    for inl in lines:
        text = pd.stringify(inl).strip()
        if not text:
            continue
        if re.match(r"^(received|revised|accepted|published|available online|doi|https?://)", text, re.I):
            continue
        if EMAIL_RE.search(text) and (CORRESPONDING_RE.search(text) or not INSTITUTION_RE.search(text)):
            contacts.append(text)
            continue
        if ORCID_RE.search(text) and "orcid" in text.lower():
            contacts.append(text)
            continue
        if _looks_like_affiliation(inl, text) and (raw_authors or seen_aff):
            seen_aff = True
            affs.append(inl)
            continue
        if not seen_aff:
            raw_authors.extend(_parse_author_line(inl))
        else:
            affs.append(inl)

    # meta authors (Word "Author" style) win if present
    if not raw_authors and meta.get("author"):
        m = meta["author"]
        items = m["c"] if m.get("t") == "MetaList" else [m]
        for it in items:
            raw_authors.extend(_parse_author_line(_meta_inlines(it)))

    # affiliations and their markers
    aff_markers, aff_inlines = [], []
    for inl in affs:
        inl = pd.trim_inlines(inl)
        marker = ""
        if inl and inl[0].get("t") == "Superscript":
            marker = pd.stringify(inl[0]["c"]).strip()
            inl = pd.trim_inlines(inl[1:])
        else:
            text = pd.stringify(inl)
            m = re.match(r"^\s*(\d{1,2}|[a-z])[\s.)]\s*", text)
            if m:
                marker = m.group(1)
                inl = pd.drop_chars(inl, m.end())
        # pull e-mails out of the affiliation line
        text = pd.stringify(inl)
        if EMAIL_RE.search(text):
            contacts.append(text)
            inl = _remove_emails(inl)
        aff_markers.append(marker)
        aff_inlines.append(pd.trim_inlines(inl))
    paper._aff_inlines = aff_inlines

    marker_to_index = {}
    for i, mk in enumerate(aff_markers):
        if mk:
            marker_to_index[mk] = i + 1
    authors = []
    for ra in raw_authors:
        idx = []
        corr = False
        for mk in ra["markers"]:
            if mk in ("*", "\u2709", "#"):
                corr = True
            elif mk in marker_to_index:
                idx.append(marker_to_index[mk])
            elif mk.isdigit() and not marker_to_index and int(mk) <= len(aff_inlines):
                idx.append(int(mk))
        authors.append(Author(name=ra["name"], affiliations=idx, orcid=ra.get("orcid", ""), corresponding=corr))
    if authors and all(not a.affiliations for a in authors):
        if len(aff_inlines) == 1:
            for a in authors:
                a.affiliations = [1]
        elif len(aff_inlines) == len(authors):
            for i, a in enumerate(authors):
                a.affiliations = [i + 1]
            paper.warn("Authors had no affiliation numbers; matched them to affiliations in order. Please check.")
        elif aff_inlines:
            paper.warn("Could not link authors to affiliations. Please set the affiliation numbers.")
    if not authors:
        paper.warn("Could not find the authors. Please add them.")
    if not aff_inlines:
        paper.warn("Could not find affiliations. Please add them.")

    _assign_contacts(authors, contacts, paper)
    paper.authors = authors


def _remove_emails(inlines):
    out = []
    for il in inlines:
        if il.get("t") == "Str" and EMAIL_RE.search(il["c"]):
            continue
        if il.get("t") == "Link" and "mailto:" in il["c"][2][0]:
            continue
        out.append(il)
    text = pd.stringify(out)
    # drop dangling "Email:" / "E-mail" labels and separators at the end
    while out and re.search(r"(e-?mail:?|;|,|\(|\))\s*$", pd.stringify(out[-1:]), re.I):
        out.pop()
        out = pd.trim_inlines(out)
    del text
    return out


def _assign_contacts(authors, contacts, paper):
    if not authors:
        return
    for line in contacts:
        for m in ORCID_RE.finditer(line):
            pass
        emails = [m.group(0).rstrip(".") for m in EMAIL_RE.finditer(line)]
        is_corr = bool(re.search(r"correspond|^\s*\*|\u2709", line, re.I))
        for e in emails:
            target = _match_email(authors, e)
            if target is None and is_corr:
                flagged = [a for a in authors if a.corresponding and not a.email]
                target = flagged[0] if flagged else None
            if target is None:
                free = [a for a in authors if not a.email]
                target = free[0] if (free and len(emails) > 1) else None
            if target is None:
                target = authors[0] if is_corr and not authors[0].email else None
            if target is not None:
                target.email = e
                if is_corr:
                    target.corresponding = True
            else:
                paper.warn(f"Found e-mail {e} but could not tell whose it is.")
    if not any(a.corresponding for a in authors):
        with_email = [a for a in authors if a.email]
        if len(with_email) == 1:
            with_email[0].corresponding = True
    if not any(a.email for a in authors):
        paper.warn("No e-mail found for the corresponding author.")


def _match_email(authors, email):
    local = re.sub(r"[^a-z]", "", email.split("@")[0].lower())
    best = None
    for a in authors:
        if a.email:
            continue
        parts = [re.sub(r"[^a-z]", "", p.lower()) for p in re.split(r"[\s\-]", a.name)]
        parts = [p for p in parts if len(p) >= 3 and p not in ("al", "el")]
        if any(p in local for p in parts):
            best = a
            break
    return best


# ---------------------------------------------------------------------------
# helpers: body
# ---------------------------------------------------------------------------

def _split_back_matter(blocks):
    body, back = [], []
    current = None
    for b in blocks:
        h = _heading_info(b)
        if h:
            kind = find_back_matter_kind(h[1])
            if kind:
                current = {"key": kind[0], "title": kind[1], "blocks": []}
                back.append(current)
                continue
            current = None
        if current is not None:
            current["blocks"].append(b)
        else:
            body.append(b)
    # inline style: "Funding: This work was ..." as one paragraph
    out = []
    for b in body:
        if b.get("t") == "Para":
            text = pd.stringify(b).strip()
            m = re.match(r"^([A-Za-z' ]{4,45}):\s+\S", text)
            if m:
                kind = find_back_matter_kind(m.group(1))
                if kind:
                    inl, _ = pd.strip_label(b["c"], re.escape(m.group(1)))
                    back.append({"key": kind[0], "title": kind[1], "blocks": [pd.para(inl)]})
                    continue
        out.append(b)
    return out, back


def _normalise_headings(blocks):
    infos = []
    for b in blocks:
        h = _heading_info(b)
        infos.append(h)
    # level: numbering depth wins, then Word heading level, else 1
    levels = []
    for b, h in zip(blocks, infos):
        if not h:
            levels.append(None)
            continue
        level, text, num = h
        if num and re.match(r"^\d+(\.\d+)*$", num):
            lv = num.count(".") + 1
        elif num and re.match(r"^[IVXL]+$", num):
            lv = 1
        elif num and re.match(r"^[A-H]\.$", num):
            lv = 2
        elif num and re.match(r"^\d+\)$", num):
            lv = 3
        elif level:
            lv = level
        else:
            lv = 1
        levels.append(lv)
    present = [l for l in levels if l]
    shift = (min(present) - 1) if present else 0
    out = []
    counter = 0
    for b, h, lv in zip(blocks, infos, levels):
        if not h:
            out.append(b)
            continue
        counter += 1
        level = max(1, min(4, lv - shift))
        text_inl = _heading_inlines(b, h)
        ident = "sec:" + re.sub(r"[^a-z0-9]+", "-", h[1].lower()).strip("-")[:40]
        out.append({"t": "Header", "c": [level, [ident or f"sec:{counter}", [], []], text_inl]})
    return out


def _heading_inlines(b, h):
    inl = pd.unwrap_strong(_inlines_of(b))
    num = h[2]
    if num:
        txt = pd.stringify(inl)
        m = re.match(r"^\s*" + re.escape(num) + r"\.?\s*", txt)
        if m:
            inl = pd.drop_chars(inl, m.end())
    inl = pd.unwrap_strong(inl)
    txt = pd.stringify(inl).strip()
    if txt.endswith(":"):
        inl = pd.drop_chars(inl, 0)
        if inl and inl[-1].get("t") == "Str" and inl[-1]["c"].endswith(":"):
            inl[-1] = {"t": "Str", "c": inl[-1]["c"][:-1]}
    if txt.isupper() and len(txt) > 3:
        small = {"and", "of", "the", "for", "in", "on", "to", "a", "an", "with", "by"}
        words = txt.split()
        titled = [w.lower() if (k and w.lower() in small) else w.capitalize() for k, w in enumerate(words)]
        inl = []
        for k, w in enumerate(titled):
            if k:
                inl.append({"t": "Space"})
            inl.append({"t": "Str", "c": w})
    return inl


def _display_math_only(b):
    if b.get("t") not in ("Para", "Plain"):
        return None, None
    inl = pd.trim_inlines(b["c"])
    maths = [i for i in inl if i.get("t") == "Math" and i["c"][0]["t"] == "DisplayMath"]
    if len(maths) != 1:
        return None, None
    rest = [i for i in inl if i is not maths[0] and not pd.is_space(i)]
    rest_text = pd.stringify(rest).strip()
    if not rest_text:
        return maths[0]["c"][1], None
    m = EQ_NUM_RE.match(rest_text)
    if m:
        return maths[0]["c"][1], m.group(1)
    return None, None


def _equation_block(math, num):
    label = f"\\label{{eq:{num}}}" if num else ""
    env = "equation" if num else "equation*"
    return pd.raw_latex_block(f"\\begin{{{env}}}\n{math.strip()}\n{label}\n\\end{{{env}}}")


def _number_equations(blocks):
    out = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        math, num = _display_math_only(b)
        if math is not None:
            if num is None and i + 1 < len(blocks):
                nxt = pd.stringify(blocks[i + 1]).strip()
                m = EQ_NUM_RE.match(nxt)
                if m and blocks[i + 1].get("t") in ("Para", "Plain"):
                    num = m.group(1)
                    i += 1
            if num is not None:
                out.append(_equation_block(math, num))
                i += 1
                continue
        if b.get("t") == "Table":
            eq = _equation_from_table(b)
            if eq:
                out.append(eq)
                i += 1
                continue
        out.append(b)
        i += 1
    return out


def _table_cells(table):
    """Yield rows (list of cell block-lists) of a pandoc Table."""
    c = table["c"]
    rows = []
    thead = c[3]
    for row in thead[1]:
        rows.append([cell[4] for cell in row[1]])
    for tbody in c[4]:
        for row in tbody[2] + tbody[3]:
            rows.append([cell[4] for cell in row[1]])
    for row in c[5][1]:
        rows.append([cell[4] for cell in row[1]])
    return rows


def _equation_from_table(table):
    rows = _table_cells(table)
    if len(rows) != 1 or not (2 <= len(rows[0]) <= 3):
        return None
    math, num = None, None
    for cell in rows[0]:
        txt = pd.stringify(cell).strip()
        for b in cell:
            if b.get("t") in ("Para", "Plain"):
                for il in b["c"]:
                    if il.get("t") == "Math":
                        math = il["c"][1]
        m = EQ_NUM_RE.match(txt)
        if m:
            num = m.group(1)
    if math and num:
        return _equation_block(math, num)
    return None


def _image_only(b):
    if b.get("t") not in ("Para", "Plain"):
        return None
    imgs = [i for i in b["c"] if i.get("t") == "Image"]
    if not imgs:
        return None
    others = [i for i in b["c"] if i.get("t") != "Image" and not pd.is_space(i)]
    if pd.stringify(others).strip():
        return None
    return imgs


def _collect_figures(blocks, paper):
    out, figures = [], []
    used = set()
    n = 0
    for i, b in enumerate(blocks):
        if i in used:
            continue
        imgs = _image_only(b)
        if b.get("t") == "Figure":
            # pandoc already built a figure (Word caption style)
            imgs = []
            for bb in b["c"][2]:
                imgs.extend([x for x in _inlines_of(bb) if x.get("t") == "Image"])
            cap_blocks = b["c"][1][1]
            cap_inl = _inlines_of(cap_blocks[0]) if cap_blocks else []
            num = None
            mm = FIG_CAPTION_RE.match(pd.stringify(cap_inl))
            if mm:
                num = mm.group(2)
                cap_inl = pd.drop_chars(cap_inl, mm.end())
            n += 1
            figures.append(_fig(n, num or str(n), imgs, cap_inl))
            out.append(pd.para([{"t": "Str", "c": f"JFFIGURE{n:04d}"}]))
            continue
        if not imgs:
            out.append(b)
            continue
        cap_inl, num = None, None
        for j in (i + 1, i - 1):
            if 0 <= j < len(blocks) and j not in used and blocks[j].get("t") in ("Para", "Plain"):
                txt = pd.stringify(blocks[j])
                m = FIG_CAPTION_RE.match(txt)
                if m and not _image_only(blocks[j]):
                    num = m.group(2)
                    cap_inl = pd.drop_chars(blocks[j]["c"], m.end())
                    used.add(j)
                    if j == i - 1 and out and out[-1] is blocks[j]:
                        out.pop()
                    break
        n += 1
        figures.append(_fig(n, num or str(n), imgs, cap_inl or []))
        out.append(pd.para([{"t": "Str", "c": f"JFFIGURE{n:04d}"}]))
        if cap_inl is None:
            paper.warn(f"Figure {n} has no caption (expected a 'Figure {n}. ...' line under it).")
    return out, figures


def _fig(n, num, imgs, cap_inl):
    return {
        "n": n,
        "label": f"fig:{num}",
        "number": num,
        "paths": [i["c"][2][0] for i in imgs],
        "caption": cap_inl,
    }


def _caption_tables(blocks, paper):
    out = []
    ids = set()
    skip = set()
    for i, b in enumerate(blocks):
        if i in skip:
            continue
        if b.get("t") != "Table":
            out.append(b)
            continue
        cap = b["c"][1]
        num, cap_inl = None, None
        existing = cap[1] if cap and len(cap) > 1 else []
        if existing:
            txt = pd.stringify(existing)
            m = TAB_CAPTION_RE.match(txt)
            if m:
                num = m.group(2)
                cap_inl = pd.drop_chars(_inlines_of(existing[0]), m.end())
        if num is None:
            for j in (i - 1, i + 1):
                if 0 <= j < len(blocks) and blocks[j].get("t") in ("Para", "Plain"):
                    m = TAB_CAPTION_RE.match(pd.stringify(blocks[j]))
                    if m:
                        num = m.group(2)
                        cap_inl = pd.drop_chars(blocks[j]["c"], m.end())
                        if j == i - 1 and out and out[-1] is blocks[j]:
                            out.pop()
                        else:
                            skip.add(j)
                        break
        if num is None:
            paper.warn("A table has no 'Table N.' caption next to it.")
        else:
            ident = f"tab:{num}"
            ids.add(ident)
            b["c"][0] = [ident, [], []]
            b["c"][1] = [None, [pd.plain(cap_inl or [])]]
        _simplify_table_widths(b)
        out.append(b)
    return out, ids


def _simplify_table_widths(table):
    """Use natural column widths for tables whose cells are all short."""
    rows = _table_cells(table)
    longest = 0
    for r in rows:
        for cell in r:
            longest = max(longest, len(pd.stringify(cell)))
    if longest <= 35:
        table["c"][2] = [[spec[0], {"t": "ColWidthDefault"}] for spec in table["c"][2]]


def _strip_image_sizes(blocks):
    def walk(x):
        if isinstance(x, dict):
            if x.get("t") == "Image":
                attr = x["c"][0]
                attr[2] = [kv for kv in attr[2] if kv[0] not in ("width", "height")]
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(blocks)


def _split_references(ref_blocks, paper):
    items = []
    for b in ref_blocks:
        t = b.get("t")
        if t == "OrderedList":
            for item in b["c"][1]:
                inl = []
                for bb in item:
                    inl.extend(_inlines_of(bb))
                if pd.stringify(inl).strip():
                    items.append(("num", inl))
        elif t == "BulletList":
            for item in b["c"]:
                inl = []
                for bb in item:
                    inl.extend(_inlines_of(bb))
                if pd.stringify(inl).strip():
                    items.append(("plain", inl))
        elif t in ("Para", "Plain"):
            for line in pd.split_lines(b["c"]):
                if pd.stringify(line).strip():
                    items.append(("plain", line))
    refs = []
    numbered = 0
    for kind, inl in items:
        text = pd.stringify(inl)
        m = re.match(r"^\s*(\[\d+\]|\d+[.)]|\(\d+\))\s*", text)
        if m:
            numbered += 1
            inl = pd.drop_chars(inl, m.end())
        elif kind == "num":
            numbered += 1
        refs.append(pd.trim_inlines(inl))
    paper.references_numbered = bool(refs) and numbered >= len(refs) * 0.6
    if refs and not paper.references_numbered:
        paper.warn("References look like author-year style; in-text citations were left as typed.")
    return refs


def _clean_inline_latex(s):
    s = s.strip()
    s = re.sub(r"\n{2,}", " ", s)
    return s


# ---------------------------------------------------------------------------
# images that LaTeX cannot include directly
# ---------------------------------------------------------------------------

def _convert_images(blocks, asset_dir, paper):
    mapping = {}

    def convert(url):
        if url in mapping:
            return mapping[url]
        src = os.path.join(asset_dir, url)
        ext = os.path.splitext(url)[1].lower()
        new = url
        if ext in CONVERTIBLE_IMAGES and os.path.exists(src):
            try:
                new = _convert_one(src, ext, asset_dir)
            except Exception as exc:  # pragma: no cover - depends on system tools
                paper.warn(f"Could not convert image {os.path.basename(url)} ({exc}).")
        mapping[url] = new
        return new

    def walk(x):
        if isinstance(x, dict):
            if x.get("t") == "Image":
                x["c"][2][0] = convert(x["c"][2][0])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(blocks)


def _convert_one(src, ext, asset_dir):
    base = os.path.splitext(src)[0]
    rel = lambda p: os.path.relpath(p, asset_dir).replace(os.sep, "/")  # noqa: E731
    if ext in (".tif", ".tiff", ".bmp", ".gif", ".webp", ".jfif"):
        from PIL import Image

        out = base + ".png"
        with Image.open(src) as im:
            im.convert("RGBA" if im.mode in ("P", "RGBA", "LA") else "RGB").save(out)
        return rel(out)
    if ext == ".svg" and shutil.which("rsvg-convert"):
        out = base + ".pdf"
        subprocess.run(["rsvg-convert", "-f", "pdf", "-o", out, src], check=True, timeout=60)
        return rel(out)
    if ext in (".emf", ".wmf", ".svg"):
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if not soffice:
            raise RuntimeError("LibreOffice is not installed")
        outdir = os.path.dirname(src)
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", outdir, src],
            check=True, timeout=120, capture_output=True,
        )
        out = base + ".pdf"
        if not os.path.exists(out):
            raise RuntimeError("conversion produced no file")
        _crop_pdf(out)
        return rel(out)
    return rel(src)


def _crop_pdf(path):
    if shutil.which("pdfcrop"):
        tmp = path + ".crop.pdf"
        r = subprocess.run(["pdfcrop", path, tmp], capture_output=True, timeout=60)
        if r.returncode == 0 and os.path.exists(tmp):
            os.replace(tmp, path)


__all__ = ["read_docx", "latex_escape"]

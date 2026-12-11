"""Thin wrapper around the pandoc command line and its JSON AST."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

PANDOC = os.environ.get("PANDOC_BIN", "pandoc")
SEP = "JFSEGMENTSEP"
_SEP_RE = re.compile(r"\s*" + SEP + r"\d{4}\s*")


class PandocError(RuntimeError):
    pass


def available() -> bool:
    return shutil.which(PANDOC) is not None


def run(args, input_text=None, cwd=None, timeout=120) -> str:
    proc = subprocess.run(
        [PANDOC, *args],
        input=input_text.encode("utf-8") if isinstance(input_text, str) else input_text,
        cwd=cwd,
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise PandocError(proc.stderr.decode("utf-8", "replace")[-2000:])
    return proc.stdout.decode("utf-8", "replace")


def docx_to_ast(docx_path: str, workdir: str) -> dict:
    """Read a .docx into pandoc's JSON AST, extracting media into workdir/media."""
    out = run(
        [os.path.abspath(docx_path), "-f", "docx", "-t", "json", "--extract-media=media"],
        cwd=workdir,
    )
    return json.loads(out)


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------

def stringify(x) -> str:
    """Plain text of an inline, block, or list of either."""
    if x is None:
        return ""
    if isinstance(x, list):
        return "".join(stringify(i) for i in x)
    if isinstance(x, str):
        return x
    t = x.get("t")
    c = x.get("c")
    if t == "Str":
        return c
    if t in ("Space", "SoftBreak"):
        return " "
    if t == "LineBreak":
        return "\n"
    if t in ("Emph", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps", "Underline", "Plain", "Para"):
        return stringify(c)
    if t == "Quoted":
        return '"' + stringify(c[1]) + '"'
    if t == "Cite":
        return stringify(c[1])
    if t == "Code":
        return c[1]
    if t == "Math":
        return c[1]
    if t == "RawInline":
        return ""
    if t in ("Link", "Image"):
        return stringify(c[1])
    if t == "Span":
        return stringify(c[1])
    if t == "Note":
        return ""
    if t == "Header":
        return stringify(c[2])
    if t in ("BulletList",):
        return "\n".join(stringify(i) for i in c)
    if t == "OrderedList":
        return "\n".join(stringify(i) for i in c[1])
    if t == "Div":
        return stringify(c[1])
    if t == "LineBlock":
        return "\n".join(stringify(l) for l in c)
    if t == "BlockQuote":
        return stringify(c)
    return ""


def is_space(i) -> bool:
    return isinstance(i, dict) and i.get("t") in ("Space", "SoftBreak", "LineBreak")


def trim_inlines(inlines: list) -> list:
    inl = list(inlines)
    while inl and is_space(inl[0]):
        inl.pop(0)
    while inl and is_space(inl[-1]):
        inl.pop()
    return inl


def drop_chars(inlines: list, n: int) -> list:
    """Remove the first n characters of text from an inline list, keeping structure."""
    out = []
    remaining = n
    for i, il in enumerate(inlines):
        if remaining <= 0:
            out.append(il)
            continue
        t = il.get("t")
        if t == "Str":
            s = il["c"]
            if len(s) <= remaining:
                remaining -= len(s)
            else:
                out.append({"t": "Str", "c": s[remaining:]})
                remaining = 0
        elif t in ("Space", "SoftBreak", "LineBreak"):
            remaining -= 1
        elif t in ("Emph", "Strong", "Underline", "SmallCaps", "Superscript", "Subscript", "Strikeout"):
            inner_len = len(stringify(il["c"]))
            if inner_len <= remaining:
                remaining -= inner_len
            else:
                out.append({"t": t, "c": drop_chars(il["c"], remaining)})
                remaining = 0
        elif t == "Span":
            inner_len = len(stringify(il["c"][1]))
            if inner_len <= remaining:
                remaining -= inner_len
            else:
                out.append({"t": t, "c": [il["c"][0], drop_chars(il["c"][1], remaining)]})
                remaining = 0
        else:
            ln = len(stringify(il))
            if ln <= remaining:
                remaining -= ln
            else:
                out.append(il)
                remaining = 0
    return trim_inlines(out)


def strip_label(inlines: list, label_regex: str):
    """If the text starts with a label (e.g. 'Abstract:'), remove it.

    Returns (new_inlines, matched_bool).
    """
    text = stringify(inlines)
    m = re.match(r"\s*(" + label_regex + r")\s*[:.\-–—]*\s*", text, flags=re.I)
    if not m:
        return inlines, False
    return drop_chars(inlines, m.end()), True


def unwrap_strong(inlines: list) -> list:
    """If the whole inline list is bold (or italic), return its content."""
    inl = trim_inlines(inlines)
    if len(inl) == 1 and inl[0].get("t") in ("Strong", "Emph"):
        return unwrap_strong(inl[0]["c"])
    return inl


def para(inlines) -> dict:
    return {"t": "Para", "c": inlines}


def plain(inlines) -> dict:
    return {"t": "Plain", "c": inlines}


def raw_latex_block(text: str) -> dict:
    return {"t": "RawBlock", "c": ["latex", text]}


def split_lines(inlines: list) -> list:
    """Split an inline list at LineBreaks into separate lines."""
    lines = [[]]
    for il in inlines:
        if il.get("t") == "LineBreak":
            lines.append([])
        else:
            lines[-1].append(il)
    return [trim_inlines(l) for l in lines if trim_inlines(l)]


# ---------------------------------------------------------------------------
# Segment conversion (one pandoc call for many fragments)
# ---------------------------------------------------------------------------

def blocks_to_latex_segments(segments, api_version) -> list:
    """Convert a list of block lists to a list of LaTeX strings in one pandoc call."""
    if not segments:
        return []
    blocks = []
    for i, seg in enumerate(segments):
        if i:
            blocks.append(para([{"t": "Str", "c": f"{SEP}{i:04d}"}]))
        blocks.extend(seg if seg else [plain([])])
    doc = {"pandoc-api-version": api_version, "meta": {}, "blocks": blocks}
    out = run(["-f", "json", "-t", "latex", "--wrap=none"], json.dumps(doc))
    parts = _SEP_RE.split(out)
    if len(parts) != len(segments):
        raise PandocError(f"segment split mismatch: {len(parts)} vs {len(segments)}")
    return [p.strip() for p in parts]


def latex_segments_to_blocks(segments, preamble: str = "") -> tuple:
    """Read a list of LaTeX fragments back into AST block lists (one pandoc call).

    Returns (list_of_block_lists, api_version).
    """
    pieces = []
    for i, seg in enumerate(segments):
        if i:
            pieces.append(f"\n\n{SEP}{i:04d}\n\n")
        pieces.append(seg or "")
    src = preamble + "\n\\begin{document}\n" + "".join(pieces) + "\n\\end{document}\n"
    out = json.loads(run(["-f", "latex+raw_tex", "-t", "json"], src))
    result = [[]]
    for b in out["blocks"]:
        txt = stringify(b).strip() if b.get("t") in ("Para", "Plain") else ""
        if re.fullmatch(SEP + r"\d{4}", txt):
            result.append([])
        else:
            result[-1].append(b)
    while len(result) < len(segments):
        result.append([])
    return result, out["pandoc-api-version"]

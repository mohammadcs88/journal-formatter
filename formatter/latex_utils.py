"""Small, dependency-free helpers for reading and writing LaTeX source."""
from __future__ import annotations

import re

_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def latex_escape(text: str) -> str:
    """Escape plain text so it can be dropped into a LaTeX document."""
    if text is None:
        return ""
    return "".join(_ESCAPES.get(ch, ch) for ch in str(text))


def strip_comments(src: str) -> str:
    """Remove % comments, keeping escaped \\% and verbatim-like environments."""
    out = []
    in_verbatim = False
    for line in src.split("\n"):
        if re.search(r"\\begin\{(verbatim|lstlisting|minted|comment)\*?\}", line):
            in_verbatim = True
        if in_verbatim:
            out.append(line)
            if re.search(r"\\end\{(verbatim|lstlisting|minted|comment)\*?\}", line):
                in_verbatim = False
            continue
        # find first % that is not escaped by an odd number of backslashes
        i = 0
        cut = None
        while i < len(line):
            if line[i] == "%":
                j = i - 1
                n = 0
                while j >= 0 and line[j] == "\\":
                    n += 1
                    j -= 1
                if n % 2 == 0:
                    cut = i
                    break
            i += 1
        if cut is None:
            out.append(line)
        else:
            stripped = line[:cut]
            # a line that was only a comment disappears entirely (no blank line)
            if stripped.strip() == "" and line.strip().startswith("%"):
                continue
            out.append(stripped)
    return "\n".join(out)


def read_group(src: str, pos: int, open_ch: str = "{", close_ch: str = "}"):
    """Read a balanced group starting at src[pos] == open_ch.

    Returns (content, end_pos) where end_pos is the index after the closing
    character, or (None, pos) if there is no group at pos.
    """
    n = len(src)
    while pos < n and src[pos] in " \t\n":
        pos += 1
    if pos >= n or src[pos] != open_ch:
        return None, pos
    depth = 0
    i = pos
    while i < n:
        ch = src[i]
        if ch == "\\":
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return src[pos + 1 : i], i + 1
        i += 1
    return None, pos


def find_command(src: str, name: str, start: int = 0, star: bool = True):
    """Find the next \\name (optionally \\name*) not followed by letters.

    Returns (match_start, after_name_pos, starred) or None.
    """
    pattern = re.compile(r"\\" + re.escape(name) + (r"(\*?)" if star else r"()") + r"(?![A-Za-z@])")
    m = pattern.search(src, start)
    if not m:
        return None
    return m.start(), m.end(), bool(m.group(1))


def parse_command(src: str, name: str, start: int = 0, n_mandatory: int = 1):
    """Parse \\name[opt]{arg}... Returns dict or None.

    dict keys: start, end, optional (str|None), args (list[str]), starred.
    """
    found = find_command(src, name, start)
    if not found:
        return None
    s, pos, starred = found
    optional, pos2 = read_group(src, pos, "[", "]")
    if optional is not None:
        pos = pos2
    args = []
    for _ in range(n_mandatory):
        arg, pos2 = read_group(src, pos)
        if arg is None:
            break
        args.append(arg)
        pos = pos2
    return {"start": s, "end": pos, "optional": optional, "args": args, "starred": starred}


def all_commands(src: str, name: str, n_mandatory: int = 1):
    """Yield every parsed occurrence of \\name in src."""
    pos = 0
    while True:
        cmd = parse_command(src, name, pos, n_mandatory)
        if not cmd:
            return
        yield cmd
        pos = max(cmd["end"], cmd["start"] + 1)


def find_environment(src: str, env: str, start: int = 0):
    """Find \\begin{env}...\\end{env}. Returns (start, content_start, content_end, end) or None."""
    b = re.compile(r"\\begin\{" + re.escape(env) + r"\}")
    m = b.search(src, start)
    if not m:
        return None
    depth = 1
    pos = m.end()
    tok = re.compile(r"\\(begin|end)\{" + re.escape(env) + r"\}")
    while True:
        t = tok.search(src, pos)
        if not t:
            return None
        if t.group(1) == "begin":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return m.start(), m.end(), t.start(), t.end()
        pos = t.end()


def remove_spans(src: str, spans) -> str:
    """Remove a list of (start, end) spans from src."""
    spans = sorted(spans)
    out = []
    last = 0
    for s, e in spans:
        if s < last:
            continue
        out.append(src[last:s])
        last = e
    out.append(src[last:])
    return "".join(out)


def latex_to_plain(s: str) -> str:
    """Very rough LaTeX -> plain text (for names, keywords, previews)."""
    if not s:
        return ""
    s = re.sub(r"\\(thanks|footnote|footnotemark|inst|IEEEauthorrefmark|orcidlink|orcid|email|ead)\*?(\[[^\]]*\])?(\{([^{}]|\{[^{}]*\})*\})?", "", s)
    s = re.sub(r"\\textsuperscript\{[^{}]*\}", "", s)
    s = re.sub(r"\$\^\{?[^$]*\}?\$", "", s)
    s = s.replace("~", " ").replace(r"\\", " ").replace(r"\,", " ")
    s = re.sub(r"\\(textbf|textit|emph|textrm|textsc|mbox|text|fnm|sur|orgdiv|orgname|orgaddress|street|city|postcode|state|country|spfx|sfx|tnoteref|corref|fnref)\s*\{", "{", s)
    s = re.sub(r"\\['`^\"~=.uvHcdbtr]\{?(\w)\}?", r"\1", s)  # accents -> base letter
    s = re.sub(r"\\[A-Za-z@]+\*?", "", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s)
    return s.strip(" ,;")

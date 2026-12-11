"""Turn a journal's sample .tex into a starter main.tex.j2.

Used when a template ZIP is uploaded without main.tex.j2 and is not a known
family. It replaces the title, author block, abstract, keywords, body and
bibliography with placeholders. The result is a starting point: an admin
should check it in the template editor and run a test paper through it.
"""
from __future__ import annotations

import re

from .latex_utils import all_commands, find_environment, parse_command

AUTH_AUTHBLK = r"""%% CHECK: author block generated automatically (authblk style)
((* for a in authors *))
\author[((( a.aff_labels )))]{((( a.name )))((* if a.corresponding *))\thanks{Corresponding author: ((( a.email )))}((* endif *))}
((* endfor *))
((* for f in affiliations *))
\affil[((( f.index )))]{((( f.text )))}
((* endfor *))
"""
AUTH_ELSARTICLE = r"""%% CHECK: author block generated automatically (elsarticle style)
((* for a in authors *))
\author[((( a.aff_labels )))]{((( a.name )))((* if a.corresponding *))\corref{cor1}((* endif *))}
((* if a.email *))\ead{((( a.email )))}((* endif *))
((* endfor *))
\cortext[cor1]{Corresponding author}
((* for f in affiliations *))
\address[((( f.index )))]{((( f.text )))}
((* endfor *))
"""
AUTH_LNCS = r"""%% CHECK: author block generated automatically (LNCS style)
\author{((* for a in authors *))((( a.name )))\inst{((( a.aff_labels )))}((* if not a.is_last *)) \and ((* endif *))((* endfor *))}
\institute{((* for f in affiliations *))((( f.text )))((* if not loop.last *)) \and ((* endif *))((* endfor *))}
"""
AUTH_PLAIN = r"""%% CHECK: author block generated automatically
\author{((* for a in authors *))((( a.name )))\textsuperscript{((( a.markers )))}((* if not a.is_last *)), ((* endif *))((* endfor *))\\[4pt]
{\small\itshape ((* for f in affiliations *))\textsuperscript{((( f.index )))}((( f.text )))((* if not loop.last *))\\ ((* endif *))((* endfor *))}\\[2pt]
{\small *Corresponding author: ((* for c in corresponding_authors *))((( c.email )))((* if not loop.last *)), ((* endif *))((* endfor *))}}
"""


def make_starter(src: str):
    notes = []
    spans = []  # (start, end, replacement)

    # title
    t = parse_command(src, "title", 0, 1)
    if t and t["args"]:
        rep = "\\title" + ("[((( short_title )))]" if t["optional"] is not None else "") + "{((( title )))}"
        spans.append((t["start"], t["end"], rep))
    else:
        notes.append("No \\title found: add ((( title ))) where the title goes.")

    # author block
    names = ("author", "affil", "affiliation", "address", "institute", "email", "ead", "cortext", "corres", "orcid")
    found = []
    for n in names:
        for c in all_commands(src, n, 1):
            found.append(c)
    if found:
        s = min(c["start"] for c in found)
        e = max(c["end"] for c in found)
        block = src[s:e]
        if "\\affil" in block:
            rep = AUTH_AUTHBLK
        elif "\\address" in block or "\\affiliation" in block:
            rep = AUTH_ELSARTICLE
        elif "\\institute" in block:
            rep = AUTH_LNCS
        else:
            rep = AUTH_PLAIN
        spans.append((s, e, rep))
        notes.append("Author block replaced by a generated loop: compare it with the journal's sample.")
    else:
        notes.append("No \\author found: add an author loop (see docs/ADDING_A_TEMPLATE.md).")

    # abstract
    env = find_environment(src, "abstract")
    if env:
        spans.append((env[1], env[2], "\n((( abstract )))\n"))
    else:
        c = parse_command(src, "abstract", 0, 1)
        if c and c["args"]:
            spans.append((c["start"], c["end"], "\\abstract{((( abstract )))}"))
        else:
            notes.append("No abstract found: add ((( abstract ))).")

    # keywords
    kw_done = False
    for name, sep in (("keyword", " \\sep "), ("keywords", ", "), ("IEEEkeywords", ", ")):
        env = find_environment(src, name)
        if env:
            spans.append((env[1], env[2], "\n((( keywords|join('" + sep.replace("\\", "\\\\") + "') )))\n"))
            kw_done = True
            break
    if not kw_done:
        c = parse_command(src, "keywords", 0, 1)
        if c and c["args"]:
            spans.append((c["start"], c["end"], "\\keywords{((( keywords|join(', ') )))}"))
            kw_done = True
    if not kw_done:
        m = re.search(r"(Key\s*words|Keywords|Index Terms)\s*[:\u2014-]?\s*\}?\s*[:\u2014-]?\s*([^\n]*)", src)
        if m:
            spans.append((m.start(2), m.end(2), "((( keywords|join('; ') )))"))
            kw_done = True
    if not kw_done:
        notes.append("No keywords found: add ((( keywords|join('; ') ))).")

    # body: from the first \section after the front matter up to the bibliography / \end{document}
    begin_doc = src.find("\\begin{document}")
    front_end = max([e for (_, e, _) in spans] + [begin_doc])
    sec = re.compile(r"\\section\*?\s*\{").search(src, front_end)
    end_doc = src.rfind("\\end{document}")
    bib = re.compile(r"\\bibliographystyle|\\bibliography\{|\\begin\{thebibliography\}|\\printbibliography").search(src, front_end)
    if sec:
        body_end = bib.start() if bib else end_doc
        spans.append((sec.start(), body_end, "((( body )))\n\n((( back_matter_latex )))\n\n"))
        if bib:
            spans.append((bib.start(), end_doc, "((( bibliography )))\n\n"))
        else:
            spans[-1] = (sec.start(), end_doc, "((( body )))\n\n((( back_matter_latex )))\n\n((( bibliography )))\n\n")
    else:
        notes.append("Could not find where the body starts: put ((( body ))) and ((( bibliography ))) in place.")

    # preamble extras just before \begin{document}
    if begin_doc >= 0:
        spans.append((begin_doc, begin_doc, "((( preamble_extras )))\n"))

    out = []
    last = 0
    for s, e, rep in sorted(spans, key=lambda x: (x[0], x[1])):
        if s < last:
            continue
        out.append(src[last:s])
        out.append(rep)
        last = e
    out.append(src[last:])
    j2 = "((= Starter generated automatically from the journal's sample .tex. Review the CHECK notes. =))\n" + "".join(out)
    # literal Jinja-like sequences in the original would confuse the renderer
    return j2, notes

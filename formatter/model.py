"""The paper model shared by the readers, the review form and the renderers.

Every text field holds a LaTeX fragment (title, abstract, affiliations, body,
references), except author names, emails, ORCIDs and keywords, which are plain
text and get escaped when rendered.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Optional

# Back-matter sections recognised in manuscripts, in the order journals print them.
BACK_MATTER_KINDS = [
    ("author_contributions", "Author Contributions", r"author'?s?'?\s+contributions?|credit\s+authorship|contributions?\s+of\s+authors"),
    ("funding", "Funding", r"funding|financial\s+support|funding\s+(statement|information|sources?)"),
    ("acknowledgments", "Acknowledgments", r"acknowledge?ments?"),
    ("conflicts", "Conflicts of Interest", r"conflicts?\s+of\s+interests?|competing\s+interests?|declaration\s+of\s+competing\s+interests?|disclosure\s+statement|conflict\s+of\s+interest\s+statement"),
    ("data_availability", "Data Availability", r"data\s+availability(\s+statement)?|availability\s+of\s+data(\s+and\s+materials?)?|data\s+access(ibility)?\s+statement"),
    ("ethics", "Ethical Approval", r"ethic(s|al)\s+(approval|statement|declarations?)|institutional\s+review\s+board\s+statement|informed\s+consent(\s+statement)?"),
]


@dataclass
class Author:
    name: str
    affiliations: list = field(default_factory=list)  # 1-based indexes into Paper.affiliations
    email: str = ""
    orcid: str = ""
    corresponding: bool = False


@dataclass
class Paper:
    source_type: str = ""            # "docx" or "latex"
    source_name: str = ""
    title: str = ""
    short_title: str = ""
    authors: list = field(default_factory=list)        # list[Author]
    affiliations: list = field(default_factory=list)   # list[str] (LaTeX)
    abstract: str = ""
    keywords: list = field(default_factory=list)       # list[str] (plain)
    body: str = ""
    back_matter: list = field(default_factory=list)    # list[{"key","title","content"}]
    references: list = field(default_factory=list)     # list[{"key","text"}] (LaTeX)
    references_numbered: bool = True
    bib_files: list = field(default_factory=list)      # .bib files (relative to the asset dir)
    extra_preamble: str = ""                           # author macros / packages
    article_type: str = ""
    warnings: list = field(default_factory=list)

    # ---- serialisation -------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Paper":
        d = dict(d)
        d["authors"] = [a if isinstance(a, Author) else Author(**a) for a in d.get("authors", [])]
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "Paper":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    # ---- helpers used by templates -------------------------------------
    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    def corresponding_authors(self) -> list:
        c = [a for a in self.authors if a.corresponding]
        return c or (self.authors[:1] if self.authors else [])


def surname(name: str) -> str:
    parts = [p for p in name.replace(",", " ").split() if p]
    if not parts:
        return ""
    # keep particles such as "Al-", "van", "de" attached when they precede the last word
    return parts[-1]


def running_authors(authors) -> str:
    names = [surname(a.name) for a in authors if a.name]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{names[0]} et al."


def find_back_matter_kind(heading_text: str) -> Optional[tuple]:
    import re

    t = heading_text.strip().strip(":.").strip()
    t = re.sub(r"^(\d+(\.\d+)*\.?|[IVX]+\.)\s+", "", t)
    for key, title, pattern in BACK_MATTER_KINDS:
        if re.fullmatch(pattern, t, flags=re.I):
            return key, title
    return None

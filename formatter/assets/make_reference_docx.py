"""Create formatter/assets/reference.docx: the default Word styles for .docx output.

    python formatter/assets/make_reference_docx.py

A template can ship its own reference.docx (same style names) to change fonts,
colours and spacing of the Word version for that journal.
"""
import os
import subprocess
import tempfile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
BLUE = RGBColor(0x00, 0x48, 0x80)
GREY = RGBColor(0x55, 0x5B, 0x63)
FONT = "Times New Roman"


def para_style(doc, name, size, bold=False, italic=False, color=None, align=None,
               before=0, after=4, left=None, right=None, first=None, base="Normal", caps=False):
    styles = doc.styles
    by_name = {s.name.lower(): s for s in styles}
    st = by_name.get(name.lower()) or styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    if base.lower() in by_name and base.lower() != name.lower():
        st.base_style = by_name[base.lower()]
    f = st.font
    f.name = FONT
    rpr = st.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is not None:
        for att in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rfonts.attrib.pop(qn(att), None)
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.all_caps = caps
    if color is not None:
        f.color.rgb = color
    pf = st.paragraph_format
    if align is not None:
        pf.alignment = align
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if left is not None:
        pf.left_indent = left
    if right is not None:
        pf.right_indent = right
    if first is not None:
        pf.first_line_indent = first
    return st


def main():
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "ref.docx")
        with open(base, "wb") as fh:
            fh.write(subprocess.run(["pandoc", "--print-default-data-file", "reference.docx"],
                                    check=True, capture_output=True).stdout)
        doc = Document(base)
    J = WD_ALIGN_PARAGRAPH.JUSTIFY
    C = WD_ALIGN_PARAGRAPH.CENTER
    para_style(doc, "Normal", 10)
    para_style(doc, "Body Text", 10, align=J, after=4)
    para_style(doc, "First Paragraph", 10, align=J, after=4, base="Body Text")
    para_style(doc, "Compact", 10, after=1, base="Body Text")
    para_style(doc, "Title", 16, bold=True, color=BLUE, before=6, after=8)
    para_style(doc, "Heading 1", 11, bold=True, color=BLUE, before=12, after=4)
    para_style(doc, "Heading 2", 10, bold=True, before=8, after=3)
    para_style(doc, "Heading 3", 10, italic=True, before=6, after=2)
    para_style(doc, "Image Caption", 9, after=8, align=C)
    para_style(doc, "Table Caption", 9, before=6, after=3, align=C)
    para_style(doc, "Captioned Figure", 10, align=C, after=2)
    para_style(doc, "Journal Info", 8, color=GREY, after=2)
    para_style(doc, "Article Type", 9, bold=True, color=BLUE, caps=True, before=6, after=4)
    para_style(doc, "Author", 11, after=4)
    para_style(doc, "Affiliation", 8.5, italic=True, after=1)
    para_style(doc, "Correspondence", 8.5, before=2, after=1)
    para_style(doc, "Article History", 8.5, color=GREY, after=6)
    para_style(doc, "Abstract Title", 10, bold=True, color=BLUE, before=8, after=2)
    para_style(doc, "Abstract", 9.5, align=J, after=4, left=Cm(0.5), right=Cm(0.5))
    para_style(doc, "Keywords", 9, after=10, left=Cm(0.5), right=Cm(0.5))
    para_style(doc, "Reference", 8.5, align=J, after=2, left=Cm(0.7), first=Cm(-0.7))
    for s in doc.sections:
        s.page_width, s.page_height = Cm(21.0), Cm(29.7)
        s.left_margin = s.right_margin = Cm(2.0)
        s.top_margin, s.bottom_margin = Cm(2.2), Cm(2.0)
    doc.save(os.path.join(HERE, "reference.docx"))
    print("wrote", os.path.join(HERE, "reference.docx"))


if __name__ == "__main__":
    main()

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt


DEFAULT_CHINESE_FONT = "Songti SC"
DEFAULT_LATIN_FONT = "Times New Roman"
DEFAULT_FONT_SIZE_PT = 10.5


def export_text_to_docx(text: str, output_path: Path) -> None:
    """Write plain text into a minimal Word document (one paragraph per line).

    Does not preserve PDF or original Word layout; only paragraph breaks.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    _apply_default_font(doc)
    if not text.strip():
        doc.add_paragraph("")
    else:
        for line in text.split("\n"):
            paragraph = doc.add_paragraph()
            run = paragraph.add_run(line)
            _apply_run_font(run)
    doc.save(str(output_path))


def _apply_default_font(doc: Document) -> None:
    style = doc.styles["Normal"]
    style.font.name = DEFAULT_LATIN_FONT
    style.font.size = Pt(DEFAULT_FONT_SIZE_PT)
    _apply_rpr_font(style.element.rPr)


def _apply_run_font(run: object) -> None:
    font = run.font
    font.name = DEFAULT_LATIN_FONT
    font.size = Pt(DEFAULT_FONT_SIZE_PT)
    _apply_rpr_font(run._element.get_or_add_rPr())


def _apply_rpr_font(r_pr: object) -> None:
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    r_fonts.set(qn("w:ascii"), DEFAULT_LATIN_FONT)
    r_fonts.set(qn("w:hAnsi"), DEFAULT_LATIN_FONT)
    r_fonts.set(qn("w:cs"), DEFAULT_LATIN_FONT)
    r_fonts.set(qn("w:eastAsia"), DEFAULT_CHINESE_FONT)
    r_fonts.set(qn("w:hint"), "eastAsia")

    lang = r_pr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        r_pr.append(lang)
    lang.set(qn("w:val"), "en-US")
    lang.set(qn("w:eastAsia"), "zh-CN")

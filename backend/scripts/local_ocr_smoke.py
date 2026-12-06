"""Smoke-check the local PaddleOCR fallback end to end on a scanned-style PDF."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fitz  # noqa: E402

from app import pdf_io, pdf_redact  # noqa: E402
from app.domain.models import EntityItem, RedactionMap  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "e2e" / "local-ocr-smoke"
LINE_1 = "3.1 乙方指派江树、周路彬、杨凤、王娟、吴一帆、龙雨（实习）律师组"
LINE_2 = "建法律服务团队，提供本合同项下的法律服务。"


def build_scanned_pdf(path: Path) -> None:
    text = fitz.open()
    page = text.new_page(width=420, height=140)
    page.insert_text((40, 50), LINE_1, fontname="china-ss", fontsize=13)
    page.insert_text((40, 80), LINE_2, fontname="china-ss", fontsize=13)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(3, 3), alpha=False)
    text.close()

    scan = fitz.open()
    scanned_page = scan.new_page(width=420, height=140)
    scanned_page.insert_image(scanned_page.rect, pixmap=pixmap)
    scan.save(path)
    scan.close()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    source = OUT / "scanned.pdf"
    build_scanned_pdf(source)

    print("1) 确认这是图片型 PDF（无文字层）")
    print("   文字层字符数:", len(pdf_redact.extract_pdf_plain(source).strip()))

    print("2) 本地 OCR 出框 ocr_page_boxes()")
    boxes = pdf_io.ocr_page_boxes(source, 0)
    for box in boxes:
        width = float(box["x_max"]) - float(box["x_min"])
        height = float(box["y_max"]) - float(box["y_min"])
        shape = "横条" if width > height else "竖条"
        print(
            f"   {shape} 宽={width:6.1f} 高={height:5.1f} "
            f"y={float(box['y_min']):5.1f}..{float(box['y_max']):5.1f}  {box['text']}"
        )

    print("3) 走完整涂黑导出")
    redacted = OUT / "scanned-redacted.pdf"
    redaction_map = RedactionMap(
        source_file=source.name,
        items=[
            EntityItem(
                id="PERSON_1",
                original_text=name,
                redacted_text="【人名】",
                entity_type="PERSON",
                source="test",
                confidence=1.0,
                start=0,
                end=len(name),
            )
            for name in ("江树", "周路彬", "杨凤")
        ],
    )
    stats = pdf_redact.export_redacted_pdf(
        source, redacted, redaction_map, enable_ocr=True, mode="black_box"
    )
    print("   applied:", stats["applied"], "missed:", stats["missed"])

    doc = fitz.open(redacted)
    page = doc[0]
    black = [
        drawing["rect"]
        for drawing in page.get_drawings()
        if drawing.get("fill")
        and sum(drawing["fill"]) < 0.2
        and drawing["rect"].width > 1
        and drawing["rect"].height > 1
    ]
    print("   涂黑框:", len(black))
    for rect in black:
        shape = "横条" if rect.width > rect.height else "竖条 <= 有问题"
        print(f"   {shape} 宽={rect.width:6.1f} 高={rect.height:5.1f} y0={rect.y0:5.1f}")
    page.get_pixmap(matrix=fitz.Matrix(3, 3)).save(OUT / "scanned-redacted.png")
    doc.close()
    print("   截图:", OUT / "scanned-redacted.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

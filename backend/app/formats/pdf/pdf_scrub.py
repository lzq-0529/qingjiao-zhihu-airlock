"""Clean what a PDF carries besides its page content.

Redaction rewrites what is drawn on the pages. The document also holds the
Info dictionary and XMP metadata (author, title), comment annotations with
their authors, form field values, bookmarks, link targets and attached files.
This runs on the open document just before an irreversible or placeholder
export is saved.

Comment annotations and attachments are removed: their content is not part
of the reviewed text and an attachment is a whole other file. Titles, form
values, bookmarks and links keep their place with the redaction map and the
phone / e-mail / ID patterns applied.
"""
from __future__ import annotations

from typing import Any

from ...domain.models import RedactionMap
from ..office.office_scrub import SideChannelCleaner


def scrub_pdf_side_channels(doc: Any, redaction_map: RedactionMap) -> dict[str, int]:
    clean = SideChannelCleaner(redaction_map)
    counts = {"metadata": 0, "annotations": 0, "attachments": 0}

    metadata = dict(doc.metadata or {})
    cleaned = {key: clean(metadata.get(key) or "") or "" for key in ("title", "subject", "keywords")}
    for key in ("author", "creator", "producer"):
        if metadata.get(key):
            counts["metadata"] += 1
        cleaned[key] = ""
    doc.set_metadata(cleaned)
    if doc.get_xml_metadata():
        doc.del_xml_metadata()
        counts["metadata"] += 1

    toc = doc.get_toc(simple=False)
    if toc:
        new_toc = [[level, clean(title) or "", page, *rest] for level, title, page, *rest in toc]
        if new_toc != toc:
            doc.set_toc(new_toc)

    for name in list(doc.embfile_names()):
        doc.embfile_del(name)
        counts["attachments"] += 1

    has_visual_annots = False
    for page in doc:
        for annot in list(page.annots() or []):
            annot_type = annot.type[0] if isinstance(annot.type, (tuple, list)) and annot.type else -1
            # Stamp (13) and Watermark (24) annotations carry visual page seals/stamps
            # (such as 电子发票监制章 / 电子签章). Bake them into the page drawing stream
            # instead of deleting them so unredacted stamps remain visible and redacted
            # stamps are blacked out like ordinary page content.
            if annot_type in (13, 24):
                has_visual_annots = True
                continue
            page.delete_annot(annot)
            counts["annotations"] += 1
        for widget in list(page.widgets() or []):
            value = widget.field_value
            if isinstance(value, str) and value:
                new_value = clean(value)
                if new_value != value:
                    widget.field_value = new_value
                    widget.update()
        for link in page.get_links():
            uri = link.get("uri")
            if uri:
                new_uri = clean(uri)
                if new_uri != uri:
                    link["uri"] = new_uri
                    page.update_link(link)
    if has_visual_annots and hasattr(doc, "bake"):
        doc.bake(annots=True, widgets=False)
    return {**counts, "values": clean.changed}

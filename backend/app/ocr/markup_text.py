"""Turn the HTML that cloud OCR engines embed in Markdown into plain text.

PaddleOCR-VL and MinerU return tables as `<table>` markup and wrap figures in
`<div>` / `<img>`. Tags are noise to the recogniser and split values apart.
A table becomes one line per row with cells separated by tabs, the layout the
recogniser was trained on; other known layout tags are dropped. Only tag names
on the list are touched, so text such as `<2024>` or `a<b` survives.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_TABLE = re.compile(r"<table\b.*?</table\s*>", re.IGNORECASE | re.DOTALL)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_LAYOUT_TAG = re.compile(
    r"</?(?:div|span|p|img|center|b|i|u|strong|em|sup|sub|font|figure|figcaption|html|body)\b[^<>]*>",
    re.IGNORECASE,
)


def html_markup_to_text(text: str) -> str:
    if "<" not in text:
        return text
    text = _TABLE.sub(lambda match: _table_text(match.group(0)), text)
    text = _BREAK.sub("\n", text)
    stripped = _LAYOUT_TAG.sub("", text)
    return html.unescape(stripped) if stripped != text else text


class _TableRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None
        self._span = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"}:
            if not self.rows:
                self.rows.append([])
            self._cell = []
            span = dict(attrs).get("colspan") or "1"
            self._span = int(span) if span.isdigit() and int(span) > 0 else 1
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None:
            value = " ".join("".join(self._cell).split())
            self.rows[-1].extend([value] + [""] * (self._span - 1))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _table_text(markup: str) -> str:
    parser = _TableRows()
    parser.feed(markup)
    parser.close()
    rows = ["\t".join(row) for row in parser.rows if any(cell for cell in row)]
    return "\n" + "\n".join(rows) + "\n"

"""Clean what an Office package carries besides its visible text.

The docx / pptx / xlsx exporters rewrite the text a reader sees. A package also
holds copies and traces of that text elsewhere: document properties, tracked
deletions, comment authors, field codes, link targets, alt text, chart and
pivot caches, slide masters. This module runs after an export and cleans them:

- names of people who touched the file (authors, editors, reviewers) are
  replaced with a neutral placeholder;
- tracked changes are accepted, so deleted text is gone from the output;
- every other side-channel string gets the redaction map's replacements, plus
  a pattern pass for phone numbers, e-mail addresses and ID numbers.

Visible body text is never touched here: the user reviewed it item by item.
Then `audit_office_package` reopens the output and reports any original value
still present anywhere in the package, with an inventory of what it holds.

Parts are rewritten with lxml, which keeps namespace prefixes intact (Word
refuses files whose `mc:Ignorable` names a prefix that was renamed).
"""
from __future__ import annotations

import re
import shutil
import zipfile
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from lxml import etree

from ...domain.models import RedactionMap

AUTHOR = "作者"
AUTHOR_INITIALS = "A"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC = "http://purl.org/dc/elements/1.1/"
EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
P188 = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
X18TC = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"

_BODY_PARTS = re.compile(
    r"^(?:word/(?:document|header\d+|footer\d+|footnotes|endnotes|comments)\.xml"
    r"|ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml"
    r"|xl/worksheets/sheet\d+\.xml|xl/sharedStrings\.xml)$"
)
# Parts whose every text node is a side channel: nobody reviewed them.
_SIDE_TEXT_PARTS = re.compile(
    r"^(?:docProps/custom\.xml"
    r"|(?:word|ppt|xl)/(?:charts|diagrams)/[^/]+\.xml"
    r"|ppt/(?:slideMasters|slideLayouts|notesMasters|handoutMasters)/[^/]+\.xml"
    r"|ppt/comments/[^/]+\.xml"
    r"|xl/comments\d*\.xml|xl/threadedComments/[^/]+\.xml"
    r"|word/glossary/document\.xml)$"
)
_PIVOT_PARTS = re.compile(r"^xl/pivotCache/pivotCache(?:Records|Definition)\d+\.xml$")

# Elements whose presence means "this was deleted"; dropped with content.
_DROP = {f"{{{W}}}{name}" for name in (
    "del", "moveFrom", "moveFromRangeStart", "moveFromRangeEnd",
    "moveToRangeStart", "moveToRangeEnd", "rPrChange", "pPrChange",
    "sectPrChange", "tblPrChange", "trPrChange", "tcPrChange",
    "tblGridChange", "numberingChange", "cellDel", "cellIns", "cellMerge",
)}
# Wrappers around inserted content; their children stay.
_UNWRAP = {f"{{{W}}}ins", f"{{{W}}}moveTo"}
_PATTERN_TYPES = ("PHONE", "EMAIL", "ID_CARD", "BANK_ACCOUNT", "SOCIAL_CREDIT_CODE")


class SideChannelCleaner:
    """Applies the map's replacements, then masks strong patterns."""

    def __init__(self, redaction_map: RedactionMap) -> None:
        from ...domain.redaction_mode import rendered_items

        pairs: dict[str, str] = {}
        for item in rendered_items(redaction_map.items, redaction_map.redaction_mode):
            original = item.original_text or ""
            redacted = item.redacted_text or ""
            if original.strip() and original != redacted:
                pairs.setdefault(original, redacted)
        self.pairs = sorted(pairs.items(), key=lambda pair: len(pair[0]), reverse=True)
        self.changed = 0
        self._cache: dict[str, str] = {}

    def __call__(self, value: str | None) -> str | None:
        if not value or not value.strip():
            return value
        cleaned = self._cache.get(value)
        if cleaned is None:
            cleaned = self._patterns(self._mapped(value))
            if "%" in value:
                decoded = unquote(value)
                if decoded != value:
                    redone = self._patterns(self._mapped(decoded))
                    if redone != decoded:
                        cleaned = quote(redone, safe=":/?&=#@;,+$!*'()~.-_")
            self._cache[value] = cleaned
        if cleaned != value:
            self.changed += 1
        return cleaned

    def _mapped(self, value: str) -> str:
        if not self.pairs:
            return value
        pattern = getattr(self, "_pair_re", None)
        if pattern is None and len(self.pairs) > 4:
            self._pair_map = dict(self.pairs)
            pattern = re.compile("|".join(re.escape(orig) for orig, _ in self.pairs))
            self._pair_re = pattern
        if pattern is not None:
            pair_map = self._pair_map
            return pattern.sub(lambda m: pair_map[m.group(0)], value)
        for original, redacted in self.pairs:
            if original in value:
                value = value.replace(original, redacted)
        return value

    def _patterns(self, value: str) -> str:
        from ...recognition.redactor import DISPLAY_LABELS, detect_entities

        try:
            found = detect_entities(value, entity_types=_PATTERN_TYPES)
        except Exception:
            return value
        boundary = len(value)
        for item in sorted(found, key=lambda entry: (entry.start, -entry.end), reverse=True):
            if item.entity_type not in _PATTERN_TYPES or not 0 <= item.start < item.end <= boundary:
                continue
            label = DISPLAY_LABELS.get(item.entity_type, item.entity_type)
            value = value[: item.start] + f"【{label}】" + value[item.end :]
            boundary = item.start
        return value


def scrub_office_package(path: Path, redaction_map: RedactionMap) -> dict[str, int]:
    """Clean the side channels of the docx / pptx / xlsx at `path` in place."""
    cleaner = SideChannelCleaner(redaction_map)
    counts = {"revisions": 0, "people": 0, "properties": 0}
    changed: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not (name.endswith(".xml") or name.endswith(".rels")):
                continue
            raw = archive.read(name)
            try:
                root = etree.fromstring(raw)
            except etree.XMLSyntaxError:
                continue
            if _scrub_part(name, root, cleaner, counts):
                changed[name] = etree.tostring(
                    root, xml_declaration=True, encoding="UTF-8", standalone=True
                )
    if changed:
        _rewrite(path, changed)
    return {**counts, "values": cleaner.changed}


def _scrub_part(name: str, root: Any, clean: SideChannelCleaner, counts: dict[str, int]) -> bool:
    before = (sum(counts.values()), clean.changed)
    if name == "docProps/core.xml":
        for tag in (f"{{{DC}}}creator", f"{{{CP}}}lastModifiedBy"):
            for node in root.iter(tag):
                if node.text:
                    node.text = ""
                    counts["properties"] += 1
        for tag in (f"{{{DC}}}title", f"{{{DC}}}subject", f"{{{CP}}}keywords",
                    f"{{{DC}}}description", f"{{{CP}}}category", f"{{{CP}}}contentStatus"):
            for node in root.iter(tag):
                node.text = clean(node.text)
    elif name == "docProps/app.xml":
        for tag in ("Company", "Manager", "HyperlinkBase"):
            for node in root.iter(f"{{{EP}}}{tag}"):
                if node.text:
                    node.text = ""
                    counts["properties"] += 1
    elif name.endswith(".rels"):
        for node in root.iter(f"{{{REL}}}Relationship"):
            if node.get("TargetMode") == "External":
                node.set("Target", clean(node.get("Target")) or "")
    else:
        if name.startswith("word/"):
            counts["revisions"] += _accept_revisions(root)
            for node in root.iter(f"{{{W}}}instrText"):
                node.text = clean(node.text)
            for node in root.iter(f"{{{W}}}fldSimple"):
                node.set(f"{{{W}}}instr", clean(node.get(f"{{{W}}}instr")) or "")
        counts["people"] += _anonymise_people(name, root)
        for node in root.iter():
            if not node.attrib or not isinstance(node.tag, str):
                continue
            tag = node.tag
            if tag.endswith(("}docPr", "}cNvPr")):
                for attr in ("descr", "title"):
                    if node.get(attr):
                        node.set(attr, clean(node.get(attr)) or "")
        if _SIDE_TEXT_PARTS.match(name):
            for node in root.iter():
                if isinstance(node.tag, str) and node.text and len(node) == 0:
                    node.text = clean(node.text)
        elif _PIVOT_PARTS.match(name):
            for node in root.iter(f"{{{X}}}s"):
                if node.get("v"):
                    node.set("v", clean(node.get("v")) or "")
            for node in root.iter(f"{{{X}}}cacheField"):
                if node.get("name"):
                    node.set("name", clean(node.get("name")) or "")
        elif name == "xl/workbook.xml":
            for idx, node in enumerate(root.iter(f"{{{X}}}sheet"), start=1):
                raw_sheet_name = node.get("name")
                if raw_sheet_name:
                    cleaned_sheet = (clean(raw_sheet_name) or f"Sheet{idx}").strip()
                    if cleaned_sheet != raw_sheet_name:
                        node.set("name", cleaned_sheet)
            for node in root.iter(f"{{{X}}}definedName"):
                if node.get("name"):
                    cleaned_def = clean(node.get("name")) or ""
                    cleaned_def = re.sub(r"[^0-9A-Za-z_.\u4e00-\u9fff]+", "_", cleaned_def)
                    if cleaned_def and cleaned_def[0].isdigit():
                        cleaned_def = f"_{cleaned_def}"
                    node.set("name", cleaned_def or node.get("name") or "")
                if node.text:
                    node.text = clean(node.text)
        elif name.startswith("xl/worksheets/"):
            for tag in ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"):
                for node in root.iter(f"{{{X}}}{tag}"):
                    node.text = clean(node.text)
            for cell in root.iter(f"{{{X}}}c"):
                f_node = cell.find(f"{{{X}}}f")
                if f_node is not None:
                    if f_node.text:
                        f_node.text = clean(f_node.text)
                    v_node = cell.find(f"{{{X}}}v")
                    if v_node is not None and v_node.text:
                        v_node.text = clean(v_node.text)
    return (sum(counts.values()), clean.changed) != before


def _accept_revisions(root: Any) -> int:
    count = 0
    for node in list(root.iter(*_DROP)):
        parent = node.getparent()
        if parent is None:
            continue
        # A deletion mark in row properties deletes the whole row.
        if node.tag == f"{{{W}}}del" and parent.tag == f"{{{W}}}trPr":
            row = parent.getparent()
            if row is not None and row.getparent() is not None:
                row.getparent().remove(row)
                count += 1
                continue
        _remove_keep_tail(node)
        count += 1
    for node in list(root.iter(*_UNWRAP)):
        parent = node.getparent()
        if parent is None:
            continue
        if len(node):
            index = parent.index(node)
            for offset, child in enumerate(list(node)):
                parent.insert(index + offset, child)
        _remove_keep_tail(node)
        count += 1
    return count


def _remove_keep_tail(node: Any) -> None:
    parent = node.getparent()
    if node.tail:
        previous = node.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or "") + node.tail
        else:
            parent.text = (parent.text or "") + node.tail
    parent.remove(node)


def _anonymise_people(name: str, root: Any) -> int:
    count = 0
    w_author = f"{{{W}}}author"
    w_initials = f"{{{W}}}initials"
    for node in root.iter():
        if not isinstance(node.tag, str) or not node.attrib:
            continue
        attrib = node.attrib
        if w_author in attrib and attrib[w_author] and attrib[w_author] != AUTHOR:
            attrib[w_author] = AUTHOR
            count += 1
        if w_initials in attrib and attrib[w_initials] and attrib[w_initials] != AUTHOR_INITIALS:
            attrib[w_initials] = AUTHOR_INITIALS
            count += 1
    if name == "word/people.xml":
        for person in root.iter(f"{{{W15}}}person"):
            person.set(f"{{{W15}}}author", AUTHOR)
            for presence in list(person.iter(f"{{{W15}}}presenceInfo")):
                person.remove(presence)
            count += 1
    elif name == "ppt/commentAuthors.xml":
        for author in root.iter(f"{{{P}}}cmAuthor"):
            author.set("name", AUTHOR)
            author.set("initials", AUTHOR_INITIALS)
            count += 1
    elif name == "ppt/authors.xml":
        for author in root.iter(f"{{{P188}}}author"):
            author.set("name", AUTHOR)
            author.set("initials", AUTHOR_INITIALS)
            author.set("userId", AUTHOR)
            author.set("providerId", "None")
            count += 1
    elif re.match(r"^xl/comments\d*\.xml$", name):
        for author in root.iter(f"{{{X}}}author"):
            if author.text != AUTHOR:
                author.text = AUTHOR
                count += 1
    elif name.startswith("xl/persons/"):
        for person in root.iter(f"{{{X18TC}}}person"):
            person.set("displayName", AUTHOR)
            person.set("userId", AUTHOR)
            person.set("providerId", "None")
            count += 1
    return count


def _rewrite(path: Path, changed: dict[str, bytes]) -> None:
    tmp_path = path.with_suffix(path.suffix + ".scrub")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(
        tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
    ) as target:
        for item in source.infolist():
            data = changed.get(item.filename)
            target.writestr(item, data if data is not None else source.read(item.filename))
    shutil.move(tmp_path, path)


def _audit_matcher(words: list[str]) -> tuple[list[dict[str, int]], list[int], list[list[int]]]:
    transitions: list[dict[str, int]] = [{}]
    failures = [0]
    outputs: list[list[int]] = [[]]
    for word_index, word in enumerate(words):
        state = 0
        for char in word:
            next_state = transitions[state].get(char)
            if next_state is None:
                next_state = len(transitions)
                transitions[state][char] = next_state
                transitions.append({})
                failures.append(0)
                outputs.append([])
            state = next_state
        outputs[state].append(word_index)

    queue: deque[int] = deque(transitions[0].values())
    while queue:
        state = queue.popleft()
        for char, next_state in transitions[state].items():
            queue.append(next_state)
            fallback = failures[state]
            while fallback and char not in transitions[fallback]:
                fallback = failures[fallback]
            failures[next_state] = transitions[fallback].get(char, 0)
            outputs[next_state].extend(outputs[failures[next_state]])
    return transitions, failures, outputs


def _audit_counts(
    text: str,
    words: list[str],
    matcher: tuple[list[dict[str, int]], list[int], list[list[int]]],
) -> list[int]:
    transitions, failures, outputs = matcher
    counts = [0] * len(words)
    last_end = [0] * len(words)
    state = 0
    t0 = transitions[0]
    word_lens = [len(w) for w in words]
    for end, char in enumerate(text, start=1):
        if state == 0:
            state = t0.get(char, 0)
        else:
            tr = transitions[state]
            if char in tr:
                state = tr[char]
            else:
                while state and char not in transitions[state]:
                    state = failures[state]
                state = transitions[state].get(char, 0)
        if state and outputs[state]:
            for word_index in outputs[state]:
                start = end - word_lens[word_index]
                if start >= last_end[word_index]:
                    counts[word_index] += 1
                    last_end[word_index] = end
    return counts


def audit_office_package(path: Path, redaction_map: RedactionMap) -> dict[str, Any]:
    """Search every part of the exported package for original values.

    Body parts may legitimately keep an occurrence the user chose not to
    redact, so residuals are reported, not removed. Embedded files and media
    are listed because their content is not parsed."""
    originals = sorted(
        {
            item.original_text
            for item in redaction_map.items
            if (item.original_text or "").strip()
            and item.original_text != item.redacted_text
            and len(item.original_text.strip()) >= 2
        },
        key=len,
        reverse=True,
    )
    residual: list[dict[str, Any]] = []
    inventory = {"media": 0, "embedded": 0, "comments": 0}
    matcher = _audit_matcher(originals) if originals else None
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            lower = name.lower()
            if "/media/" in lower:
                inventory["media"] += 1
                continue
            if "/embeddings/" in lower:
                inventory["embedded"] += 1
                continue
            if not (lower.endswith(".xml") or lower.endswith(".rels")):
                continue
            if re.search(r"comment", lower) and not lower.endswith(".rels"):
                inventory["comments"] += 1
            if matcher is None:
                continue
            text = _part_text(archive.read(name))
            if not text:
                continue
            for original, hits in zip(originals, _audit_counts(text, originals, matcher)):
                if hits:
                    residual.append({
                        "part": name,
                        "text": original,
                        "count": hits,
                        "body": bool(_BODY_PARTS.match(name)),
                    })
    return {"residual": residual, "inventory": inventory}


def _part_text(raw: bytes) -> str:
    """All text and attribute values of a part, with runs of a paragraph
    joined so a value split across runs is still found."""
    try:
        root = etree.fromstring(raw)
    except etree.XMLSyntaxError:
        return ""
    pieces: list[str] = []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if node.attrib:
            for value in node.attrib.values():
                pieces.append(f"\n{value}\n")
        if node.tag.endswith(("}p", "}si", "}c")):
            pieces.append("\n")
        if node.text:
            pieces.append(node.text)
    return "".join(pieces)

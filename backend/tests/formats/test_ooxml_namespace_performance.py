from __future__ import annotations

import time
from xml.etree import ElementTree as ET

from lxml import etree

from app.formats.office.ooxml_xml import serialize_part


def test_original_qname_prefixes_resolve_without_moving_document_children():
    original = b'''<w:document xmlns:w="urn:word" xmlns:mc="urn:compatibility"
      xmlns:w14="urn:word14" xmlns:w16se="urn:word16" mc:Ignorable="w14 w16se">
      before<w:p w14:paraId="A123">value<w:r>inside</w:r>tail</w:p>after</w:document>'''
    root = ET.fromstring(original)
    root[0][0].text = "edited"
    written = serialize_part(root, original)
    parsed = etree.fromstring(written)
    assert parsed.nsmap["w14"] == "urn:word14"
    assert parsed.nsmap["w16se"] == "urn:word16"
    assert parsed.get("{urn:compatibility}Ignorable") == "w14 w16se"
    assert parsed.text.strip() == "before"
    assert parsed[0].tail == "after"
    assert parsed[0][0].text == "edited"
    assert parsed[0][0].tail == "tail"
    assert parsed[0].get("{urn:word14}paraId") == "A123"


def test_large_sheet_serialization_is_linear_and_preserves_200000_values():
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    times = []
    for count in (20_000, 200_000):
        root = ET.Element(f"{{{namespace}}}worksheet")
        data = ET.SubElement(root, f"{{{namespace}}}sheetData")
        for index in range(count):
            row = ET.SubElement(data, f"{{{namespace}}}row", r=str(index + 1))
            cell = ET.SubElement(row, f"{{{namespace}}}c", r=f"A{index + 1}")
            ET.SubElement(cell, f"{{{namespace}}}v").text = str(index)
        original = ET.tostring(root)
        started = time.perf_counter()
        output = serialize_part(root, original)
        times.append(time.perf_counter() - started)
        parsed = etree.fromstring(output)
        values = parsed.findall(f".//{{{namespace}}}v")
        assert len(values) == count and values[-1].text == str(count - 1)
    assert times[1] < 15, times
    assert times[1] < max(times[0], 0.05) * 25, times

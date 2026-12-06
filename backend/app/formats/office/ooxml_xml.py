"""Serialise an edited OOXML part without losing its namespace prefixes.

ElementTree renames prefixes it was not told about (`w14` becomes `ns2`) and
drops declarations no element uses. Office reads `mc:Ignorable="w14 w15"` by
prefix, so after a round trip the attribute names prefixes that no longer
exist and Word reports the file as damaged. This re-declares the original
part's namespaces on the root and points every reference back at them.
"""
from __future__ import annotations

from io import StringIO
from xml.etree import ElementTree as ET

from lxml import etree


def _root_nsmap(original: bytes) -> dict[str | None, str]:
    """Read root xmlns declarations from the opening tag bytes without parsing the whole XML tree."""
    pos = 0
    n = len(original)
    while pos < n:
        lt = original.find(b"<", pos)
        if lt < 0:
            break
        if original.startswith(b"<?", lt):
            end_pi = original.find(b"?>", lt + 2)
            if end_pi < 0:
                break
            pos = end_pi + 2
            continue
        if original.startswith(b"<!--", lt):
            end_cm = original.find(b"-->", lt + 4)
            if end_cm < 0:
                break
            pos = end_cm + 3
            continue
        if original.startswith(b"<!", lt):
            end_dt = original.find(b">", lt + 2)
            if end_dt < 0:
                break
            pos = end_dt + 1
            continue
        gt = original.find(b">", lt + 1)
        if gt > lt and gt - lt < 65536:
            try:
                snippet = original[lt : gt + 1]
                if snippet.endswith(b"/>"):
                    return etree.fromstring(snippet).nsmap
                tag_name = snippet.split(None, 1)[0].lstrip(b"<").rstrip(b">")
                if tag_name:
                    return etree.fromstring(snippet + b"</" + tag_name + b">").nsmap
            except Exception:
                pass
        break
    return etree.fromstring(original).nsmap


def serialize_part(root: ET.Element, original: bytes | None) -> bytes:
    if not original:
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)
    try:
        nsmap = _root_nsmap(original)
    except etree.XMLSyntaxError:
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # ElementTree's serializer accepts a per-call QName table. Override that
    # table instead of mutating its process-global namespace registry (exports
    # can run concurrently). This preserves the original prefixes in element
    # and attribute names, including namespace-qualified attribute values.
    qnames, namespaces = ET._namespaces(root, None)
    preferred = {uri: prefix or "" for prefix, uri in nsmap.items()}
    reserved = set(preferred.values())
    chosen: dict[str, str] = {}
    for uri, prefix in namespaces.items():
        candidate = preferred.get(uri, prefix)
        if uri not in preferred and candidate in reserved:
            number = 0
            while f"ns{number}" in reserved:
                number += 1
            candidate = f"ns{number}"
        chosen[uri] = candidate
        reserved.add(candidate)
    for name in qnames:
        if isinstance(name, str) and name.startswith("{"):
            uri, local = name[1:].rsplit("}", 1)
            prefix = chosen.get(uri, "xml" if uri == "http://www.w3.org/XML/1998/namespace" else "")
            qnames[name] = f"{prefix}:{local}" if prefix else local
    buffer = StringIO()
    ET._serialize_xml(buffer.write, root, qnames, chosen, short_empty_elements=True)
    xml_text = buffer.getvalue()
    # Fast-path: inject all original top-level xmlns declarations directly on the
    # root opening tag without re-parsing a multi-megabyte XML tree in lxml.
    # Fall back to lxml cleanup_namespaces only if the serialized root is unexpected.
    start_tag_end = xml_text.find(">")
    if start_tag_end > 0:
        self_closing = xml_text[start_tag_end - 1] == "/"
        tag_head = xml_text[: start_tag_end - (1 if self_closing else 0)]
        missing_decls = []
        for prefix, uri in nsmap.items():
            attr_name = f"xmlns:{prefix}" if prefix else "xmlns"
            if f"{attr_name}=" not in tag_head:
                escaped_uri = (
                    uri.replace("&", "&amp;")
                    .replace('"', "&quot;")
                    .replace("<", "&lt;")
                )
                missing_decls.append(f'{attr_name}="{escaped_uri}"')
        if missing_decls:
            suffix = " />" if self_closing else ">"
            rebuilt = (
                '<?xml version=\'1.0\' encoding=\'UTF-8\' standalone=\'yes\'?>\n'
                + tag_head
                + " "
                + " ".join(missing_decls)
                + suffix
                + xml_text[start_tag_end + 1 :]
            )
        else:
            rebuilt = '<?xml version=\'1.0\' encoding=\'UTF-8\' standalone=\'yes\'?>\n' + xml_text
        return rebuilt.encode("utf-8")

    parsed = etree.fromstring(xml_text.encode("utf-8"))
    prefixed = {prefix: uri for prefix, uri in nsmap.items() if prefix}
    etree.cleanup_namespaces(parsed, top_nsmap=nsmap, keep_ns_prefixes=list(prefixed))
    return etree.tostring(parsed, xml_declaration=True, encoding="UTF-8", standalone=True)

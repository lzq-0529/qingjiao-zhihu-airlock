"""Native slide/notes/table text redaction; drawings and layout remain packaged."""
import re
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from ..docx.docx_io import TextSegment, _replace_text_nodes, _write_docx_with_xml_parts
from ...domain.highlight_palette import highlight_fill
from ...domain.models import RedactionMap
from ..office.office_scrub import scrub_office_package
from ...recognition.redactor import detect_entities, normalize_entity_types, redact_text_with_items
from ...domain.restorer import token_replacements_from_map
from ...domain.redaction_mode import normalize_mode, rendered_replacements
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
_MASTER_PROMPT_PH_TYPES = {'title', 'body', 'ctrTitle', 'subTitle', 'obj', 'sldNum', 'dt'}
_MASTER_PROMPT_TEXT_RE = re.compile(
    r'^(?:单击此处编辑母版|Click to edit Master|第[一二三四五六七八九]级|(?:First|Second|Third|Fourth|Fifth) level|\d+|‹#›)$',
    re.IGNORECASE,
)

def _part_sort_key(name: str):
    num_m = re.search(r'(\d+)\.xml$', name)
    num = int(num_m.group(1)) if num_m else 0
    if '/slides/' in name:
        return (0, num, name)
    if '/notesSlides/' in name:
        return (1, num, name)
    if '/slideMasters/' in name:
        return (2, num, name)
    if '/slideLayouts/' in name:
        return (3, num, name)
    return (4, num, name)

def _iter_pptx_paragraphs(root, is_master: bool):
    if not is_master:
        yield from root.iter(f'{{{A}}}p')
        return
    parent_map = {child: parent for parent in root.iter() for child in parent}
    skip_shapes = set()
    for ph in root.iter(f'{{{P}}}ph'):
        ph_type = ph.get('type') or 'body'
        if ph_type in _MASTER_PROMPT_PH_TYPES:
            cur = ph
            while cur is not None:
                if cur.tag == f'{{{P}}}sp':
                    skip_shapes.add(cur)
                    break
                cur = parent_map.get(cur)
    for paragraph in root.iter(f'{{{A}}}p'):
        cur = paragraph
        in_skipped = False
        while cur is not None:
            if cur in skip_shapes:
                in_skipped = True
                break
            cur = parent_map.get(cur)
        if in_skipped:
            continue
        p_text = ''.join(n.text or '' for n in paragraph.iter(f'{{{A}}}t')).strip()
        if not p_text or _MASTER_PROMPT_TEXT_RE.match(p_text):
            continue
        yield paragraph

def layout(path):
    roots, segments, blocks, cursor = {}, [], [], 0
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names and not any(n.startswith("ppt/") for n in names):
                raise ValueError("无法读取 PPT 演示文稿：文件已损坏或不是有效的 .pptx 格式")
            parts = [
                name for name in names
                if re.fullmatch(
                    r'ppt/(?:slides/slide|notesSlides/notesSlide|slideMasters/slideMaster|slideLayouts/slideLayout|notesMasters/notesMaster|handoutMasters/handoutMaster)\d+\.xml',
                    name,
                )
            ]
            parts.sort(key=_part_sort_key)
            for name in parts:
                is_master = not ('/slides/' in name or '/notesSlides/' in name)
                root=ET.fromstring(archive.read(name)); roots[name]=root
                for paragraph in _iter_pptx_paragraphs(root, is_master):
                    start=cursor
                    for node in paragraph.iter(f'{{{A}}}t'):
                        text=node.text or ''; segments.append(TextSegment(node,text));cursor+=len(text)
                    blocks.append((start,cursor));segments.append(TextSegment(None,'\n'));cursor+=1
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取 PPT 演示文稿：文件已损坏或不是有效的 .pptx 格式") from exc
    return roots,segments,blocks

def extract_pptx_text(path): return ''.join(s.text for s in layout(path)[1])

def redact_pptx(source, target, *, enable_raner=False, profile=None, entity_types=None, redaction_mode="placeholder", write_output: bool = True):
    from dataclasses import replace
    from ...recognition.ner.pipeline import ConfiguredNERRecognizer, configured_ner_supported_types
    roots,segments,blocks=layout(source); text=''.join(s.text for s in segments)
    allowed=normalize_entity_types(entity_types)
    model_types=configured_ner_supported_types(enable_raner=enable_raner)
    recognizer=ConfiguredNERRecognizer(enable_raner=enable_raner) if model_types and (allowed is None or model_types.intersection(allowed)) else None
    items=[]
    for start,end in blocks:
        chunk=text[start:end]
        found=detect_entities(chunk,entity_types=allowed)
        if recognizer and chunk.strip(): found+=recognizer.detect(chunk)
        items.extend(replace(x,start=x.start+start,end=x.end+start,redacted_text='') for x in found)
    _,mapping=redact_text_with_items(text,items,source_file=source.name,merge_contract_fields=False,profile=profile,entity_types=entity_types,pure_model=bool(enable_raner))
    mapping.redaction_mode=normalize_mode(redaction_mode)
    if write_output:
        _replace_text_nodes(segments,rendered_replacements(text,mapping));_write_docx_with_xml_parts(source,target,roots)
        scrub_office_package(target,mapping)
    return mapping

def export_pptx(source,target,mapping):
    from ..office.office_media_ocr import redact_pptx_region_media
    roots,segments,_=layout(source);text=''.join(s.text for s in segments)
    _replace_text_nodes(segments,rendered_replacements(text,mapping))
    try:
        extra_files = redact_pptx_region_media(
            Path(source), mapping, redaction_mode=normalize_mode(mapping.redaction_mode)
        )
    except Exception:
        extra_files = {}
    _write_docx_with_xml_parts(source,target,roots,extra_files=extra_files or None)
    scrub_office_package(target,mapping)

def restore_pptx(source,target,mapping):
    roots,segments,_=layout(source);text=''.join(s.text for s in segments)
    _replace_text_nodes(segments,token_replacements_from_map(text,mapping));_write_docx_with_xml_parts(source,target,roots)

def highlight_pptx(source,target,items,*,side='original'):
    from ..docx.docx_io import _redacted_highlight_spans
    roots,segments,_=layout(source);text=''.join(s.text for s in segments)
    items=[x for x in items if x.original_text and x.original_text!=x.redacted_text]
    ranges=_redacted_highlight_spans(text,items) if side=='redacted' else [(x.start,x.end,x.entity_type) for x in items]
    from copy import deepcopy
    parents={child:node for root in roots.values() for node in root.iter() for child in node}
    cursor=0
    for segment in segments:
        end=cursor+len(segment.text)
        local=[(max(0,a-cursor),min(len(segment.text),b-cursor),entity_type) for a,b,entity_type in ranges if a<end and b>cursor]
        if segment.node is not None and local:
            run=parents.get(segment.node)
            paragraph=parents.get(run)
            if run is not None and paragraph is not None and run.tag==f'{{{A}}}r':
                cuts=sorted({0,len(segment.text),*(n for left,right,_ in local for n in (left,right))})
                index=list(paragraph).index(run)
                for left,right in zip(cuts,cuts[1:]):
                    if right<=left:continue
                    clone=deepcopy(run);clone.find(f'{{{A}}}t').text=segment.text[left:right]
                    entity_type=next((kind for a,b,kind in local if a<right and b>left),None)
                    if entity_type:
                        props=clone.find(f'{{{A}}}rPr')
                        if props is None: props=ET.Element(f'{{{A}}}rPr');clone.insert(0,props)
                        for old in list(props):
                            if old.tag==f'{{{A}}}highlight':props.remove(old)
                        h=ET.SubElement(props,f'{{{A}}}highlight');ET.SubElement(h,f'{{{A}}}srgbClr',val=highlight_fill(entity_type))
                    paragraph.insert(index,clone);index+=1
                paragraph.remove(run)
        cursor=end
    _write_docx_with_xml_parts(source,target,roots)

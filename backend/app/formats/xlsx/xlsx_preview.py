"""Work around the bundled x2t reader's inlineStr index reuse in preview only.
Promote inline rich strings to sharedStrings, preserving values, runs and cell
styles. The user's uploaded original and downloadable redacted files are untouched.
"""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
TYPE='http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings'

def normalize_preview(raw: bytes) -> bytes:
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if sum(info.file_size for info in archive.infolist()) > 256 * 1024 * 1024:
                raise ValueError("Excel 解压后超过 256MB，请拆分文件后预览。")
            changed={}
            shared=ET.fromstring(archive.read('xl/sharedStrings.xml')) if 'xl/sharedStrings.xml' in archive.namelist() else ET.Element(f'{{{NS}}}sst')
            count=len(list(shared));added=0
            for name in archive.namelist():
                if not name.startswith('xl/worksheets/') or not name.endswith('.xml'):continue
                root=ET.fromstring(archive.read(name));touched=False
                for cell in root.iter(f'{{{NS}}}c'):
                    if cell.get('t')!='inlineStr':continue
                    inline=cell.find(f'{{{NS}}}is')
                    if inline is None:continue
                    si=ET.SubElement(shared,f'{{{NS}}}si')
                    si.extend(deepcopy(list(inline)))
                    for child in list(cell):
                        if child.tag in {f'{{{NS}}}is',f'{{{NS}}}v'}:cell.remove(child)
                    cell.set('t','s');ET.SubElement(cell,f'{{{NS}}}v').text=str(count)
                    count+=1;added+=1;touched=True
                if touched:changed[name]=root
            if not added:return raw
            # count is optional; a stale value is less useful than omission.
            shared.attrib.pop('count',None);shared.set('uniqueCount',str(count));changed['xl/sharedStrings.xml']=shared
            relpath='xl/_rels/workbook.xml.rels'
            rels=ET.fromstring(archive.read(relpath)) if relpath in archive.namelist() else ET.Element(f'{{{REL}}}Relationships')
            if not any(node.get('Type')==TYPE for node in rels):
                ids={node.get('Id') for node in rels};n=1
                while f'rId{n}' in ids:n+=1
                ET.SubElement(rels,f'{{{REL}}}Relationship',Id=f'rId{n}',Type=TYPE,Target='sharedStrings.xml')
            changed[relpath]=rels
            types=ET.fromstring(archive.read('[Content_Types].xml'))
            if not any(node.get('PartName')=='/xl/sharedStrings.xml' for node in types):
                ET.SubElement(types,f'{{{CT}}}Override',PartName='/xl/sharedStrings.xml',ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml')
            changed['[Content_Types].xml']=types
            out=BytesIO()
            with ZipFile(out,'w',ZIP_DEFLATED) as target:
                for item in archive.infolist():
                    if item.filename not in changed:target.writestr(item,archive.read(item.filename))
                for name,root in changed.items():target.writestr(name,ET.tostring(root,encoding='utf-8',xml_declaration=True))
            return out.getvalue()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取 Excel 表格：文件已损坏或不是有效的 .xlsx 格式") from exc

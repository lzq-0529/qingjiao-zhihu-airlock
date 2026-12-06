"""Lossless text-only CSV/TSV import: keep leading zeroes, never execute formulas."""
import csv
import io
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_ILLEGAL_XML_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')

def to_xlsx(source: Path, target: Path):
    raw=source.read_bytes()
    encodings=['utf-16'] if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','gb18030']
    for encoding in encodings:
        try: text=raw.decode(encoding);break
        except UnicodeDecodeError: pass
    else: raise ValueError('CSV/TSV 编码无法识别，请另存为 UTF-8。')
    text=_ILLEGAL_XML_CHARS.sub('',text)
    delimiter='\t' if source.suffix.lower()=='.tsv' else ','
    root=ET.Element('worksheet',xmlns=NS);data=ET.SubElement(root,'sheetData')
    count=0
    try:
        rows_iter = list(csv.reader(io.StringIO(text),delimiter=delimiter))
    except csv.Error as exc:
        raise ValueError('CSV/TSV 格式已损坏，无法解析。') from exc
    for row_index,row in enumerate(rows_iter,1):
        element=ET.SubElement(data,'row',r=str(row_index))
        if row_index>1048576 or len(row)>16384: raise ValueError('CSV/TSV 超出 Excel 行列上限，请拆分文件。')
        for col,value in enumerate(row,1):
            count+=1
            if count>200000:raise ValueError('CSV/TSV 超过 20 万单元格，请拆分后处理。')
            letters='';n=col
            while n: n,rem=divmod(n-1,26);letters=chr(65+rem)+letters
            cell=ET.SubElement(element,'c',r=f'{letters}{row_index}',t='inlineStr')
            ET.SubElement(ET.SubElement(cell,'is'),'t',{'{http://www.w3.org/XML/1998/namespace}space':'preserve'}).text=_ILLEGAL_XML_CHARS.sub('',value)
    target.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(target,'w',ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="数据" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml',ET.tostring(root,encoding='utf-8',xml_declaration=True))
    return target

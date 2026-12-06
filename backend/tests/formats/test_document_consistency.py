import base64
import re
import unittest
from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from app.formats.docx.docx_io import extract_docx_redaction_text, restore_docx
from app.formats.xlsx.xlsx_io import redact_xlsx, extract_xlsx_redaction_text, restore_xlsx
from app.domain.models import EntityItem, RedactionMap
from app.domain.restorer import restore_text
from tests.formats.test_text_redaction import _write_xlsx_parts, _write_split_run_docx

class DocumentConsistencyTest(unittest.TestCase):
    def test_excel_model_progress_does_not_reach_100_before_the_last_batch_finishes(self):
        from unittest.mock import patch
        from app.formats.xlsx.xlsx_io import TextBlock, _detect_xlsx_model_batches

        progress = []
        test_case = self

        class FakeRecognizer:
            max_chunk_size = 64

            def detect(self, text):
                if progress:
                    last_progress = progress[-1]
                    test_case.assertLess(last_progress[1], last_progress[2])
                return []

        text = "普通内容"
        with patch("app.formats.xlsx.xlsx_io.report_progress", side_effect=lambda *args: progress.append(args)):
            _detect_xlsx_model_batches(
                FakeRecognizer(),
                text,
                [TextBlock(kind="table_cell", start=0, end=len(text))],
            )

        self.assertEqual(progress[-1][1:], (70, 100, "敏感信息识别完成"))

    def test_repeat_index_matches_non_overlapping_string_find(self):
        from app.recognition.redactor import _repeat_occurrences

        text = "aaaaa/张三张三/aa"
        values = ["aa", "aaa", "张三", "不存在"]
        expected = {}
        for value in values:
            matches = []
            cursor = 0
            while True:
                start = text.find(value, cursor)
                if start < 0:
                    break
                end = start + len(value)
                matches.append((start, end))
                cursor = max(end, start + 1)
            if matches:
                expected[value] = matches
        self.assertEqual(_repeat_occurrences(text, values), expected)

    def test_excel_batches_raner_cells_instead_of_running_one_inference_per_cell(self):
        from unittest.mock import patch
        from app.formats.xlsx.xlsx_io import TextBlock, _detect_xlsx_items

        cells = [f"普通内容{index:03d}" for index in range(100)]
        flat_text = "\n".join(cells)
        blocks = []
        cursor = 0
        for cell in cells:
            blocks.append(TextBlock(kind="table_cell", start=cursor, end=cursor + len(cell)))
            cursor += len(cell) + 1

        class FakeRecognizer:
            max_chunk_size = 64

            def __init__(self):
                self.calls = []

            def detect(self, text):
                self.calls.append(text)
                return []

        recognizer = FakeRecognizer()
        with patch("app.formats.xlsx.xlsx_io.ConfiguredNERRecognizer", return_value=recognizer):
            _detect_xlsx_items(
                flat_text,
                blocks,
                enable_raner=True,
                entity_types=["ORGANIZATION"],
            )

        self.assertLess(len(recognizer.calls), 20)
        self.assertGreater(len(recognizer.calls), 0)
        self.assertTrue(all(len(text) <= recognizer.max_chunk_size for text in recognizer.calls))

    def test_excel_skips_raner_when_only_structured_types_are_selected(self):
        from unittest.mock import patch
        from app.formats.xlsx.xlsx_io import TextBlock, _detect_xlsx_items

        value = "2026年9月1日"
        with patch("app.formats.xlsx.xlsx_io.ConfiguredNERRecognizer") as recognizer:
            _detect_xlsx_items(
                value,
                [TextBlock(kind="table_cell", start=0, end=len(value))],
                enable_raner=True,
                entity_types=["DATE", "MONEY"],
            )

        recognizer.assert_not_called()

    def test_restore_does_not_recursively_replace_original_content(self):
        items = [EntityItem('a', '原文含【电话2】', '【机构1】', 'ORGANIZATION','manual',1,0,9),
                 EntityItem('b', '13800138000', '【电话2】','PHONE','manual',1,10,21)]
        self.assertEqual(restore_text('【机构1】 / 【电话2】', RedactionMap(None, items=items)),
                         '原文含【电话2】 / 13800138000')

    def test_restore_word_preserves_unrelated_runs(self):
        with TemporaryDirectory() as d:
            source, target = Path(d)/'a.docx', Path(d)/'b.docx'
            _write_split_run_docx(source, ['标题', '【电话1】', '结尾'])
            item = EntityItem('a','13800138000','【电话1】','PHONE','manual',1,0,11)
            restore_docx(source, target, RedactionMap(None, items=[item]))
            with ZipFile(target) as z:
                root = ET.fromstring(z.read('word/document.xml'))
                texts = [n.text or '' for n in root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t')]
            self.assertEqual(texts, ['标题','13800138000','结尾'])

    def test_word_restore_gate_includes_headers_and_footers(self):
        from app.services.engine import restore_docx_payload

        with TemporaryDirectory() as d:
            source = Path(d) / "header.docx"
            _write_split_run_docx(source, ["{{电话_0001}}"])
            with ZipFile(source, "a") as archive:
                archive.writestr(
                    "word/header1.xml",
                    (
                        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        "<w:p><w:r><w:t>{{机构_9999}}</w:t></w:r></w:p></w:hdr>"
                    ),
                )
            mapping = RedactionMap(
                None,
                items=[
                    EntityItem(
                        "phone",
                        "13800138000",
                        "{{电话_0001}}",
                        "PHONE",
                        "manual",
                        1,
                        0,
                        13,
                    )
                ],
            )
            with self.assertRaisesRegex(ValueError, "不完整还原稿"):
                restore_docx_payload(
                    {
                        "filename": source.name,
                        "file_base64": base64.b64encode(source.read_bytes()).decode("ascii"),
                        "redaction_map": mapping.to_dict(),
                    }
                )

    def test_word_alias_tokens_restore_each_original_occurrence(self):
        with TemporaryDirectory() as d:
            source, target = Path(d)/'a.docx', Path(d)/'b.docx'
            _write_split_run_docx(source, ['【机构14】', '与', '【机构14】'])
            items = [
                EntityItem('a','中信信托','【机构14】','ORGANIZATION','test',1,0,4),
                EntityItem('b','信智协同','【机构14】','ORGANIZATION','test',1,5,9),
            ]
            restore_docx(source, target, RedactionMap(None, items=items))
            self.assertEqual(extract_docx_redaction_text(target), '中信信托与信智协同\n')

    def test_excel_alias_tokens_restore_each_original_occurrence(self):
        with TemporaryDirectory() as d:
            source, target = Path(d)/'a.xlsx', Path(d)/'b.xlsx'
            _write_xlsx_parts(
                source,
                shared_strings=['【机构14】'],
                sheet_rows=[
                    '<row r="1"><c r="A1" t="s"><v>0</v></c></row>',
                    '<row r="2"><c r="A2" t="s"><v>0</v></c></row>',
                ],
            )
            items = [
                EntityItem('a','中信信托','【机构14】','ORGANIZATION','test',1,0,4),
                EntityItem('b','信智协同','【机构14】','ORGANIZATION','test',1,5,9),
            ]
            restore_xlsx(source, target, RedactionMap(None, items=items))
            self.assertEqual(extract_xlsx_redaction_text(target), '中信信托\n信智协同\n')

    def test_invalid_or_blank_mapping_rejected_on_export(self):
        from app.formats.docx.docx_io import export_redacted_docx
        with TemporaryDirectory() as d:
            source, target = Path(d)/'a.docx', Path(d)/'b.docx'
            _write_split_run_docx(source, ['张三'])
            for original, token in [('李四','【人名1】'), ('张三','')]:
                item = EntityItem('a',original,token,'PERSON','manual',1,0,2)
                with self.assertRaises(ValueError): export_redacted_docx(source,target,RedactionMap(None,items=[item]))

    def test_highlight_keeps_all_word_text_when_one_run_has_multiple_nodes(self):
        from app.formats.docx.docx_io import highlight_docx
        from tests.formats.test_text_redaction import _write_docx_document
        with TemporaryDirectory() as d:
            source, target = Path(d)/'a.docx', Path(d)/'b.docx'
            _write_docx_document(source, '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>前文张三</w:t><w:tab/><w:t>后文李四结束</w:t></w:r></w:p></w:body></w:document>')
            text=extract_docx_redaction_text(source)
            items=[EntityItem(str(i),v,'【人名1】','PERSON','manual',1,text.index(v),text.index(v)+len(v)) for i,v in enumerate(['张三','李四'])]
            highlight_docx(source,target,items)
            self.assertEqual(extract_docx_redaction_text(target),text)
            with ZipFile(target) as z:
                root=ET.fromstring(z.read('word/document.xml'))
                self.assertEqual(len(list(root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tab'))),1)

    def test_excel_exports_include_both_highlight_copies(self):
        import base64
        from app.services.engine import redact_xlsx_payload, export_redacted_xlsx_payload
        with TemporaryDirectory() as d:
            source=Path(d)/'a.xlsx'
            styles = f'''<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
              <fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
              <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
              <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
              <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
              <cellXfs count="2">
                <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
                <xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
              </cellXfs>
              <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
            </styleSheet>'''
            _write_xlsx_parts(
                source,
                shared_strings=['机构名称','清交科技有限公司','电话','13800138000','日期'],
                sheet_rows=[
                    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>2</v></c><c r="C1" t="s"><v>4</v></c></row>',
                    '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" t="s"><v>3</v></c><c r="C2" s="1"><v>46258</v></c></row>',
                ],
                styles_xml=styles,
            )
            payload={'filename':'a.xlsx','file_base64':base64.b64encode(source.read_bytes()).decode(),'entity_types':['ORGANIZATION','PHONE']}
            result=redact_xlsx_payload(payload)
            self.assertIn('2026-08-24', result['source_text'])
            self.assertEqual(result['highlight_version'], 'pastel-fill-v2')
            for side in ['original','redacted']:
                self.assertTrue(result[f'highlight_{side}_base64'])
            with ZipFile(BytesIO(base64.b64decode(result['highlight_original_base64']))) as z:
                style_xml = z.read('xl/styles.xml').decode()
                self.assertIn('FFDDEBFF', style_xml)
                self.assertIn('FFD1FAE5', style_xml)
                sheet = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
                marked_styles = {
                    cell.get('s')
                    for cell in sheet.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c')
                    if cell.get('r') in {'A2', 'B2'}
                }
                self.assertEqual(len(marked_styles), 2)
                run_colors = sheet.findall(
                    './/{http://schemas.openxmlformats.org/spreadsheetml/2006/main}rPr/'
                    '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}color'
                )
                self.assertEqual(run_colors, [])
            organization = next(item for item in result['redaction_map']['items'] if item['entity_type'] == 'ORGANIZATION')
            organization['redacted_text']='【机构99】'
            refreshed=export_redacted_xlsx_payload({**payload,'redaction_map':result['redaction_map']})
            target=Path(d)/'highlight.xlsx';target.write_bytes(base64.b64decode(refreshed['highlight_redacted_base64']))
            self.assertIn('【机构99】',extract_xlsx_redaction_text(target))

    def test_review_decisions_survive_recognition(self):
        from app.domain.review_state import reconcile
        a=EntityItem('a','张三','【人名9】','PERSON','manual',1,0,2,confirmed=True).to_dict()
        b=EntityItem('b','李四','【人名2】','PERSON','regex',1,3,5).to_dict()
        result=reconcile('张三和李四',{'items':[{**a,'redacted_text':'【人名1】','confirmed':False},b]}, {'items':[a],'exclusions':[b]})
        self.assertEqual(len(result['items']),1)
        self.assertEqual(result['items'][0]['redacted_text'],'【人名9】')
        self.assertTrue(result['items'][0]['confirmed'])

    def test_structured_identifiers_keep_all_digits_and_prefixes(self):
        from app.recognition.redactor import detect_entities
        cases = [('手机：+86 138 0013 8000','+86 138 0013 8000','PHONE'),
                 ('电话：１３８００１３８０００','１３８００１３８０００','PHONE'),
                 ('银行卡号：6222 0260 0670 5354 217','6222 0260 0670 5354 217','BANK_ACCOUNT'),
                 ('身份证号：110101 19900101 1234','110101 19900101 1234','ID_CARD')]
        for text,value,kind in cases:
            with self.subTest(value=value):
                items=detect_entities(text)
                self.assertIn((value,kind),[(x.original_text,x.entity_type) for x in items])
                for x in items: self.assertEqual(text[x.start:x.end], x.original_text)

class AdditionalFormatContractTest(unittest.TestCase):
    def test_csv_keeps_leading_zeroes_and_does_not_execute_formula(self):
        from app.formats.xlsx.delimited_io import to_xlsx
        from app.formats.xlsx.xlsx_io import read_xlsx_document
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/'data.csv';target=Path(tmp)/'data.xlsx'
            source.write_text('机构名称,银行账号,备注\n测试公司,001234567890,=1+1\n',encoding='utf-8-sig')
            to_xlsx(source,target)
            text,_=read_xlsx_document(target)
            self.assertIn('001234567890',text)
            self.assertIn('=1+1',text)
            with ZipFile(target) as z:self.assertNotIn(b'<f>',z.read('xl/worksheets/sheet1.xml'))

    def test_explicit_empty_map_does_not_use_global_lexicon(self):
        from app.domain.lexicon import restore_mapping
        from unittest.mock import patch
        with patch('app.domain.lexicon.get_lexicon') as global_lexicon:
            self.assertEqual(restore_mapping(RedactionMap(source_file='document')), {})
            global_lexicon.assert_not_called()

    def test_image_frames_are_preserved_in_pdf(self):
        from PIL import Image
        from app.formats.image.image_io import image_pdf
        import io,fitz
        out=io.BytesIO();im=Image.new('RGB',(40,30),'white')
        im.save(out,format='TIFF',save_all=True,append_images=[im])
        pdf,_=image_pdf(out.getvalue())
        with fitz.open(stream=pdf,filetype='pdf') as d:self.assertEqual(len(d),2)

    def test_pptx_roundtrip_and_exact_highlight(self):
        from app.formats.pptx.pptx_io import extract_pptx_text,export_pptx,restore_pptx,highlight_pptx,A
        with TemporaryDirectory() as tmp:
            source,target,restored,highlighted=[Path(tmp)/n for n in ['a.pptx','b.pptx','c.pptx','h.pptx']]
            with ZipFile(source,'w') as z:
                z.writestr('ppt/slides/slide1.xml',f'<root xmlns:a="{A}"><a:p><a:r><a:t>前文张三电话13800138000后文</a:t></a:r></a:p></root>')
            text=extract_pptx_text(source)
            person=EntityItem('p','张三','【人名1】','PERSON','manual',1,text.index('张三'),text.index('张三')+2)
            phone=EntityItem('t','13800138000','【电话1】','PHONE','manual',1,text.index('13800138000'),text.index('13800138000')+11)
            mapping=RedactionMap(source_file='a.pptx',items=[person,phone])
            export_pptx(source,target,mapping);self.assertNotIn('张三',extract_pptx_text(target))
            restore_pptx(target,restored,mapping);self.assertEqual(extract_pptx_text(restored),text)
            highlight_pptx(source,highlighted,[person,phone])
            with ZipFile(highlighted) as z:
                root=ET.fromstring(z.read('ppt/slides/slide1.xml'))
                marked=[
                    (
                        r.find(f'{{{A}}}t').text,
                        r.find(f'{{{A}}}rPr/{{{A}}}highlight/{{{A}}}srgbClr').get('val'),
                    )
                    for r in root.iter(f'{{{A}}}r')
                    if r.find(f'{{{A}}}rPr/{{{A}}}highlight') is not None
                ]
            self.assertEqual(marked,[('张三','FFF3BF'),('13800138000','D1FAE5')])

    def test_redacted_xlsx_does_not_keep_unused_original_shared_strings(self):
        with TemporaryDirectory() as tmp:
            source,target=Path(tmp)/'a.xlsx',Path(tmp)/'b.xlsx'
            _write_xlsx_parts(source,shared_strings=['机构名称','隐私科技有限公司'],sheet_rows=['<row r="1"><c r="A1" t="s"><v>0</v></c></row>','<row r="2"><c r="A2" t="s"><v>1</v></c></row>'])
            redact_xlsx(source,target,entity_types=['ORGANIZATION'])
            with ZipFile(target) as z:
                for name in z.namelist():
                    if name.endswith('.xml'):self.assertNotIn('隐私科技有限公司',z.read(name).decode())

    def test_ner_chunk_boundary_does_not_cut_organization(self):
        from app.recognition.ner.pipeline import ModelScopeRaNERRecognizer
        name='星河工程研究中心';text='甲'*18+name+'乙'*20
        recognizer=object.__new__(ModelScopeRaNERRecognizer)
        recognizer.max_chunk_size=24;recognizer.threshold=.5
        def predict(chunk):
            pos=chunk.find(name)
            return {'output':[] if pos<0 else [{'start':pos,'end':pos+len(name),'type':'organization','prob':.99}]}
        recognizer.pipeline=predict
        self.assertIn(name,[x.original_text for x in recognizer.detect(text)])

    def test_raner_recovers_when_tokenizer_expands_a_character_chunk_past_model_limit(self):
        from app.recognition.ner.pipeline import ModelScopeRaNERRecognizer
        name = '星河工程研究中心'
        text = '甲乙丙丁' + name + '戊己庚辛'
        recognizer = object.__new__(ModelScopeRaNERRecognizer)
        recognizer.max_chunk_size = 450
        recognizer.threshold = .5

        def predict(chunk):
            if len(chunk) > 10:
                raise RuntimeError(
                    'The size of tensor a (512) must match the size of tensor b (516) '
                    'at non-singleton dimension 3'
                )
            pos = chunk.find(name)
            return {'output': [] if pos < 0 else [
                {'start': pos, 'end': pos + len(name), 'type': 'organization', 'prob': .99}
            ]}

        recognizer.pipeline = predict
        self.assertIn(name, [item.original_text for item in recognizer.detect(text)])

    def test_random_serial_is_not_a_credit_code_and_invalid_ip_is_not_an_ip(self):
        from app.recognition.redactor import detect_entities
        for text,kind in [('订单编号 ABCDEFGHIJKLMNOPQR','SOCIAL_CREDIT_CODE'),('版本号 999.888.777.666','IP')]:
            self.assertFalse([x for x in detect_entities(text) if x.entity_type==kind])

    def test_organization_boundary_drops_narrative_prefix_and_keeps_legal_form(self):
        from app.recognition.redactor import detect_entities
        texts = [
            (
                '褚明川坐在深圳湾畔资产管理有限公司的小会议室。',
                '深圳湾畔资产管理有限公司',
            ),
            (
                '桌上摊开的是青禾律师事务所（上海）特殊普通合伙给委托人做的备忘。',
                '青禾律师事务所（上海）特殊普通合伙',
            ),
        ]
        for text, expected in texts:
            organizations = [
                item.original_text
                for item in detect_entities(text)
                if item.entity_type == 'ORGANIZATION'
            ]
            self.assertIn(expected, organizations)
            self.assertFalse(any(value != expected and expected in value for value in organizations))

    def test_compound_surname_model_fragment_expands_to_complete_person(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items
        text = '调度室里，令狐听雪夹杂着口音念出箱号。'
        start = text.index('令狐')
        item = EntityItem(
            id='raner-person',
            original_text='令狐',
            redacted_text='',
            entity_type='PERSON',
            source='modelscope-raner',
            confidence=.99,
            start=start,
            end=start + 2,
        )
        _, redaction_map = redact_text_with_items(text, [item])
        self.assertEqual(redaction_map.items[0].original_text, '令狐听雪')

    def test_model_person_absorbs_missing_first_compound_surname_character(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items
        text = '文化园的校对夜班。长孙景行把日期改成脚注。'
        start = text.index('孙景行')
        item = EntityItem(
            id='raner-person',
            original_text='孙景行',
            redacted_text='',
            entity_type='PERSON',
            source='modelscope-raner',
            confidence=.99,
            start=start,
            end=start + len('孙景行'),
        )
        _, redaction_map = redact_text_with_items(text, [item])
        self.assertEqual(redaction_map.items[0].original_text, '长孙景行')

    def test_repeated_model_entity_is_completed_for_the_same_cell_context(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "信稳盈3M72期\n信稳盈（封闭式）\n信稳盈"
        starts = [match.start() for match in re.finditer("信稳盈", text)]
        detected = [
            EntityItem(
                id=f"raner-org-{index}",
                original_text="信稳盈",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.4,
                start=start,
                end=start + len("信稳盈"),
            )
            for index, start in enumerate((starts[0], starts[1]), start=1)
        ]

        _, redaction_map = redact_text_with_items(text, detected)

        matches = [
            item for item in redaction_map.items if item.original_text == "信稳盈"
        ]
        self.assertEqual([item.start for item in matches], starts)
        self.assertEqual(len({item.redacted_text for item in matches}), 1)

    def test_field_value_covers_its_other_occurrences(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "联系人：张三丰\n验收由张三丰负责，张三丰签字确认。\n甲方（盖章）：北京示范科技有限公司\n本合同由北京示范科技有限公司履行。"
        person = EntityItem(
            id="field-person",
            original_text="张三丰",
            redacted_text="",
            entity_type="PERSON",
            source="contract-field",
            confidence=0.95,
            start=text.index("张三丰"),
            end=text.index("张三丰") + 3,
        )
        org_start = text.index("北京示范科技有限公司")
        org = EntityItem(
            id="field-org",
            original_text="北京示范科技有限公司",
            redacted_text="",
            entity_type="ORGANIZATION",
            source="table-header",
            confidence=0.95,
            start=org_start,
            end=org_start + len("北京示范科技有限公司"),
        )

        redacted, redaction_map = redact_text_with_items(text, [person, org])

        self.assertNotIn("张三丰", redacted)
        self.assertNotIn("北京示范科技有限公司", redacted)
        self.assertEqual(
            len({item.redacted_text for item in redaction_map.items if item.original_text == "张三丰"}),
            1,
        )

    def test_identifier_repeats_except_inside_a_longer_number(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "电话：{13812345678}\n请回拨13812345678\\\\\n账号：6213812345678900"
        start = text.index("13812345678")
        item = EntityItem(
            id="field-phone",
            original_text="13812345678",
            redacted_text="",
            entity_type="PHONE",
            source="contract-field",
            confidence=0.95,
            start=start,
            end=start + 11,
        )

        redacted, redaction_map = redact_text_with_items(text, [item], entity_types=["PHONE"])

        phones = [entry.start for entry in redaction_map.items if entry.original_text == "13812345678"]
        self.assertEqual(phones, [start, text.index("13812345678", start + 1)])
        self.assertIn("6213812345678900", redacted)

    def test_a_span_holding_one_value_twice_is_split(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "甲方（盖章）：北京示范科技有限公司北京示范科技有限公司"
        value = "北京示范科技有限公司" * 2
        start = text.index(value)
        item = EntityItem(
            id="raner-org",
            original_text=value,
            redacted_text="",
            entity_type="ORGANIZATION",
            source="modelscope-raner",
            confidence=0.9,
            start=start,
            end=start + len(value),
        )

        _, redaction_map = redact_text_with_items(text, [item])

        orgs = [entry for entry in redaction_map.items if entry.entity_type == "ORGANIZATION"]
        self.assertEqual([entry.original_text for entry in orgs], ["北京示范科技有限公司"] * 2)
        self.assertEqual(len({entry.redacted_text for entry in orgs}), 1)

    def test_placeholder_like_field_value_is_not_spread(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "联系人：某某某\n备注：某某某待补充"
        item = EntityItem(
            id="field-person",
            original_text="某某某",
            redacted_text="",
            entity_type="PERSON",
            source="contract-field",
            confidence=0.95,
            start=4,
            end=7,
        )

        _, redaction_map = redact_text_with_items(text, [item])

        self.assertLessEqual(len(redaction_map.items), 1)

    def test_repeated_model_entity_does_not_expand_into_a_different_word_context(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items

        text = "中信3号\n中信证券"
        item = EntityItem(
            id="raner-org",
            original_text="中信",
            redacted_text="",
            entity_type="ORGANIZATION",
            source="modelscope-raner",
            confidence=0.6,
            start=0,
            end=2,
        )

        _, redaction_map = redact_text_with_items(text, [item])

        self.assertEqual(
            [(entry.start, entry.original_text) for entry in redaction_map.items],
            [(0, "中信")],
        )

    def test_model_organization_drops_address_before_walking_narrative(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items
        text = '端木衡宇从深圳市南山区科技园南区科苑路15号科兴科学园步行去复旦大学附属中山医院。'
        value = '深圳市南山区科技园南区科苑路15号科兴科学园步行去复旦大学附属中山医院'
        start = text.index(value)
        item = EntityItem(
            id='raner-org',
            original_text=value,
            redacted_text='',
            entity_type='ORGANIZATION',
            source='modelscope-raner',
            confidence=.99,
            start=start,
            end=start + len(value),
        )
        _, redaction_map = redact_text_with_items(text, [item])
        self.assertEqual(redaction_map.items[0].original_text, '复旦大学附属中山医院')

    def test_compound_surname_person_is_not_left_as_model_organization(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items
        text = '值班记录里，东方既白先记了设备编号。'
        start = text.index('东方既白')
        item = EntityItem(
            id='raner-org',
            original_text='东方既白',
            redacted_text='',
            entity_type='ORGANIZATION',
            source='modelscope-raner',
            confidence=.99,
            start=start,
            end=start + 4,
        )
        _, redaction_map = redact_text_with_items(text, [item])
        self.assertEqual(redaction_map.items[0].entity_type, 'PERSON')

    def test_model_organization_absorbs_adjacent_municipality_prefix(self):
        from app.domain.models import EntityItem
        from app.recognition.redactor import redact_text_with_items
        text = '法院回证上，重庆两江新区建设发展集团被写成委托方。'
        start = text.index('两江新区')
        value = '两江新区建设发展集团'
        item = EntityItem(
            id='raner-org',
            original_text=value,
            redacted_text='',
            entity_type='ORGANIZATION',
            source='modelscope-raner',
            confidence=.99,
            start=start,
            end=start + len(value),
        )
        _, redaction_map = redact_text_with_items(text, [item])
        self.assertEqual(redaction_map.items[0].original_text, '重庆' + value)

    def test_labelled_credit_code_with_ocr_typo_remains_sensitive(self):
        from app.recognition.redactor import detect_entities
        value='91110108MA01O1234I'
        self.assertIn(value,[x.original_text for x in detect_entities('统一社会信用代码：'+value) if x.entity_type=='SOCIAL_CREDIT_CODE'])
        short_label_value = '91500103MA7Q1R3S5T'
        self.assertIn(
            short_label_value,
            [
                x.original_text
                for x in detect_entities(
                    '纸上记录信用代码'
                    + short_label_value
                    + '、91320505MA9Y3Z5A7B；随后归档'
                )
                if x.entity_type == 'SOCIAL_CREDIT_CODE'
            ],
        )
        self.assertIn(
            '91320505MA9Y3Z5A7B',
            [
                x.original_text
                for x in detect_entities(
                    '纸上记录信用代码'
                    + short_label_value
                    + '、91320505MA9Y3Z5A7B；随后归档'
                )
                if x.entity_type == 'SOCIAL_CREDIT_CODE'
            ],
        )

    def test_excel_preview_normalization_preserves_each_cell_and_rich_text(self):
        from app.formats.xlsx.xlsx_preview import normalize_preview,NS
        with TemporaryDirectory() as tmp:
            source,target=Path(tmp)/'inline.xlsx',Path(tmp)/'shared.xlsx'
            _write_xlsx_parts(source,shared_strings=[],sheet_rows=['<row r="1"><c r="A1" t="inlineStr"><is><t>机构名称</t></is></c></row>','<row r="2"><c r="A2" t="inlineStr"><is><r><rPr><b/></rPr><t>清交</t></r><r><t>科技</t></r></is></c></row>','<row r="3"><c r="A3" t="inlineStr"><is><t>测试市政</t></is></c></row>'])
            result=normalize_preview(source.read_bytes());target.write_bytes(result)
            self.assertEqual(extract_xlsx_redaction_text(source),extract_xlsx_redaction_text(target))
            with ZipFile(target) as z:
                root=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
                indexes=[c.find(f'{{{NS}}}v').text for c in root.iter(f'{{{NS}}}c')]
                self.assertEqual(len(set(indexes)),3)
                self.assertIsNotNone(ET.fromstring(z.read('xl/sharedStrings.xml')).find(f'.//{{{NS}}}b'))
            self.assertEqual(normalize_preview(result),result)

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from openpyxl import Workbook
from docx import Document
from pptx import Presentation
from folio.extract import extract,ocr_passages

class FormatTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory();self.addCleanup(root.cleanup);self.root=Path(root.name)
    def test_formula_without_cached_value_still_searchable(self):
        path=self.root/'수식.xlsx';book=Workbook();sheet=book.active
        sheet.append(['합계']);sheet.append(['=100+50']);book.save(path)
        p=extract(path,path.name)[0][-1]
        self.assertIn('A2',p.locator);self.assertIn('=100+50',p.text);self.assertIn('결과 없음',p.text)
    def test_slide_paragraph_and_hwpx(self):
        word=Document();word.add_paragraph('학교 과제');word.save(self.root/'word.docx')
        ppt=Presentation();slide=ppt.slides.add_slide(ppt.slide_layouts[5]);slide.shapes.title.text='발표 자료';ppt.save(self.root/'slide.pptx')
        with zipfile.ZipFile(self.root/'note.hwpx','w') as z:z.writestr('Contents/section0.xml','<root><p><t>한글 메모</t></p></root>')
        for name,locator in [('word.docx','1단락'),('slide.pptx','슬라이드 1'),('note.hwpx','section0')]:
            with self.subTest(name=name):self.assertIn(locator,extract(self.root/name,name)[0][0].locator)

    def test_office_extractors_keep_explicit_line_breaks(self):
        expected='첫째 줄\n둘째 줄\n셋째 줄'
        doc=Document()
        doc.add_paragraph(expected)
        doc.save(self.root/'lines.docx')
        ppt=Presentation()
        slide=ppt.slides.add_slide(ppt.slide_layouts[5])
        slide.shapes.title.text='첫째 줄\v둘째 줄\n셋째 줄'
        ppt.save(self.root/'lines.pptx')
        with zipfile.ZipFile(self.root/'lines.hwpx','w') as archive:
            archive.writestr('Contents/section0.xml',
                '<root><p><run><t>첫째 줄<lineBreak/>둘째 줄</t><lineBreak/><t>셋째 줄</t></run></p></root>')
        for name in ('lines.docx','lines.pptx','lines.hwpx'):
            with self.subTest(name=name):
                parts,warnings=extract(self.root/name,name)
                self.assertEqual(warnings,[])
                self.assertEqual(parts[0].text,expected)

    def test_plain_text_keeps_blank_lines_without_adding_search_chunks(self):
        path=self.root/'lines.c'
        path.write_bytes('첫째 줄\r\n\r\n\t셋째 줄\r\n'.encode('utf-8'))
        parts,warnings=extract(path,path.name)
        self.assertEqual(warnings,[])
        self.assertEqual([(p.locator,p.text) for p in parts],[('1행','첫째 줄'),('3행','\n\t셋째 줄')])
    def test_picture_without_text_still_has_visual_source(self):
        from unittest.mock import patch
        from PIL import Image
        path=self.root/'diagram.png';Image.new('RGB',(10,10),'white').save(path)
        with patch('folio.extract.shutil.which',return_value=None):parts,warnings=extract(path,path.name)
        self.assertFalse(warnings)
        self.assertEqual(parts[0].locator,'이미지')

    def test_graphic_only_pdf_page_retains_a_source_locator(self):
        from pypdf import PdfWriter
        from unittest.mock import patch
        writer=PdfWriter();writer.add_blank_page(width=100,height=100);path=self.root/'graphic.pdf'
        with path.open('wb') as f:writer.write(f)
        with patch('folio.extract.shutil.which',return_value=None):parts,warnings=extract(path,path.name)
        self.assertFalse(warnings)
        self.assertEqual(parts[0].locator,'1쪽')
        self.assertIn('원본',parts[0].text)

    def test_image_only_slide_retains_a_source_locator(self):
        ppt=Presentation();ppt.slides.add_slide(ppt.slide_layouts[6]);path=self.root/'visual.pptx';ppt.save(path)
        parts,warnings=extract(path,path.name)
        self.assertFalse(warnings)
        self.assertIn('슬라이드 1',parts[0].locator)

    def test_large_text_extracts_beyond_four_megabytes_and_long_lines(self):
        path=self.root/'large.txt'
        path.write_text('a'*(4*1024*1024+50)+'\n끝부분을 검색합니다',encoding='utf-8')
        parts,warnings=extract(path,path.name)
        self.assertTrue(any('끝부분을 검색합니다' in p.text for p in parts))
        self.assertGreater(sum(len(p.text) for p in parts),4*1024*1024)
        self.assertFalse(any('4 MB' in w for w in warnings))
    def test_korean_legacy_encoding_after_large_ascii_prefix(self):
        path=self.root/'legacy.txt'
        path.write_bytes(b'a'*5000+'\n한글 내용'.encode('cp949'))
        parts,_=extract(path,path.name)
        self.assertTrue(any('한글 내용' in p.text for p in parts))
    def test_source_files_are_read_as_text_with_line_locations(self):
        for name,encoding in [('code.c','utf-8'),('header.h','cp949'),('module.py','utf-8'),('main.cpp','utf-8')]:
            with self.subTest(name=name):
                path=self.root/name
                path.write_bytes('// 한글 설명\nint value = 42;\n'.encode(encoding))
                parts,warnings=extract(path,name)
                self.assertEqual(warnings,[])
                self.assertEqual([(p.locator,p.text) for p in parts],[('1행','// 한글 설명'),('2행','int value = 42;')])

    def test_binary_disguised_as_source_is_not_indexed(self):
        path=self.root/'binary.c';path.write_bytes(b'hello\x00binary')
        parts,warnings=extract(path,path.name)
        self.assertEqual(parts,[])
        self.assertTrue(warnings)

    def test_pdf_garbled_korean_uses_better_poppler_text(self):
        from folio.extract import choose_pdf_text
        broken='Labeling '+('ӝೞܻ' * 10)
        decoded='영상 분할의 연결 성분을 판별합니다.'
        self.assertEqual(choose_pdf_text(broken,decoded),(decoded,False))
        self.assertEqual(choose_pdf_text(broken,''),(broken,True))
        self.assertEqual(choose_pdf_text('정상적인 한글 문장입니다.','다른 글'),('정상적인 한글 문장입니다.',False))

    def test_pdf_text_with_nul_is_cleaned_and_reported(self):
        from unittest.mock import patch
        from folio.domain import Passage
        path=self.root/'sample.pdf';path.write_bytes(b'%PDF-fixture')
        with patch('folio.extract.pdf',return_value=[Passage('1쪽','before\x00after')]):
            parts,warnings=extract(path,path.name)
        self.assertEqual(parts[0].text,'beforeafter')
        self.assertTrue(warnings)

    def test_pdf_nul_uses_alternative_extraction_without_nul(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from folio.extract import pdf_pages
        class Page:
            def extract_text(self,visitor_text=None):
                return '정상\x00 문장'
        with patch('folio.extract.subprocess.run',return_value=SimpleNamespace(stdout='정상 문장'.encode())):
            warnings=[]
            passages=list(pdf_pages(self.root/'sample.pdf',SimpleNamespace(pages=[Page()]),warnings))
        self.assertEqual(passages[0].text,'정상 문장')
        self.assertEqual(warnings,[])

    def test_image_words_grouped_by_line_with_pixel_bounds(self):
        tsv='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t20\t10\t40\t20\t94\t리필\n5\t1\t1\t1\t1\t2\t70\t12\t40\t20\t89\t제품'
        p=ocr_passages(tsv)[0]
        self.assertEqual(p.text,'리필 제품')
        self.assertIn('20,10,90,22',p.locator)


class QaTextExtraction(unittest.TestCase):
    def test_pdf_repeated_mapping_artifact_selects_clean_alternative(self):
        from folio.extract import choose_pdf_text
        broken='문제堺정의와堺타당성堺분석 및 일정堺계획'
        clean='문제 정의와 타당성 분석 및 일정 계획'
        self.assertEqual(choose_pdf_text(broken,clean),(clean,False))
        self.assertEqual(choose_pdf_text(broken,''),(broken,True))
        self.assertEqual(choose_pdf_text('경계 한자 堺 설명','다른 내용'),('경계 한자 堺 설명',False))

    def test_hwp_inline_controls_do_not_leak_as_text(self):
        import struct
        from folio.extract import decode_hwp_paragraph
        control=lambda code,payload:struct.pack('<H12sH',code,payload,code)
        raw=control(2,b'dces')+'본문'.encode('utf-16le')+control(9,b'')+'내용'.encode('utf-16le')+control(11,b' lbt')+b'\r\0'
        self.assertEqual(decode_hwp_paragraph(raw),'본문 내용')
        self.assertEqual(decode_hwp_paragraph(control(11,b' lbt')+b'\r\0'),'')
        with self.assertRaises(ValueError):decode_hwp_paragraph(control(11,b' lbt')[:-2])

    def test_hwp_preserves_line_break_inside_paragraph(self):
        from folio.extract import decode_hwp_paragraph
        self.assertEqual(decode_hwp_paragraph('첫째 줄\n둘째 줄\r'.encode('utf-16le')),'첫째 줄\n둘째 줄')

    def test_pdf_short_corrupted_labels_accept_clean_poppler_text(self):
        from folio.extract import choose_pdf_text
        for broken,clean in [('Shape(ഋక೟)','Shape(형태학)'),('ஜध(Erosion)','침식(Erosion)')]:
            with self.subTest(broken=broken):
                self.assertEqual(choose_pdf_text(broken,clean),(clean,False))
                self.assertEqual(choose_pdf_text(broken,broken),(broken,True))

    def test_pdf_legitimate_foreign_scripts_do_not_trigger_repair(self):
        from folio.extract import choose_pdf_text
        text='தமிழ் भाषा తెలుగు العربية русский · 번역 참고'
        self.assertEqual(choose_pdf_text(text,'한글로 잘못 대체된 문장'),(text,False))

    def test_pdf_unmapped_korean_font_triggers_comparison_for_short_labels(self):
        from folio.extract import choose_pdf_text, _unmapped_korean_font
        font={'/Subtype':'/Type0','/Encoding':'/Identity-H','/BaseFont':'/Fixture+AppleSDGothicNeo'}
        self.assertTrue(_unmapped_korean_font(font))
        self.assertFalse(_unmapped_korean_font({**font,'/ToUnicode':'present'}))
        self.assertFalse(_unmapped_korean_font({**font,'/BaseFont':'/Other'}))
        self.assertEqual(choose_pdf_text('҃҅ Ѩ୹','경계 검출',suspect_font=True),('경계 검출',False))
        self.assertEqual(choose_pdf_text('҃҅ Ѩ୹','',suspect_font=True),('҃҅ Ѩ୹',True))

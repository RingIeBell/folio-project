import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from folio.extract import extract

class EmbeddedImageTextTests(unittest.TestCase):
    def test_slide_keeps_capture_as_image_and_extracts_authored_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);picture=root/'capture.png';Image.new('RGB',(80,80),'white').save(picture)
            deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[5]);slide.shapes.title.text='직접 작성한 설명';slide.shapes.add_picture(str(picture),0,0,width=Inches(1));path=root/'자료.pptx';deck.save(path);original=path.read_bytes();calls=[]
            
            with patch('folio.extract.ocr',side_effect=AssertionError('캡처 OCR 금지')):passages,warnings=extract(path,path.name)
            self.assertFalse(calls);self.assertTrue(any('직접 작성한 설명' in p.text for p in passages));self.assertFalse(any('캡처의 버튼 글자' in p.text for p in passages));self.assertEqual(path.read_bytes(),original);self.assertFalse(warnings)

    def test_image_only_slide_keeps_visual_locator_without_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);picture=root/'capture.png';Image.new('RGB',(80,80),'white').save(picture)
            deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[6]);slide.shapes.add_picture(str(picture),0,0,width=Inches(1));path=root/'자료.pptx';deck.save(path);calls=[]
            
            with patch('folio.extract.ocr',side_effect=AssertionError('캡처 OCR 금지')):parts,warnings=extract(path,path.name)
            self.assertFalse(calls);self.assertEqual(len(parts),1);self.assertEqual(parts[0].locator,'슬라이드 1 · 시각 자료');self.assertFalse(warnings)

    def test_pdf_capture_is_not_ocr_but_authored_text_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'x.pdf';path.write_bytes(b'%PDF-sample');original=path.read_bytes();calls=[]
            page=SimpleNamespace(extract_text=lambda **_options:'기존 설명',images=[SimpleNamespace(data=b'capture')]);fake=SimpleNamespace(is_encrypted=False,pages=[page])
            with patch('pypdf.PdfReader',return_value=fake),patch('folio.extract.ocr',side_effect=AssertionError('캡처 OCR 금지')):parts,warnings=extract(path,path.name)
            self.assertFalse(calls);self.assertEqual([p.text for p in parts],['기존 설명']);self.assertEqual(path.read_bytes(),original);self.assertFalse(warnings)

    def test_scanned_pdf_page_retains_ocr_of_authored_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'x.pdf';path.write_bytes(b'%PDF-sample');page=SimpleNamespace(extract_text=lambda **_options:'',images=[]);fake=SimpleNamespace(is_encrypted=False,pages=[page])
            with patch('pypdf.PdfReader',return_value=fake),patch('folio.extract.shutil.which',return_value='/tool'),patch('folio.extract.subprocess.run'),patch('folio.extract.ocr',return_value='스캔된 설명 본문'):
                parts,warnings=extract(path,path.name)
            self.assertEqual([p.text for p in parts],['스캔된 설명 본문']);self.assertFalse(warnings)

    def test_embedded_hwpx_preserves_visual_markers_without_image_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'자료.hwpx';a=io.BytesIO();Image.new('RGB',(30,30),'white').save(a,'PNG');b=io.BytesIO();Image.new('RGB',(30,30),'blue').save(b,'PNG')
            with zipfile.ZipFile(path,'w') as z:z.writestr('Contents/section0.xml','<root><p><t>본문 설명</t></p></root>');z.writestr('BinData/a.png',a.getvalue());z.writestr('BinData/b.png',b.getvalue())
            original=path.read_bytes();calls=[];
            with patch('folio.extract.ocr',side_effect=AssertionError('캡처 OCR 금지')):parts,warnings=extract(path,path.name)
            self.assertFalse(calls);self.assertEqual(len([p for p in parts if p.locator.startswith('내부 그림 ')]),2);self.assertTrue(any(p.text=='본문 설명' for p in parts));self.assertEqual(path.read_bytes(),original);self.assertFalse(warnings)

    def test_standalone_capture_keeps_original_without_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'capture.png';Image.new('RGB',(20,20),'blue').save(path);original=path.read_bytes()
            with patch('folio.extract.subprocess.run',side_effect=AssertionError('capture OCR must not run')):parts,warnings=extract(path,path.name)
            self.assertEqual(parts[0].text,'[원본 이미지가 보관되어 있습니다.]');self.assertEqual(path.read_bytes(),original);self.assertFalse(warnings)

    def test_original_image_marker_does_not_match_content_search(self):
        from folio.bootstrap import assemble
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'img.png';Image.new('RGB',(20,20),'blue').save(path);lib=assemble(root/'data','sqlite:///'+(root/'db').as_posix())
            try:
                with path.open('rb') as stream:doc=lib.ingest(path.name,stream)
                lib.work_once();self.assertEqual(lib.search_literal('원본 이미지가 보관되어 있습니다'),[]);self.assertEqual(lib.blobs.path(doc['version']).read_bytes(),path.read_bytes())
            finally:lib.catalog.close()

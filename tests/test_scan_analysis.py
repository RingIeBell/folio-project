import unittest
from folio.scan_analysis import PageInput, analyze_pages

class ScanAnalysisTests(unittest.TestCase):
    def test_ocr_and_visual_descriptions_keep_page_references(self):
        pages=[PageInput(1,b'page1'),PageInput(2,b'page2')]
        got=analyze_pages(pages,lambda image:'OCR '+image.decode(),lambda image,text:'그림 '+image.decode(),lambda:None)
        self.assertEqual([(p.page,p.ocr,p.description) for p in got.pages],[(1,'OCR page1','그림 page1'),(2,'OCR page2','그림 page2')])
        self.assertEqual(got.warnings,[])
    def test_failure_preserves_other_pages_and_records_failure(self):
        def vision(image,text):
            if image==b'bad': raise RuntimeError('private details')
            return '차트 설명'
        got=analyze_pages([PageInput(1,b'bad'),PageInput(2,b'ok')],lambda image:'텍스트',vision,lambda:None)
        self.assertEqual(got.pages[0].ocr,'텍스트');self.assertEqual(got.pages[0].description,'')
        self.assertEqual(got.pages[1].description,'차트 설명');self.assertEqual(got.warnings,['1쪽 이미지 해석 실패'])
    def test_policy_rechecked_before_every_vision_call(self):
        calls=[]
        def authorize():
            if calls: raise PermissionError('blocked')
        def vision(image,text): calls.append(image);return '설명'
        with self.assertRaises(PermissionError):
            analyze_pages([PageInput(1,b'a'),PageInput(2,b'b')],lambda _: 'OCR',vision,authorize)
        self.assertEqual(calls,[b'a'])
    def test_empty_ocr_is_reported_even_when_visual_analysis_succeeds(self):
        got=analyze_pages([PageInput(1,b'a')],lambda image:'',lambda image,text:'그림 설명',lambda:None)
        self.assertEqual(got.warnings,['1쪽에서 글자 인식 결과 없음'])
    def test_ocr_failure_does_not_invent_text(self):
        def fail(image): raise ValueError()
        got=analyze_pages([PageInput(1,b'a')],fail,lambda image,text:'사진',lambda:None)
        self.assertEqual(got.pages[0].ocr,'');self.assertEqual(got.pages[0].description,'사진')
        self.assertEqual(got.warnings,['1쪽 글자 인식 실패'])

class VisionGatewayTests(unittest.TestCase):
    def test_provider_sends_image_and_context_without_storing(self):
        from folio.scan_vision import VisionGateway
        sent=[]
        def transport(payload):
            sent.append(payload); return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'막대그래프에서 A가 더 큽니다.'}]}]}
        result=VisionGateway('test-model',transport).describe(b'png-bytes','OCR 결과')
        self.assertEqual(result,'막대그래프에서 A가 더 큽니다.')
        self.assertFalse(sent[0]['store'])
        contents=sent[0]['input'][0]['content']
        self.assertEqual(contents[1]['type'],'input_image')
        self.assertTrue(contents[1]['image_url'].startswith('data:image/png;base64,'))
    def test_missing_or_failed_provider_response_is_not_a_description(self):
        from folio.scan_vision import VisionGateway
        with self.assertRaises(ValueError): VisionGateway('model',lambda p:{'output':[]}).describe(b'x','')
        with self.assertRaises(ValueError): VisionGateway('model',lambda p:{'status':'incomplete','output':[{'type':'message','content':[{'type':'output_text','text':'partial'}]}]}).describe(b'x','')

class ScanProposalTests(unittest.TestCase):
    def test_proposal_exposes_structured_pages_for_review(self):
        from folio.application import Library
        class Cat:
            def get(self,key):return {'rev':7,'version':'v1','local':False,'deleted':False,'name':'scan.pdf'}
        class Blobs:
            def path(self,version):return 'blob:'+version
        def describe(image,text):
            if image==b'bad':raise ValueError('fixture')
            return '그래프 설명'
        draft=Library(Blobs(),Cat(),None).propose_scan(
            'id',lambda path:[PageInput(1,b'ok'),PageInput(2,b'bad')],
            lambda _: '인식한 글자',describe)
        self.assertEqual(draft['pages'],[
            {'page':1,'ocr':'인식한 글자','description':'그래프 설명'},
            {'page':2,'ocr':'인식한 글자','description':''}])
        self.assertEqual(draft['warnings'],['2쪽 이미지 해석 실패'])
    def test_proposal_contains_page_ocr_and_image_interpretation_with_sources(self):
        from folio.application import Library
        class Cat:
            def get(self,key):return {'rev':7,'version':'v1','local':False,'deleted':False,'name':'scan.pdf'}
        class Blobs:
            def path(self,version):return 'blob:'+version
        lib=Library(Blobs(),Cat(),None)
        draft=lib.propose_scan('id',lambda path:[PageInput(3,b'page')],lambda b:'인식한 글자',lambda b,t:'그래프의 의미')
        self.assertIn('인식한 글자',draft['summary']);self.assertIn('그래프의 의미',draft['summary'])
        self.assertEqual(draft['sources'],[{'id':'id','version':'v1','locator':'3쪽'}])
        self.assertEqual(draft['rev'],7)
    def test_private_document_never_reaches_renderer_or_external_ai(self):
        from folio.application import Library
        class Cat:
            def get(self,key):return {'rev':1,'version':'v','local':True,'deleted':False,'name':'secret.pdf'}
        class Blobs:
            def path(self,key):raise AssertionError('must not read')
        with self.assertRaises(PermissionError):Library(Blobs(),Cat(),None).propose_scan('id',lambda p:[],lambda b:'',lambda b,t:'')

class LocalAdapterTests(unittest.TestCase):
    def test_pdf_renderer_preserves_each_page_number_and_uses_temporary_images(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from pypdf import PdfWriter
        from folio.scan_pdf import render_pdf_pages
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'input.pdf';writer=PdfWriter();writer.add_blank_page(width=50,height=50);writer.add_blank_page(width=50,height=50)
            with path.open('wb') as f:writer.write(f)
            def run(args,**kwargs):
                Path(args[-1]+'.png').write_bytes(('page'+args[args.index('-f')+1]).encode())
            with patch('folio.scan_pdf.subprocess.run',side_effect=run):pages=list(render_pdf_pages(path))
            self.assertEqual([(p.number,p.image) for p in pages],[(1,b'page1'),(2,b'page2')])
    def test_tesseract_adapter_reads_both_korean_and_english(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from folio.scan_pdf import recognize_page
        with patch('folio.scan_pdf.subprocess.run',return_value=SimpleNamespace(stdout='한글 OCR'.encode())) as run:
            self.assertEqual(recognize_page(b'png'),'한글 OCR')
            self.assertIn('kor+eng',run.call_args.args[0]);self.assertEqual(run.call_args.kwargs['input'],b'png')

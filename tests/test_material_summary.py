import io
import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.chatgpt import ChatGPT
from folio.subscription_access import CostTerms
from folio.web import build


class SummaryGateway(ChatGPT):
    def __init__(self):
        self.calls=[]
        self.allowed=True
        self.before_send=lambda:None
        self.visual_factory=None

    def subscription_session(self):
        import time
        return dict(linked=self.allowed,subject='user',client_id='client',grant='session',
                    permitted=True,admission='accepted',checked_at=time.time(),expires=time.time()+100)

    def verified_cost_terms(self,subject,client):
        import time
        return CostTerms(subject,client,time.time()+100,True,True)

    def select_model(self):
        return 'stub'

    def _complete_json(self,instructions,source,authorize,model=None,images=None):
        self.before_send()
        authorize()
        payload=json.loads(source)
        self.calls.append((payload,images))
        return {'summary':'파일의 핵심 내용', 'evidence':[0]}


class MaterialSummaryTests(unittest.TestCase):
    def test_summary_reports_real_review_progress(self):
        from folio.material_summary import summarize_material
        items=[{'seq':i,'locator':f'{i+1}쪽','text':str(i)} for i in range(9)]
        progress=[]
        summarize_material({'id':'a','name':'file.pdf'},items,lambda:[],
            lambda *args:[b'image'],lambda *args:{'summary':'내용','evidence':[0]},
            progress=lambda done,total:progress.append((done,total)))
        self.assertEqual(progress,[(0,9),(4,9),(8,9),(9,9)])
    def test_topic_paragraphs_preserve_content_and_validate_boundaries(self):
        from folio.material_summary import add_topic_breaks
        source='첫 문장.\n관련 문장.\n다른 주제.'
        self.assertEqual(add_topic_breaks(source,[2]),'첫 문장.\n관련 문장.\n\n다른 주제.')
        with self.assertRaises(ValueError):
            add_topic_breaks(source,[0])
        with self.assertRaises(ValueError):
            add_topic_breaks(source,[4])
    def test_summary_line_breaks_preserve_sentences_and_existing_lines(self):
        from folio.material_summary import format_summary
        self.assertEqual(format_summary('첫 번째 내용이다. 두 번째 내용이다. 세 번째 내용이다.'),
                         '첫 번째 내용이다.\n두 번째 내용이다.\n세 번째 내용이다.')
        self.assertEqual(format_summary('버전 3.14는 값이다.\n- 두 번째 항목'),
                         '버전 3.14는 값이다.\n- 두 번째 항목')
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)
        self.library=assemble(self.root,original_summary=True)
        self.addCleanup(self.library.catalog.close)
        self.gateway=SummaryGateway()
        self.client=TestClient(build(self.library,self.root/'auth',self.gateway),base_url='http://localhost',
                               headers={'X-Folio':'1'})
        doc=self.library.ingest('notes.txt',io.BytesIO('원본 첫 줄\n마지막의 핵심 수치 360'.encode()))
        self.library.work_once()
        self.key=doc['id']
        self.route=f'/api/documents/{self.key}'
        self.library.update_material(self.key,0,{'local':False,'note':'내 메모'})
        self.library.correct_passage(self.key,1,0,'교정한 첫 줄')

    def test_compares_original_with_current_text_and_saves_automatically(self):
        self.assertEqual(self.library.catalog.get(self.key)['summary'],'')
        self.assertTrue(self.library.original_summary_once(self.gateway.summarize_material,lambda:True))
        payload=json.dumps(self.gateway.calls[0][0],ensure_ascii=False)
        for text in ('원본 첫 줄','교정한 첫 줄','마지막의 핵심 수치 360'):
            self.assertIn(text,payload)
        saved=self.library.catalog.get(self.key)
        self.assertEqual(saved['summary'],'파일의 핵심 내용')
        self.assertEqual(saved['note'],'내 메모')
        self.assertFalse(self.library.original_summary_once(self.gateway.summarize_material,lambda:True))

    def test_subscription_and_edit_are_checked_before_sending(self):
        self.assertFalse(self.library.original_summary_once(self.gateway.summarize_material,lambda:False))
        self.gateway.before_send=lambda:self.library.update_material(self.key,2,{'summary':'직접 쓴 요약'})
        self.assertTrue(self.library.original_summary_once(self.gateway.summarize_material,lambda:True))
        self.assertEqual(self.gateway.calls,[])
        self.assertEqual(self.library.catalog.get(self.key)['summary'],'직접 쓴 요약')
        self.assertFalse(self.library.original_summary_once(self.gateway.summarize_material,lambda:True))

    def test_uncertain_result_is_not_resent(self):
        def interrupted(doc,passages,read_original,authorize):
            authorize()
            raise TimeoutError
        self.assertTrue(self.library.original_summary_once(interrupted,lambda:True))
        self.assertEqual(self.library.catalog.get(self.key)['summary_state'],'stopped')
        self.assertFalse(self.library.original_summary_once(interrupted,lambda:True))

    def test_background_task_publishes_summary_without_browser_action(self):
        import time
        with self.client:
            until=time.monotonic()+6
            while time.monotonic()<until:
                if self.library.catalog.get(self.key)['summary_state']=='done':
                    break
                time.sleep(.05)
        self.assertEqual(self.library.catalog.get(self.key)['summary'],'파일의 핵심 내용')

    def test_empty_manual_summary_is_preserved(self):
        self.library.update_material(self.key,2,{'summary':''})
        self.library.catalog.seed_original_summaries()
        self.assertFalse(self.library.original_summary_once(self.gateway.summarize_material,lambda:True))
        self.assertEqual(self.library.catalog.get(self.key)['summary_state'],'manual')

    def test_backfill_recovers_legacy_excerpt_after_non_summary_revision(self):
        legacy=assemble(self.root/'legacy')
        self.addCleanup(legacy.catalog.close)
        doc=legacy.ingest('legacy.txt',io.BytesIO(b'first line\nsecond line'))
        legacy.work_once()
        legacy.update_material(doc['id'],0,{'local':False,'star':True})
        self.assertEqual(legacy.catalog.get(doc['id'])['rev'],1)
        legacy.catalog.seed_original_summaries()
        self.assertEqual(legacy.catalog.get(doc['id'])['summary_state'],'pending')

    def test_renders_pdf_page_and_passes_it_with_its_text(self):
        from contextlib import nullcontext
        item={'id':'pdf','version':'v1','name':'lecture.pdf'}
        passages=[{'seq':0,'locator':'1쪽','text':'페이지의 설명'}]
        self.gateway.visual_factory=lambda:nullcontext(lambda item,chunk:[b'page image'])
        summary=self.gateway.summarize_material(item,passages,lambda:[],lambda:None)
        self.assertEqual(summary,'파일의 핵심 내용')
        payload,images=self.gateway.calls[0]
        self.assertEqual(images,[b'page image'])
        self.assertIn('페이지의 설명',json.dumps(payload,ensure_ascii=False))

    def test_rechecks_completed_response_with_invalid_evidence_once(self):
        from folio.material_summary import summarize_material
        from folio.domain import Passage
        replies=iter([{'summary':'잘못 연결된 결과','evidence':[9]},
                      {'summary':'근거가 있는 결과','evidence':[0]}])
        result=summarize_material(
            {'id':'a','name':'file.txt'},[{'seq':0,'locator':'1행','text':'본문'}],
            lambda:[Passage('1행','본문')],None,lambda *args:next(replies))
        self.assertEqual(result,'근거가 있는 결과')

    def test_keeps_verified_section_content_when_merge_evidence_is_invalid(self):
        from folio.material_summary import summarize_material
        items=[{'seq':i,'locator':f'{i+1}쪽','text':str(i)} for i in range(5)]
        results=iter([{'summary':'앞부분 사실','evidence':[0]},
                      {'summary':'뒷부분 사실','evidence':[0]},
                      {'summary':'검증 불가','evidence':[9]},
                      {'summary':'검증 불가','evidence':[9]}])
        result=summarize_material({'id':'a','name':'file.pdf'},items,lambda:[],
            lambda *args:[b'page'],lambda *args:next(results))
        self.assertEqual(result,'앞부분 사실\n\n뒷부분 사실')

    def test_all_pdf_sections_are_reviewed_in_batches_and_combined(self):
        from contextlib import nullcontext
        item={'id':'pdf','version':'v1','name':'lecture.pdf'}
        passages=[{'seq':i,'locator':f'{i+1}쪽','text':f'텍스트 {i+1}'} for i in range(9)]
        self.gateway.visual_factory=lambda:nullcontext(
            lambda item,chunk:[chunk['passages'][0]['locator'].encode()])
        self.gateway.summarize_material(item,passages,lambda:[],lambda:None)
        self.assertEqual([len(images) for _,images in self.gateway.calls],[4,4,1,0])
        self.assertEqual([image.decode() for _,images in self.gateway.calls for image in images],
                         [f'{i}쪽' for i in range(1,10)])
        self.assertEqual(len(self.gateway.calls[-1][0]['sections']),3)

    def test_rendered_original_is_an_image_of_the_saved_pdf(self):
        from pypdf import PdfWriter
        from functools import partial
        from folio.visual_source import visual_reader
        source=io.BytesIO()
        pdf=PdfWriter()
        pdf.add_blank_page(width=200,height=300)
        pdf.write(source)
        source.seek(0)
        doc=self.library.ingest('original.pdf',source)
        self.library.work_once()
        self.library.update_material(doc['id'],0,{'local':False})
        self.gateway.visual_factory=partial(visual_reader,self.root)
        result=self.library.propose_material_summary(doc['id'],self.gateway.summarize_material,lambda:True)
        self.assertEqual(result['summary'],'파일의 핵심 내용')
        images=self.gateway.calls[0][1]
        self.assertEqual(len(images),1)
        self.assertTrue(images[0].startswith(b'\x89PNG\r\n\x1a\n'))

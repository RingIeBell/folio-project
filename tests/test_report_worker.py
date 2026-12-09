import io
import os
import tempfile
import threading
import time
from contextlib import contextmanager
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import sqlalchemy as sa

from folio.bootstrap import assemble, assemble_subscription
from folio.subscription_access import CostTerms
from folio.web import build


class TestGateway:
    def __init__(self):
        self.grant = 'test-grant'
        self.calls = 0
        self.before_send = lambda: None
        self.after_send = lambda: None

    def subscription_session(self):
        return dict(linked=True, permitted=True, subject='s', client_id='c', grant=self.grant,
                    admission='accepted', checked_at=time.time(), expires=time.time()+600)

    def verified_cost_terms(self, subject, client):
        return CostTerms(subject, client, time.time()+600, True, True)

    def synthesize(self, receipt, inputs, authorize):
        self.before_send()
        authorize()
        self.calls += 1
        self.after_send()
        return dict(title='완료', text='근거 [1] [2]',
                    citations=[dict(id=item['id'], seq=0) for item in inputs])


class WorkerContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        url = 'sqlite:///' + (root/'test.db').as_posix()
        postgres = os.getenv('FOLIO_QA_POSTGRES')
        if postgres:
            # A separate database also isolates extension creation and the public schema.
            database = 'worker_test_' + uuid4().hex
            admin = sa.create_engine(postgres, isolation_level='AUTOCOMMIT')
            self.addCleanup(admin.dispose)
            def drop_database():
                with admin.connect() as c:
                    c.exec_driver_sql('DROP DATABASE '+database)
            with admin.connect() as c:
                c.exec_driver_sql('CREATE DATABASE '+database)
            self.addCleanup(drop_database)
            url = sa.engine.make_url(postgres).set(database=database)
        self.library = assemble(root, url)
        self.addCleanup(self.library.catalog.close)
        self.gateway = TestGateway()
        _, self.access = assemble_subscription(root, 8765, self.gateway)
        self.app = build(self.library, root, self.gateway)
        self.client = self.browser()
        docs = []
        for index in range(2):
            row = self.library.ingest('test.txt', io.BytesIO(f'fixture {index}'.encode()))
            self.library.work_once()
            self.library.update_material(row['id'], 0, {'local':False})
            docs.append(row['id'])
        self.key = str(uuid4())
        self.url = '/api/report-requests/' + self.key
        self.client.post('/api/report-requests', json=dict(request_id=self.key, sources=docs, purpose='비교')).raise_for_status()

    def browser(self):
        client = TestClient(self.app, base_url='http://localhost', headers={'X-Folio':'1'})
        self.addCleanup(client.close)
        return client

    def work(self):
        return self.library.requests.work_once(self.gateway, self.access)

    def test_browser_can_close_after_start_and_workers_dispatch_only_once(self):
        self.assertFalse(self.work())
        start = self.client.post(self.url+'/run')
        self.assertEqual(start.status_code, 202, start.text)
        self.assertEqual(start.json()['status'], 'queued')
        self.assertEqual(self.client.post(self.url+'/run').json(), start.json())
        self.assertEqual(self.gateway.calls, 0)
        self.client.close()
        browser = self.browser()
        entered, release = threading.Event(), threading.Event()
        def pause():
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
        self.gateway.after_send = pause
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.work)
            try:
                self.assertTrue(entered.wait(10))
                self.assertFalse(pool.submit(self.work).result(5))
                self.assertEqual(browser.get(self.url).json()['status'], 'dispatched')
            finally:
                release.set()
            self.assertTrue(first.result(5))
        self.assertEqual(browser.get(self.url).json()['status'], 'completed')
        self.assertEqual(browser.get('/api/report-requests').json()[0]['status'], 'completed')
        self.assertEqual(browser.get('/api/reports').json()[0]['id'], self.key)
        citation=browser.get('/api/reports').json()[0]['citations'][0]
        self.assertEqual(citation['source_order'],1)
        self.assertEqual(citation['source_name'],'test.txt')
        self.assertTrue(citation['locator'])
        self.assertEqual(browser.post(self.url+'/run').json()['status'], 'completed')
        self.assertEqual(self.gateway.calls, 1)

    def test_remove_completed_request_from_history_preserves_report_and_sources(self):
        self.client.post(self.url+'/run').raise_for_status();self.assertTrue(self.work())
        before=self.client.get('/api/reports').json()[0]
        result=self.client.delete(self.url+'/history')
        self.assertEqual(result.status_code,200,result.text)
        self.assertTrue(result.json()['removed'])
        self.assertEqual(self.client.get('/api/report-requests').json(),[])
        self.assertEqual(self.client.get('/api/reports').json()[0],before)
        self.assertEqual(len(self.client.get('/api/documents').json()),2)
        self.assertEqual(self.client.delete(self.url+'/history').status_code,200)
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)

    def test_active_request_cannot_be_removed_from_history(self):
        self.client.post(self.url+'/run').raise_for_status()
        self.assertEqual(self.client.delete(self.url+'/history').status_code,409)
        self.assertEqual(self.client.get(self.url).json()['status'],'queued')

    def test_waiting_request_can_be_removed_without_running(self):
        self.assertEqual(self.client.delete(self.url+'/history').status_code,200)
        self.assertEqual(self.client.get('/api/report-requests').json(),[])
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)
        self.assertEqual(self.gateway.calls,0)

    def test_report_has_real_creation_and_edit_timestamps(self):
        from unittest.mock import patch
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        report=self.client.get('/api/reports').json()[0]
        self.assertGreater(report['created_at'],0)
        self.assertEqual(report['modified_at'],report['created_at'])
        with patch('folio.request_storage.time.time',return_value=2000):
            edit=self.client.patch('/api/reports/'+report['id'],json={'rev':0,'text':'새 본문'})
        self.assertEqual(edit.status_code,200,edit.text)
        self.assertEqual(self.client.get('/api/reports').json()[0]['modified_at'],2000)

    def test_highlights_are_persisted_and_invalid_ranges_rejected(self):
        self.client.post(self.url+'/run').raise_for_status();self.assertTrue(self.work())
        report=self.client.get('/api/reports').json()[0]
        highlight=dict(id=str(uuid4()),start=0,end=2,quote='근거',prefix='',suffix='')
        result=self.client.patch('/api/reports/'+report['id'],json={'rev':0,'highlights':[highlight]})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.client.get('/api/reports').json()[0]['highlights'],[highlight])
        self.assertEqual(self.client.patch('/api/reports/'+report['id'],json={'rev':1,'highlights':[dict(highlight,end=0)]}).status_code,422)
        self.assertEqual(self.client.patch('/api/reports/'+report['id'],json={'rev':0,'highlights':[]}).status_code,409)
        self.assertEqual(self.client.patch('/api/reports/'+report['id'],json={'rev':1,'highlights':[highlight,dict(highlight,id=str(uuid4()),start=1,end=3,quote='거 ')]}).status_code,422)

    def test_generated_diagram_is_saved_with_its_verified_citation(self):
        def synthesize(receipt,inputs,authorize):
            authorize()
            return dict(title='완료',text='근거 [1] [2]',citations=[dict(id=i['id'],seq=0) for i in inputs],
                        figures=[dict(kind='diagram',citation=1,title='관계',nodes=['원인','결과'],edges=[{'from':0,'to':1}]),
                                 dict(kind='source',citation=2),dict(kind='diagram',citation=99,title='오류',nodes=['a','b'])])
        self.gateway.synthesize=synthesize
        self.client.post(self.url+'/run').raise_for_status();self.assertTrue(self.work())
        report=self.client.get('/api/reports').json()[0]
        self.assertEqual(len(report['figures']),1)
        self.assertEqual(report['figures'][0]['nodes'],['원인','결과'])
        self.assertEqual(self.client.get('/api/reports/'+report['id']+'/figures/0').status_code,404)

    def test_highlights_belong_to_the_selected_report_variant(self):
        self.client.post(self.url+'/run').raise_for_status();self.assertTrue(self.work())
        original=self.client.get('/api/reports').json()[0]
        mark=dict(id=str(uuid4()),start=0,end=2,quote='근거',prefix='',suffix='')
        self.client.patch('/api/reports/'+original['id'],json={'rev':0,'highlights':[mark]}).raise_for_status()
        key=str(uuid4())
        def reform(receipt,items,authorize):
            authorize()
            return dict(title='단계형',text='단계 [1] [2]',citations=[dict(id=i['id'],seq=0) for i in items if i['role']=='source'])
        self.gateway.synthesize=reform
        self.client.post('/api/report-requests',json=dict(request_id=key,title=original['title'],purpose=original['purpose'],sources=original['ids'],instructions=[],target=original['id'],base=1,report_format='steps')).raise_for_status()
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status();self.assertTrue(self.work())
        candidate=self.client.post('/api/reports/'+original['id']+'/apply/'+key+'?rev=1');candidate.raise_for_status()
        current=self.client.get('/api/reports').json()[0]
        first=current['variants'][0]['id'];second=current['active_variant']
        self.assertFalse(current.get('highlights'))
        restored=self.client.post('/api/reports/'+original['id']+'/variants/'+first+'?rev=2');restored.raise_for_status()
        self.assertEqual(restored.json()['highlights'],[mark])
        again=self.client.post('/api/reports/'+original['id']+'/variants/'+second+'?rev=3');again.raise_for_status()
        self.assertFalse(again.json().get('highlights'))

    def test_report_automatically_reviews_pdf_images_with_snapshot_citations(self):
        import json
        from pypdf import PdfWriter
        from folio.domain import Passage
        from folio.subscription_report import compose_report
        from folio.visual_source import VisualReader
        buffer=io.BytesIO();pdf=PdfWriter();pdf.add_blank_page(width=100,height=100);pdf.add_blank_page(width=100,height=100);pdf.write(buffer)
        doc=self.library.ingest('fixture.pdf',io.BytesIO(buffer.getvalue()))
        self.library.extractor=lambda path,name:([Passage('1쪽','첫 그림'),Passage('2쪽','둘째 표')],[])
        self.assertTrue(self.library.work_once());self.library.update_material(doc['id'],0,{'local':False})
        other=self.client.get(self.url).json()['sources'][0];key=str(uuid4());seen=[]
        def synthesize(receipt,items,authorize):
            authorize.model='fixture';authorize.prompt_version='folio-review-v1'
            with tempfile.TemporaryDirectory() as temp:
                reader=VisualReader(self.library.blobs.root,Path(temp))
                def send(instructions,payload,permit,images=None):
                    data=json.loads(payload);permit()
                    if data.get('phase')=='review':
                        chunk=data['chunk'];seen.append((chunk['id'],images))
                        return dict(text='원문 검토',citations=[dict(id=chunk['id'],seq=chunk['passages'][0]['seq'])])
                    refs=[dict(id=doc['id'],seq=0),dict(id=other,seq=0)]
                    return dict(title='결과',text='내용 [1] [2]',citations=refs)
                return compose_report(receipt,items,send,authorize,authorize.checkpoint,review_cache=authorize.review_cache,visual_provider=reader)
        self.gateway.synthesize=synthesize
        self.client.post('/api/report-requests',json=dict(request_id=key,sources=[doc['id'],other],purpose='공부')).raise_for_status()
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status();self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'completed')
        visual=[images for source,images in seen if images]
        self.assertEqual(len(visual),2);self.assertTrue(all(images[0].startswith(b'\x89PNG') for images in visual))
        report=next(r for r in self.client.get('/api/reports').json() if r['id']==key)
        self.assertEqual(report['citations'][0]['locator'],'1쪽')

    def test_report_automatically_reviews_embedded_picture_and_cites_it(self):
        import json,zipfile
        from PIL import Image
        from folio.subscription_report import compose_report
        from folio.visual_source import VisualReader
        picture=io.BytesIO();Image.new('RGB',(20,20),'blue').save(picture,'PNG')
        packed=io.BytesIO()
        with zipfile.ZipFile(packed,'w') as z:
            z.writestr('Contents/section0.xml','<root><p><t>그림의 배경 설명</t></p></root>')
            z.writestr('BinData/image.png',picture.getvalue())
        doc=self.library.ingest('fixture.hwpx',io.BytesIO(packed.getvalue()));self.assertTrue(self.library.work_once())
        self.library.update_material(doc['id'],0,{'local':False})
        other=self.client.get(self.url).json()['sources'][0];key=str(uuid4());seen=[]
        def synthesize(receipt,items,authorize):
            authorize.model='fixture';authorize.prompt_version='folio-review-v1'
            with tempfile.TemporaryDirectory() as temp:
                reader=VisualReader(self.library.blobs.root,Path(temp))
                def send(instructions,payload,permit,images=None):
                    data=json.loads(payload);permit()
                    if data.get('phase')=='review':
                        chunk=data['chunk'];seen.append((chunk['id'],chunk['passages'][0]['locator'],images,data.get('document_context')))
                        return dict(text='원문 검토',citations=[dict(id=chunk['id'],seq=chunk['passages'][0]['seq'])])
                    return dict(title='결과',text='내용 [1] [2]',citations=[dict(id=doc['id'],seq=1),dict(id=other,seq=0)],figures=[dict(kind='source',citation=1)])
                return compose_report(receipt,items,send,authorize,authorize.checkpoint,review_cache=authorize.review_cache,visual_provider=reader)
        self.gateway.synthesize=synthesize
        self.client.post('/api/report-requests',json=dict(request_id=key,sources=[doc['id'],other],purpose='공부')).raise_for_status()
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status();self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'completed')
        image=next(x for x in seen if x[1]=='내부 그림 1');self.assertTrue(image[2][0].startswith(b'\x89PNG'));self.assertIn('그림의 배경 설명',image[3])
        report=next(r for r in self.client.get('/api/reports').json() if r['id']==key)
        self.assertEqual(report['citations'][0]['locator'],'내부 그림 1');self.assertEqual(report['figures'],[{'kind':'source','citation':1}])
        figure=self.client.get('/api/reports/'+key+'/figures/0');self.assertEqual(figure.status_code,200);self.assertTrue(figure.content.startswith(b'\x89PNG'))

    def test_changed_account_after_enqueue_never_sends(self):
        self.assertEqual(self.client.post(self.url+'/run').status_code, 202)
        self.gateway.grant = 'another-grant'
        self.assertTrue(self.work())
        self.assertEqual(self.client.get(self.url).json()['status'], 'blocked')
        self.assertFalse(self.work())
        self.assertEqual(self.gateway.calls, 0)

    def test_review_cache_reuses_only_unchanged_sources_across_requests(self):
        import json
        from folio.subscription_report import compose_report
        from folio.adapters import report_steps
        phases=[];interrupt=[False]
        def synthesize(receipt,items,authorize):
            authorize.model='cache-test-model';authorize.prompt_version='folio-review-v1'
            if interrupt[0]:
                original=authorize.review_cache.reuse
                def revoke_after_reuse(result):
                    original(result);self.gateway.grant='changed-grant'
                authorize.review_cache.reuse=revoke_after_reuse
            def send(instructions,payload,permit):
                permit();data=json.loads(payload);phase=data.get('phase','final');phases.append(phase)
                if phase=='review':
                    chunk=data['chunk'];return dict(text='검토',citations=[dict(id=chunk['id'],seq=chunk['passages'][0]['seq'])])
                if phase=='assess':return dict(sufficient=True)
                return dict(title='결과',text='근거 [1] [2]',citations=[dict(id=i['id'],seq=0) for i in items if i['role']=='source'])
            return compose_report(receipt,items,send,authorize,authorize.checkpoint,review_cache=authorize.review_cache)
        self.gateway.synthesize=synthesize
        docs=self.client.get(self.url).json()['sources']
        def run(key,purpose):
            if key!=self.key:self.client.post('/api/report-requests',json=dict(request_id=key,sources=docs,purpose=purpose)).raise_for_status()
            self.client.post('/api/report-requests/'+key+'/run').raise_for_status()
            self.assertTrue(self.work())
            self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'completed')
        run(self.key,'비교');self.assertEqual(phases.count('review'),2)
        from folio.adapters import review_cache
        with self.library.catalog.engine.begin() as c:c.execute(review_cache.delete())
        phases.clear();legacy=str(uuid4());run(legacy,'비교');self.assertEqual(phases.count('assess'),2)
        phases.clear();second=str(uuid4());run(second,'비교');self.assertEqual(phases,['final'])
        with self.library.catalog.engine.connect() as c:
            rows=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==second).order_by(report_steps.c.ordinal)).mappings())
        self.assertEqual([r['prompt_version'] for r in rows[:2]],['cached-review','cached-review'])
        self.assertEqual(self.client.get('/api/report-requests/'+second).json()['reused_reviews'],2)
        interrupted=str(uuid4())
        self.client.post('/api/report-requests',json=dict(request_id=interrupted,sources=docs,purpose='비교')).raise_for_status()
        self.client.post('/api/report-requests/'+interrupted+'/run').raise_for_status()
        interrupt[0]=True;self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+interrupted).json()['status'],'blocked')
        self.gateway.grant='test-grant';interrupt[0]=False
        self.client.post('/api/report-requests/'+interrupted+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+interrupted).json()['status'],'completed')
        self.library.update_material(docs[0],1,{'note':'새 메모'})
        phases.clear();run(str(uuid4()),'비교');self.assertEqual(phases.count('review'),1)
        phases.clear();run(str(uuid4()),'발표 준비');self.assertEqual(phases.count('assess'),2)

    def test_direct_conditions_are_frozen_and_saved_with_generated_report(self):
        key=str(uuid4())
        sources=self.client.get(self.url).json()['sources']
        payload=dict(request_id=key,sources=sources,purpose='비교',instruction_text='예외를 집중 정리')
        response=self.client.post('/api/report-requests',json=payload)
        self.assertEqual(response.status_code,202)
        observed=[]
        original=self.gateway.synthesize
        def capture(receipt,inputs,authorize):
            observed.append(receipt['instruction_text'])
            return original(receipt,inputs,authorize)
        self.gateway.synthesize=capture
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(observed,['예외를 집중 정리'])
        report=next(r for r in self.client.get('/api/reports').json() if r['id']==key)
        self.assertEqual(report['instruction_text'],'예외를 집중 정리')

    def test_format_candidate_preserves_existing_document_until_applied(self):
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        before=self.client.get('/api/reports').json()[0]
        key=str(uuid4())
        observed=[]
        def reform(receipt,items,authorize):
            authorize()
            observed.append((receipt['report_format'],next(i for i in items if i['id'].startswith('format-context:'))['passages'][0]['text']))
            return dict(title='다시 정리',text='단계 [1] [2]',citations=[dict(id=i['id'],seq=0) for i in items if i['role']=='source'])
        self.gateway.synthesize=reform
        payload=dict(request_id=key,title=before['title'],purpose=before['purpose'],sources=before['ids'],instructions=[],target=before['id'],base=before['revision'],report_format='steps')
        self.assertEqual(self.client.post('/api/report-requests',json=payload).status_code,202)
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status()
        self.assertTrue(self.work())
        after=self.client.get('/api/reports').json()[0]
        self.assertEqual(observed,[('steps',before['text'])])
        self.assertEqual(after['text'],before['text'])
        self.assertEqual(after['candidate']['report_format'],'steps')
        self.assertEqual(self.client.post('/api/reports/'+before['id']+'/apply/'+key+'?rev=0').status_code,200)
        self.assertEqual(self.client.get('/api/reports').json()[0]['text'],'단계 [1] [2]')

    def test_applied_formats_remain_switchable_and_edits_are_preserved(self):
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        original=self.client.get('/api/reports').json()[0]
        key=str(uuid4())
        def reform(receipt,items,authorize):
            authorize()
            return dict(title='단계형',text='단계 [1] [2]',citations=[dict(id=i['id'],seq=0) for i in items if i['role']=='source'])
        self.gateway.synthesize=reform
        self.client.post('/api/report-requests',json=dict(request_id=key,title=original['title'],purpose=original['purpose'],sources=original['ids'],instructions=[],target=original['id'],base=0,report_format='steps')).raise_for_status()
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.client.post('/api/reports/'+original['id']+'/apply/'+key+'?rev=0').raise_for_status()
        current=self.client.get('/api/reports').json()[0]
        self.assertEqual(len(current['variants']),2)
        first=current['variants'][0]['id']; second=current['active_variant']
        self.client.patch('/api/reports/'+original['id'],json={'rev':1,'text':'수정한 단계 내용'}).raise_for_status()
        switch=self.client.post('/api/reports/'+original['id']+'/variants/'+first+'?rev=2')
        self.assertEqual(switch.status_code,200,switch.text)
        self.assertEqual(switch.json()['text'],original['text'])
        self.assertEqual(self.client.post('/api/reports/'+original['id']+'/variants/'+second+'?rev=2').status_code,409)
        again=self.client.post('/api/reports/'+original['id']+'/variants/'+second+'?rev=3')
        self.assertEqual(again.status_code,200,again.text)
        self.assertEqual(again.json()['text'],'수정한 단계 내용')
        self.assertTrue(again.json()['edited'])
        self.assertEqual(len(again.json()['citations']),2)
        self.assertEqual(self.client.post('/api/reports/'+original['id']+'/variants/'+str(uuid4())+'?rev=4').status_code,404)

    def test_generated_candidate_is_retained_if_another_format_finishes_first(self):
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        report=self.client.get('/api/reports').json()[0]
        def reform(receipt,items,authorize):
            authorize()
            return dict(title='후보',text=receipt['report_format']+' [1] [2]',citations=[dict(id=i['id'],seq=0) for i in items if i['role']=='source'])
        self.gateway.synthesize=reform
        keys=[]
        for style in ('steps','questions'):
            key=str(uuid4());keys.append(key)
            self.client.post('/api/report-requests',json=dict(request_id=key,title=report['title'],purpose=report['purpose'],sources=report['ids'],instructions=[],target=report['id'],base=0,report_format=style)).raise_for_status()
            self.client.post('/api/report-requests/'+key+'/run').raise_for_status()
            self.assertTrue(self.work())
        report=self.client.get('/api/reports').json()[0]
        self.assertEqual({v['id'] for v in report['variants']} & set(keys),set(keys))
        self.assertEqual(report['text'],'근거 [1] [2]')
        chosen=self.client.post('/api/reports/'+report['id']+'/variants/'+keys[0]+'?rev=0')
        self.assertEqual(chosen.status_code,200,chosen.text)
        self.assertEqual(chosen.json()['text'],'steps [1] [2]')

    def test_large_request_persists_review_steps_before_final_publication(self):
        import json
        from folio.adapters import report_steps
        from folio.subscription_report import compose_report
        large=[]
        for i in range(2):
            doc=self.library.ingest('long.txt',io.BytesIO((str(i)+'가'*70000).encode()))
            self.library.work_once()
            self.library.update_material(doc['id'],0,{'local':False})
            large.append(doc['id'])
        key=str(uuid4())
        self.library.requests.submit(key,'긴 문서','비교',large,[])
        observed=[]
        progress=[]
        def synthesize(receipt,items,authorize):
            def transport(instructions,payload,permit):
                permit()
                data=json.loads(payload)
                if data.get('phase')=='review':
                    progress.append(next(r for r in self.client.get('/api/report-requests').json()
                                         if r['request_id']==key)['progress'])
                    with self.library.catalog.engine.connect() as c:
                        observed.append(c.scalar(sa.select(sa.func.count()).select_from(report_steps)
                            .where(report_steps.c.request_id==key,report_steps.c.state=='completed')))
                    chunk=data['chunk']
                    return dict(text='검토 내용',citations=[dict(id=chunk['id'],seq=chunk['passages'][0]['seq'])])
                refs=[dict(id=source,seq=0) for source in large]
                return dict(title='긴 문서',text='비교 결과 [1] [2]',citations=refs)
            return compose_report(receipt,items,transport,authorize,authorize.checkpoint)
        self.gateway.synthesize=synthesize
        self.library.requests.enqueue(key,self.access)
        self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'completed')
        self.assertGreater(len(observed),2)
        self.assertEqual(observed,list(range(len(observed))))
        self.assertEqual([item['completed'] for item in progress],observed)
        self.assertTrue(all(item['total']==len(progress) for item in progress))
        self.assertTrue(all(item['phase']=='review' for item in progress))
        with self.library.catalog.engine.connect() as c:
            rows=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==key)).mappings())
        self.assertEqual(len(rows),len(observed)+1)
        self.assertTrue(all(row['state']=='completed' for row in rows))

    def test_invalid_citation_never_publishes_in_worker(self):
        def invalid(receipt,inputs,authorize):
            authorize()
            return dict(title='결과',text='없는 인용 [3]',citations=[
                dict(id=item['id'],seq=0) for item in inputs])
        self.gateway.synthesize=invalid
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        row=self.client.get(self.url).json()
        self.assertEqual(row['status'],'held')
        self.assertEqual(row['failure_code'],'final_citation_numbers')
        self.assertEqual(self.client.get('/api/reports').json(),[])

    def test_explicit_retry_reuses_saved_reviews_and_keeps_original_history(self):
        import json
        from folio.subscription_report import compose_report
        large=[]
        for i in range(2):
            doc=self.library.ingest('long.txt',io.BytesIO((str(i)+'가'*70000).encode()))
            self.library.work_once()
            self.library.update_material(doc['id'],0,{'local':False})
            large.append(doc['id'])
        key=str(uuid4())
        self.library.requests.submit(key,'긴 문서','비교',large,[])
        calls=[]
        def synthesize(receipt,items,authorize):
            def transport(instructions,payload,permit):
                permit()
                data=json.loads(payload)
                calls.append(data.get('phase','final'))
                if data.get('phase')=='review':
                    c=data['chunk']
                    return dict(text='검토',citations=[dict(id=c['id'],seq=c['passages'][0]['seq'])])
                return dict(title='결과',text='근거 [1] [2]' if receipt['request_id']!=key else '근거 [3]',
                            citations=[dict(id=source,seq=0) for source in large])
            return compose_report(receipt,items,transport,authorize,authorize.checkpoint,
                                  cached_reviews=getattr(authorize,'cached_reviews',None))
        self.gateway.synthesize=synthesize
        self.library.requests.enqueue(key,self.access)
        self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'held')
        self.assertGreater(calls.count('review'),2)
        calls.clear()
        child=str(uuid4())
        from folio.adapters import docs
        with self.library.catalog.engine.begin() as c:
            old=c.scalar(sa.select(docs.c.rev).where(docs.c.id==large[0]))
            c.execute(docs.update().where(docs.c.id==large[0]).values(rev=old+1))
        self.assertEqual(self.client.post('/api/report-requests/'+key+'/retry-final',json={'request_id':child}).status_code,409)
        with self.library.catalog.engine.begin() as c:
            c.execute(docs.update().where(docs.c.id==large[0]).values(rev=old))
        response=self.client.post('/api/report-requests/'+key+'/retry-final',json={'request_id':child})
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(self.client.post('/api/report-requests/'+key+'/retry-final',json={'request_id':child}).status_code,202)
        self.assertEqual(self.client.post('/api/report-requests/'+key+'/retry-final',json={'request_id':str(uuid4())}).status_code,409)
        self.assertTrue(self.work())
        self.assertEqual(calls,['final'])
        self.assertEqual(self.client.get('/api/report-requests/'+child).json()['status'],'completed')
        self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'held')

    def test_final_retry_reuses_completed_reductions_for_large_requests(self):
        import json
        from folio.domain import ReviewError
        from folio.subscription_report import compose_report
        ids=[]
        for i in range(2):
            doc=self.library.ingest('large.txt',io.BytesIO((str(i)+'가'*320000).encode()))
            self.library.work_once();self.library.update_material(doc['id'],0,{'local':False});ids.append(doc['id'])
        key=str(uuid4());self.client.post('/api/report-requests',json={'request_id':key,'sources':ids,'purpose':'공부'}).raise_for_status()
        calls=[];fail=[True]
        def synthesize(receipt,items,authorize):
            def send(instructions,payload,permit):
                data=json.loads(payload);phase=data.get('phase','final');calls.append(phase);permit()
                if phase=='review':return {'text':'검'*3000,'citations':data['allowed_citations']}
                if phase=='reduce':return {'text':'압축','citations':[ref for item in data['items'] for ref in item['citations']]}
                if fail[0]:raise ReviewError('final_missing_citations')
                refs=[r['citations'][0] for r in data['required_sources']]
                return {'title':'완료','text':'내용 [1] [2]','citations':refs}
            return compose_report(receipt,items,send,authorize,authorize.checkpoint,
                cached_reviews=getattr(authorize,'cached_reviews',None),cached_reductions=getattr(authorize,'cached_reductions',None),
                review_cache=authorize.review_cache,visual_provider=lambda *_:[])
        self.gateway.synthesize=synthesize
        self.client.post('/api/report-requests/'+key+'/run').raise_for_status();self.assertTrue(self.work())
        self.assertIn('reduce',calls);self.assertEqual(self.client.get('/api/report-requests/'+key).json()['status'],'held')
        self.assertTrue(next(r for r in self.client.get('/api/report-requests').json() if r['request_id']==key)['can_retry_final'])
        calls.clear();fail[0]=False;child=str(uuid4())
        response=self.client.post('/api/report-requests/'+key+'/retry-final',json={'request_id':child})
        self.assertEqual(response.status_code,202,response.text);self.assertTrue(self.work())
        self.assertEqual(calls,['final']);self.assertEqual(self.client.get('/api/report-requests/'+child).json()['status'],'completed')

    def test_oversized_saved_reviews_do_not_offer_single_final_retry(self):
        from folio.domain import ReviewError
        def oversized(receipt,inputs,authorize):
            authorize.plan(1);authorize();authorize.checkpoint(0,{'text':'x'*90000,'citations':[]})
            authorize();raise ReviewError('review_format')
        self.gateway.synthesize=oversized
        self.client.post(self.url+'/run').raise_for_status();self.assertTrue(self.work())
        row=self.client.get('/api/report-requests').json()[0]
        self.assertFalse(row['can_retry_final'])

    def test_rate_limit_failure_exposes_safe_code_without_retry(self):
        from folio.chatgpt import PlanError
        def limited(receipt,inputs,authorize):
            authorize()
            raise PlanError('quota fixture',code='subscription_limit')
        self.gateway.synthesize=limited
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        row=self.client.get(self.url).json()
        self.assertEqual(row['status'],'held')
        self.assertEqual(row['failure_code'],'subscription_limit')
        self.assertEqual(self.gateway.calls,0)

    def test_stopped_review_preserves_completed_count(self):
        from folio.domain import ReviewError
        def fail_after_one(receipt,inputs,authorize):
            authorize.plan(2);authorize();authorize.checkpoint(0,{'text':'확인','citations':[]})
            authorize();raise ReviewError('review_wrong_citations')
        self.gateway.synthesize=fail_after_one
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.client.get(self.url).json()['progress'],{'phase':'stopped','completed':1,'total':2})

    def test_review_failure_explains_safe_reason_and_step(self):
        from folio.subscription_report import ReviewError
        def invalid(receipt,inputs,authorize):
            authorize()
            raise ReviewError('review_missing_citations')
        self.gateway.synthesize=invalid
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        row=self.client.get(self.url).json()
        self.assertEqual(row['status'],'held')
        self.assertEqual(row['failure_code'],'review_missing_citations')
        self.assertEqual(self.client.get('/api/report-requests').json()[0]['failure_code'],'review_missing_citations')
        self.assertEqual(self.client.get('/api/reports').json(),[])

    def test_final_response_is_preserved_without_exposing_it_in_request_api(self):
        from folio.adapters import report_steps
        secret='가짜 최종 응답 전문'
        def invalid(receipt,inputs,authorize):
            authorize()
            authorize.save_final(secret)
            return dict(title='결과',text='잘못된 인용 [9]',citations=[])
        self.gateway.synthesize=invalid
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertNotIn(secret,self.client.get(self.url).text)
        with self.library.catalog.engine.connect() as c:
            row=c.execute(sa.select(report_steps).where(report_steps.c.request_id==self.key)).mappings().one()
        self.assertEqual(row['result']['final_response'],secret)

    def test_numbers_in_code_are_not_treated_as_citations(self):
        def result(receipt,inputs,authorize):
            authorize()
            return dict(title='결과',text='근거 [1] [2], 예시 `char buf[100]`',
                        citations=[dict(id=item['id'],seq=0) for item in inputs])
        self.gateway.synthesize=result
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.client.get(self.url).json()['status'],'completed')
        report=self.client.get('/api/reports').json()[0]
        self.assertIn('[100]',report['text'])
        self.assertEqual(len(report['citations']),2)

    def test_saved_final_response_can_be_revalidated_without_another_ai_call(self):
        import json
        def stopped(receipt,inputs,authorize):
            authorize()
            authorize.save_final(json.dumps(dict(title='결과',text='근거 [1] [2] `buf[100]`',
                citations=[dict(id=item['id'],seq=0) for item in inputs])))
            raise ValueError('fixture')
        self.gateway.synthesize=stopped
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.client.get(self.url).json()['status'],'held')
        result=self.client.post(self.url+'/restore-final')
        self.assertEqual(result.status_code,200,result.text)
        report=self.client.get('/api/reports').json()[0]
        self.assertIn('buf[100]',report['text'])
        self.assertEqual(self.client.get(self.url).json()['status'],'completed')

    def test_simultaneous_claims_produce_one_document(self):
        self.assertEqual(self.client.post(self.url+'/run').status_code, 202)
        barrier = threading.Barrier(2)
        def work_at_barrier():
            barrier.wait(5)
            return self.work()
        with ThreadPoolExecutor(2) as pool:
            results = [pool.submit(work_at_barrier) for _ in range(2)]
            self.assertEqual(sorted(task.result(10) for task in results), [False, True])
        self.assertEqual(self.gateway.calls, 1)
        self.assertEqual(len(self.client.get('/api/reports').json()), 1)

    def test_expired_worker_cannot_publish_or_trigger_resend(self):
        self.client.post(self.url+'/run').raise_for_status()
        observed = []
        def expire():
            with self.library.catalog.engine.begin() as connection:
                connection.execute(sa.text('update report_requests set owner_until=0 where id=:key'), {'key':self.key})
            observed.append((self.work(), self.client.get(self.url).json()['status']))
        self.gateway.after_send = expire
        self.assertTrue(self.work())
        self.assertEqual(observed, [(False,'held')])
        self.assertEqual(self.client.get(self.url).json()['status'], 'held')
        self.assertEqual(self.client.get(self.url).json()['progress']['phase'], 'stopped')
        self.assertEqual(self.client.post(self.url+'/run').status_code, 409)
        self.assertEqual(self.gateway.calls, 1)
        self.assertEqual(self.client.get('/api/reports').json(), [])

    def test_cancelling_queue_prevents_any_send(self):
        self.assertEqual(self.client.post(self.url+'/run').status_code, 202)
        self.client.delete(self.url).raise_for_status()
        self.assertFalse(self.work())
        self.assertEqual(self.client.get(self.url).json()['status'], 'cancelled')
        self.assertEqual(self.gateway.calls, 0)

    def test_cancellation_either_side_of_authorization(self):
        for after in [False, True]:
            with self.subTest(after=after):
                key = str(uuid4())
                url = '/api/report-requests/'+key
                sources = self.client.get(self.url).json()['sources']
                self.client.post('/api/report-requests',json=dict(request_id=key,sources=sources,purpose='취소')).raise_for_status()
                self.client.post(url+'/run').raise_for_status()
                entered, release = threading.Event(), threading.Event()
                def pause():
                    entered.set()
                    release.wait(10)
                self.gateway.before_send = (lambda: None) if after else pause
                self.gateway.after_send = pause if after else (lambda: None)
                with ThreadPoolExecutor(1) as pool:
                    task = pool.submit(self.work)
                    try:
                        self.assertTrue(entered.wait(10))
                        response = self.client.delete(url).json()
                        self.assertEqual(response['dispatch_authorized'], after)
                        self.assertEqual(self.client.delete(url).json(), response)
                    finally:
                        release.set()
                    self.assertTrue(task.result(5))
                receipt = self.client.get(url).json()
                if after:
                    self.assertGreater(receipt['dispatch']['authorized_at'], 0)
                    self.assertEqual(set(receipt['dispatch']['policy_versions']), set(sources))
                    self.assertEqual(receipt['status'], 'cancelled_after_dispatch')
                else:
                    self.assertIsNone(receipt['dispatch'])
                self.assertEqual(self.gateway.calls, int(after))
                self.assertEqual(self.client.get('/api/reports').json(), [])

    def test_interrupted_preparation_resumes_only_on_click_with_frozen_inputs(self):
        self.client.post(self.url+'/run').raise_for_status()
        _,old_owner,_ = self.library.requests.store.claim()
        with self.library.catalog.engine.begin() as c:
            c.execute(sa.text('update report_requests set owner_until=0 where id=:key'), {'key':self.key})
        self.assertFalse(self.work())
        self.assertEqual(self.client.get(self.url).json()['status'], 'interrupted')
        self.assertEqual(self.gateway.calls, 0)
        original = self.library.requests.read_inputs(self.key)
        self.library.update_material(original[0]['id'], 1, {'note':'나중 메모'})
        self.client.post(self.url+'/run').raise_for_status()
        self.assertFalse(self.library.requests.store.renew(self.key,old_owner))
        self.assertTrue(self.work())
        self.assertEqual(self.library.requests.read_inputs(self.key), original)
        self.assertEqual(self.client.get(self.url).json()['status'], 'completed')
        self.assertEqual(self.gateway.calls, 1)

    def test_running_worker_renews_ownership_on_independent_connection(self):
        from folio.report_requests import ReportRequests
        observed = []
        @contextmanager
        def controlled_ticks(renew):
            def tick():
                with self.library.catalog.engine.begin() as c:
                    c.execute(sa.text('update report_requests set owner_until=:deadline where id=:key'),
                              {'key':self.key,'deadline':time.time()+4})
                observed.append(renew())
                with self.library.catalog.engine.connect() as c:
                    deadline=c.scalar(sa.text('select owner_until from report_requests where id=:key'),{'key':self.key})
                    observed.append(deadline>time.time()+10)
            self.gateway.after_send = tick
            yield
        service=ReportRequests(self.library.requests.store,controlled_ticks)
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(service.work_once(self.gateway,self.access))
        self.assertEqual(observed,[True,True])
        self.assertEqual(self.client.get(self.url).json()['status'],'completed')

    def test_restoring_transmission_permission_does_not_revive_approved_result(self):
        doc = self.client.get(self.url).json()['sources'][0]
        def toggle():
            self.library.update_material(doc,1,{'local':True})
            self.library.update_material(doc,2,{'local':False})
        self.gateway.after_send = toggle
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.client.get('/api/reports').json(), [])
        self.assertEqual(self.client.get(self.url).json()['status'],'discarded')
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)

    def test_failure_committing_completed_job_rolls_back_document_and_citations(self):
        engine=self.library.catalog.engine
        with engine.begin() as c:
            if engine.dialect.name=='postgresql':
                c.exec_driver_sql("""CREATE FUNCTION reject_completion() RETURNS trigger LANGUAGE plpgsql
                    AS $$ BEGIN RAISE EXCEPTION 'fixture'; END; $$""")
                c.exec_driver_sql("""CREATE TRIGGER reject_completion BEFORE UPDATE ON report_requests
                    FOR EACH ROW WHEN (NEW.state='completed') EXECUTE FUNCTION reject_completion()""")
            else:
                c.exec_driver_sql("""CREATE TRIGGER reject_completion BEFORE UPDATE ON report_requests
                    WHEN NEW.state='completed' BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        self.client.post(self.url+'/run').raise_for_status()
        self.assertTrue(self.work())
        self.assertEqual(self.gateway.calls,1)
        self.assertEqual(self.client.get(self.url).json()['status'],'held')
        self.assertEqual(self.client.get('/api/reports').json(),[])
        self.assertFalse(self.work())
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)

    def test_heartbeat_runs_while_transport_waits_and_stops_on_exit(self):
        from folio.lease_heartbeat import maintain_report_lease
        from folio.report_requests import ReportRequests
        running,renewed=threading.Event(),threading.Event()
        threads=[]
        def maintain(renew):
            def tick():
                success=renew()
                if success and running.is_set():
                    threads.append(threading.current_thread())
                    renewed.set()
                return success
            return maintain_report_lease(tick,interval=0.02)
        def wait_for_tick():
            running.set()
            if not renewed.wait(5): raise RuntimeError('no renewal')
        self.gateway.after_send=wait_for_tick
        self.client.post(self.url+'/run').raise_for_status()
        service=ReportRequests(self.library.requests.store,maintain)
        self.assertTrue(service.work_once(self.gateway,self.access))
        self.assertTrue(renewed.is_set())
        self.assertFalse(threads[-1].is_alive())
        self.assertEqual(self.client.get(self.url).json()['status'],'completed')

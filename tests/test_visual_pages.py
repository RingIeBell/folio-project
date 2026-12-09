import io
import os
import tempfile
import unittest
import sqlalchemy as sa
from pathlib import Path
from uuid import uuid4
from folio.bootstrap import assemble
from folio.domain import Conflict


class VisualPages(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        url=None
        postgres=os.getenv('FOLIO_QA_POSTGRES')
        if postgres:
            database='visual_test_'+uuid4().hex
            admin=sa.create_engine(postgres,isolation_level='AUTOCOMMIT')
            self.addCleanup(admin.dispose)
            def drop_database():
                with admin.connect() as c:c.exec_driver_sql('DROP DATABASE '+database)
            with admin.connect() as c:c.exec_driver_sql('CREATE DATABASE '+database)
            self.addCleanup(drop_database)
            url=sa.engine.make_url(postgres).set(database=database)
        self.lib=assemble(Path(temp.name),url)
        self.addCleanup(self.lib.catalog.close)
        doc=self.lib.ingest('sample.pdf',io.BytesIO(b'fixture'))
        job=self.lib.catalog.claim()
        from folio.domain import Passage
        self.lib.catalog.finish(job,[Passage('1쪽','기존 본문')],'ready','',page_count=2)
        self.lib.update_material(doc['id'],0,{'local':False})
        self.id=doc['id']
        self.calls=[]
        self.render=lambda path,page:b'page'+str(page).encode()
        self.ocr=lambda image:'인식된 글자'
        def vision(image,text,authorize):
            authorize()
            self.calls.append(image)
            return '그래프 해석'
        self.vision=vision

    def analyze(self,request=None,page=1,allow=lambda:True):
        return self.lib.analyze_visual_page(self.id,page,request or str(uuid4()),allow,
                                            self.render,self.ocr,self.vision)

    def test_automatic_recovery_applies_text_and_clears_only_resolved_warning(self):
        import sqlalchemy as sa
        from folio.adapters import docs
        with self.lib.catalog.engine.begin() as c:
            c.execute(sa.update(docs).where(docs.c.id==self.id).values(
                status='partial',reason='1쪽 글자 인식 확인 필요 · 2쪽 글자 인식 확인 필요'))
        def transcribe(image,text,authorize):
            authorize()
            return '원본에서 확인한 본문'
        result=self.lib.recover_uncertain_page(self.id,1,lambda:True,self.render,transcribe)
        self.assertEqual(result['state'],'applied')
        self.assertEqual(self.lib.catalog.excerpts(self.id)[0]['text'],'원본에서 확인한 본문')
        self.assertEqual(self.lib.catalog.get(self.id)['reason'],'2쪽 글자 인식 확인 필요')

    def test_automatic_recovery_preserves_user_correction(self):
        from sqlalchemy import update
        from folio.adapters import docs
        self.lib.correct_passage(self.id,1,0,'사용자 교정')
        with self.lib.catalog.engine.begin() as c:
            c.execute(update(docs).where(docs.c.id==self.id).values(status='partial',reason='1쪽 글자 인식 확인 필요'))
        result=self.lib.recover_uncertain_page(self.id,1,lambda:True,self.render,lambda image,text,authorize:'AI')
        self.assertNotEqual(result['state'],'applied')
        self.assertEqual(self.lib.catalog.excerpts(self.id)[0]['text'],'사용자 교정')

    def test_analyzed_page_survives_restart_and_requires_explicit_apply(self):
        key=str(uuid4())
        result=self.analyze(key)
        self.assertEqual((result['ocr'],result['description']),('인식된 글자','그래프 해석'))
        self.assertEqual(self.calls,[b'page1'])
        self.assertEqual(self.analyze(key),result)
        self.assertEqual(self.calls,[b'page1'])
        self.assertNotIn('그래프 해석',[p['text'] for p in self.lib.catalog.excerpts(self.id)])
        self.lib.apply_visual_page(self.id,key,1)
        self.assertEqual(self.lib.search('그래프 해석')[0]['doc_id'],self.id)
        self.assertIn('그래프 해석',[p['text'] for p in self.lib.catalog.excerpts(self.id)])
        self.assertEqual(self.lib.visual_pages(self.id)[0]['state'],'applied')

    def test_blocked_policy_and_account_prevent_transfer(self):
        with self.assertRaises(PermissionError):
            self.analyze(allow=lambda:False)
        self.assertEqual(self.calls,[])
        self.lib.update_material(self.id,1,{'local':True})
        with self.assertRaises(PermissionError):self.analyze()
        self.assertEqual(self.calls,[])

    def test_late_response_cannot_apply_after_user_edit_and_failure_does_not_repeat(self):
        def failing(image,text,authorize):
            authorize()
            self.calls.append(image)
            raise TimeoutError()
        self.vision=failing
        key=str(uuid4())
        result=self.analyze(key)
        self.assertEqual(result['state'],'unknown')
        self.assertEqual(self.analyze(key)['state'],'unknown')
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(Conflict):self.lib.apply_visual_page(self.id,key,1)

    def test_policy_reversal_during_send_discards_result_and_blocks_next_page(self):
        def revoke(image,text,authorize):
            authorize()
            self.calls.append(image)
            self.lib.update_material(self.id,1,{'local':True})
            self.lib.update_material(self.id,2,{'local':False})
            return '해석'
        self.vision=revoke
        result=self.analyze(page=1)
        self.assertEqual(result['state'],'discarded')
        with self.assertRaises(Conflict):self.lib.apply_visual_page(self.id,result['id'],3)
        self.assertEqual(self.calls,[b'page1'])

    def test_approval_is_serialized_against_policy_changes(self):
        def change_before_approval(image,text,authorize):
            self.lib.update_material(self.id,1,{'local':True})
            authorize()
            self.calls.append(image)
            return '잘못된 해석'
        self.vision=change_before_approval
        with self.assertRaises(PermissionError):self.analyze()
        self.assertEqual(self.calls,[])

    def test_applied_description_is_in_new_report_snapshot_and_survives_reextraction(self):
        from folio.domain import Passage
        another=self.lib.ingest('second.txt',io.BytesIO(b'other'))
        self.lib.work_once()
        self.lib.update_material(another['id'],0,{'local':False})
        before=str(uuid4())
        self.lib.requests.submit(before,'','목적',[self.id,another['id']],[])
        result=self.analyze()
        self.lib.apply_visual_page(self.id,result['id'],1)
        after=str(uuid4())
        self.lib.requests.submit(after,'','목적',[self.id,another['id']],[])
        self.assertEqual([p['text'] for p in self.lib.requests.read_inputs(before)[0]['passages']],['기존 본문'])
        self.assertEqual([p['text'] for p in self.lib.requests.read_inputs(after)[0]['passages']],['기존 본문','그래프 해석'])
        self.lib.update_material(self.id,2,{'retry':True})
        job=self.lib.catalog.claim()
        self.lib.catalog.finish(job,[Passage('1쪽','기존 본문')],'ready','',page_count=2)
        self.assertEqual([p['text'] for p in self.lib.catalog.excerpts(self.id)],['기존 본문','그래프 해석'])

    def test_personal_http_denies_unverified_subscription_before_reading_image(self):
        from unittest.mock import Mock
        from fastapi.testclient import TestClient
        from folio.web import build
        gateway=Mock()
        gateway.subscription_session.return_value={'linked':False}
        with TestClient(build(self.lib,gateway=gateway),base_url='http://localhost',
                        headers={'X-Folio':'1'}) as client:
            response=client.post('/api/documents/'+self.id+'/visual-pages',
                                 json={'request_id':str(uuid4()),'page':1})
            self.assertEqual(response.status_code,403)
            self.assertIn('ChatGPT',response.json()['detail'])
            self.assertNotIn('자료는 외부 전송할 수 없습니다',response.json()['detail'])
        gateway.describe_image.assert_not_called()
        self.assertEqual(self.lib.visual_pages(self.id),[])

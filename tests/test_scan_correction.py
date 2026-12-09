import io
import os
import tempfile
import unittest
import sqlalchemy as sa
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.domain import Conflict


class ScanCorrection(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        url=None
        postgres=os.getenv('FOLIO_QA_POSTGRES')
        if postgres:
            database='correction_test_'+uuid4().hex
            admin=sa.create_engine(postgres,isolation_level='AUTOCOMMIT')
            self.addCleanup(admin.dispose)
            def drop_database():
                with admin.connect() as c:
                    c.exec_driver_sql('DROP DATABASE '+database)
            with admin.connect() as c:
                c.exec_driver_sql('CREATE DATABASE '+database)
            self.addCleanup(drop_database)
            url=sa.engine.make_url(postgres).set(database=database)
        self.lib=assemble(Path(temp.name),url)
        self.addCleanup(self.lib.catalog.close)
        self.doc=self.lib.ingest('ocr.txt',io.BytesIO('잘못 인식된 원문\n두번째 본문'.encode()))
        self.lib.work_once()
        self.key=self.doc['id']
        self.lib.update_material(self.key,0,{'local':False})
        self.client=TestClient(__import__('folio.web',fromlist=['build']).build(self.lib,Path(temp.name)/'auth'),
                               base_url='http://localhost',headers={'X-Folio':'1'})
        self.addCleanup(self.client.close)

    def test_correction_is_searchable_and_future_snapshots_use_it_without_changing_old_snapshot(self):
        second=self.lib.ingest('second.txt',io.BytesIO('다른 자료'.encode()))
        self.lib.work_once()
        self.lib.update_material(second['id'],0,{'local':False})
        old=str(uuid4())
        self.lib.requests.submit(old,'','비교',[self.key,second['id']],[])
        url=f'/api/documents/{self.key}/passages/0'
        response=self.client.patch(url,json={'rev':1,'text':'정정된 검색어'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.lib.requests.read_inputs(old)[0]['passages'][0]['text'],'잘못 인식된 원문')
        self.assertEqual(self.lib.search('정정된 검색어')[0]['doc_id'],self.key)
        new=str(uuid4())
        self.lib.requests.submit(new,'','비교',[self.key,second['id']],[])
        self.assertEqual(self.lib.requests.read_inputs(new)[0]['passages'][0]['text'],'정정된 검색어')
        self.assertEqual(self.client.patch(url,json={'rev':1,'text':'오래된 편집'}).status_code,409)

    def test_all_passage_edits_save_together_and_reject_stale_revision(self):
        url=f'/api/documents/{self.key}/passages'
        payload={'rev':1,'changes':[{'seq':0,'text':'첫 교정'},{'seq':1,'text':'둘째 교정'}]}
        response=self.client.patch(url,json=payload)
        self.assertEqual(response.status_code,200,response.text)
        rows=self.client.get(url).json()
        self.assertEqual([row['text'] for row in rows],['첫 교정','둘째 교정'])
        self.assertEqual([row['original_text'] for row in rows],['잘못 인식된 원문','두번째 본문'])
        self.assertEqual(self.client.patch(url,json=payload).status_code,409)
        self.assertEqual(self.client.patch(url,json={'rev':2,'changes':[{'seq':0,'text':'손실'},{'seq':99,'text':'없음'}]}).status_code,404)
        self.assertEqual(self.client.get(url).json()[0]['text'],'첫 교정')

    def test_reextract_preserves_correction_and_original_text(self):
        url=f'/api/documents/{self.key}/passages/0'
        self.assertEqual(self.client.patch(url,json={'rev':1,'text':'직접 고친 내용'}).status_code,200)
        self.lib.update_material(self.key,2,{'retry':True})
        self.lib.work_once()
        rows=self.client.get(f'/api/documents/{self.key}/passages').json()
        self.assertEqual(rows[0]['text'],'직접 고친 내용')
        self.assertEqual(rows[0]['original_text'],'잘못 인식된 원문')

    def test_reextract_repairs_other_passages_without_overwriting_user_correction(self):
        from folio.domain import Passage
        self.client.patch(f'/api/documents/{self.key}/passages/0',json={'rev':1,'text':'내가 고친 내용'}).raise_for_status()
        self.lib.update_material(self.key,2,{'retry':True})
        self.lib.extractor=lambda path,name:([Passage('1행','개선된 첫 줄'),Passage('2행','개선된 둘째 줄')],[])
        self.lib.work_once()
        rows=self.client.get(f'/api/documents/{self.key}/passages').json()
        self.assertEqual(rows[0]['text'],'내가 고친 내용')
        self.assertEqual(rows[0]['original_text'],'잘못 인식된 원문')
        self.assertEqual(rows[1]['text'],'개선된 둘째 줄')
        self.assertEqual(self.lib.catalog.get(self.key)['status'],'partial')

    def test_changed_extraction_does_not_attach_correction_to_another_passage(self):
        from folio.domain import Passage
        url=f'/api/documents/{self.key}/passages/0'
        self.client.patch(url,json={'rev':1,'text':'보존할 교정'}).raise_for_status()
        self.lib.update_material(self.key,2,{'retry':True})
        self.lib.extractor=lambda path,name:([Passage('1행','다르게 판독한 글자')],[])
        self.lib.work_once()
        rows=self.client.get(f'/api/documents/{self.key}/passages').json()
        self.assertEqual(rows[0]['text'],'보존할 교정')
        self.assertEqual(rows[0]['original_text'],'잘못 인식된 원문')
        self.assertEqual(self.lib.catalog.get(self.key)['status'],'partial')

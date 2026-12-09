import io
import os
import tempfile
import unittest
from pathlib import Path
from folio.bootstrap import assemble
from folio.domain import Conflict
from folio.adapters import parts,extraction_versions,reports,requests,inputs
import sqlalchemy as sa

class CaptureCleanup(unittest.TestCase):
    def test_removes_only_unedited_capture_transcriptions_and_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);lib=assemble(root,os.environ.get('FOLIO_CAPTURE_TEST_DATABASE_URL') or 'sqlite:///'+(root/'db').as_posix())
            try:
                doc=lib.ingest('자료.txt',io.BytesIO('설명 본문'.encode()));lib.work_once();key=doc['id']
                prefix='[이미지에서 인식한 글자 · 원문 확인 필요]\\n'
                with lib.catalog.engine.begin() as c:
                    c.execute(parts.insert(),[{'doc_id':key,'seq':1,'locator':'1쪽 · 그림 1 · 이미지 글자','text':prefix+'캡처 글자','original_text':prefix+'캡처 글자','focus':''}, {'doc_id':key,'seq':2,'locator':'1쪽 · 그림 2 · 이미지 글자','text':prefix+'사용자 교정 전','original_text':prefix+'사용자 교정 전','focus':''}])
                lib.correct_passage(key,0,2,prefix+'사용자 교정 후')
                with self.assertRaises(Conflict):lib.remove_capture_transcriptions(key,0)
                outcome=lib.remove_capture_transcriptions(key,1)
                self.assertEqual(outcome['removed'],1)
                rows=lib.catalog.excerpts(key,0,20)
                self.assertEqual([r['seq'] for r in rows],[0,2])
                self.assertEqual(lib.catalog.get(key)['passage_count'],2)
                self.assertEqual(rows[0]['text'],'설명 본문');self.assertIn('사용자 교정 후',rows[1]['text'])
                with lib.catalog.engine.connect() as c:
                    history=list(c.execute(sa.select(extraction_versions.c.passages).where(extraction_versions.c.doc_id==key)).scalars())
                self.assertTrue(any(any(p['seq']==1 and '캡처 글자' in p['text'] for p in h) for h in history))
                self.assertEqual(lib.remove_capture_transcriptions(key,2)['removed'],0)
            finally:lib.catalog.close()

    def test_cited_capture_and_pending_request_are_protected(self):
        import time
        from uuid import uuid4
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);lib=assemble(root,os.environ.get('FOLIO_CAPTURE_TEST_DATABASE_URL') or 'sqlite:///'+(root/'db').as_posix())
            try:
                doc=lib.ingest('자료.txt',io.BytesIO('설명'.encode()));lib.work_once();key=doc['id'];prefix='[이미지에서 인식한 글자 · 원문 확인 필요]\n'
                with lib.catalog.engine.begin() as c:
                    c.execute(parts.insert(),[{'doc_id':key,'seq':1,'locator':'1쪽 · 그림 1 · 이미지 글자','text':prefix+'인용','original_text':prefix+'인용','focus':''},{'doc_id':key,'seq':2,'locator':'1쪽 · 그림 2 · 이미지 글자','text':prefix+'미인용','original_text':prefix+'미인용','focus':''}])
                    c.execute(reports.insert().values(id=str(uuid4()),revision=0,document={'citations':[{'id':key,'seq':1}]},latest_request=str(uuid4())))
                result=lib.remove_capture_transcriptions(key,0);self.assertEqual(result['removed'],1)
                self.assertEqual([p['seq'] for p in lib.catalog.excerpts(key,0,10)],[0,1])
                rid=str(uuid4())
                with lib.catalog.engine.begin() as c:
                    c.execute(requests.insert().values(id=rid,input={},state='awaiting_subscription',created=time.time()))
                    c.execute(inputs.insert().values(request_id=rid,ordinal=0,doc_id=key,metadata={}))
                with self.assertRaises(Conflict):lib.remove_capture_transcriptions(key,1)
            finally:lib.catalog.close()

    def test_image_only_and_embedded_visual_sources_keep_their_locators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);lib=assemble(root,os.environ.get('FOLIO_CAPTURE_TEST_DATABASE_URL') or 'sqlite:///'+(root/'db').as_posix())
            try:
                doc=lib.ingest('자료.txt',io.BytesIO('다른 설명'.encode()));lib.work_once();key=doc['id'];text='[AI 이미지 판독 · 원문 확인 필요]\n캡처에 적힌 글자'
                with lib.catalog.engine.begin() as c:
                    c.execute(parts.insert(),[{'doc_id':key,'seq':1,'locator':'슬라이드 1 · 시각 자료','text':text,'original_text':text,'focus':''},{'doc_id':key,'seq':2,'locator':'내부 그림 2','text':text,'original_text':text,'focus':''},{'doc_id':key,'seq':3,'locator':'2쪽 · 그림 abc · AI 판독','text':text,'original_text':text,'focus':''}])
                result=lib.remove_capture_transcriptions(key,0);self.assertEqual(result['removed'],3)
                rows=lib.catalog.excerpts(key,0,10);self.assertEqual([r['seq'] for r in rows],[0,1,2]);self.assertIn('원본 슬라이드',rows[1]['text']);self.assertIn('내부 그림 2',rows[2]['text'])
            finally:lib.catalog.close()

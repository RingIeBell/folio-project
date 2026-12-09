import io
import os
import tempfile
import unittest
from pathlib import Path
from folio.bootstrap import assemble
from folio.domain import Passage,Conflict
from folio.extraction_recovery import recovery_plan

BAD=lambda text:'손상' in text

class ExtractionRecovery(unittest.TestCase):
    def test_selects_only_corrupted_parts_and_preserves_user_edits(self):
        old=[{'seq':0,'locator':'1쪽','text':'손상 글자','original_text':'손상 글자'},
             {'seq':1,'locator':'2쪽','text':'사용자 수정 손상','original_text':'손상 글자'},
             {'seq':2,'locator':'3쪽','text':'손상 글자','original_text':'손상 글자'},
             {'seq':3,'locator':'4쪽','text':'정상','original_text':'정상'}]
        fresh=[Passage(x['locator'],'올바른 글자') for x in old]
        changes=recovery_plan(old,fresh,{('2쪽',0),('3쪽',0)},BAD)
        self.assertEqual([c['seq'] for c in changes],[0,2])
        self.assertTrue(changes[1]['noop_correction'])
    def test_rejects_changed_structure_or_bad_replacement(self):
        old=[{'seq':0,'locator':'1쪽','text':'손상','original_text':'손상'}]
        self.assertEqual(recovery_plan(old,[Passage('2쪽','복구')],set(),BAD),[])
        self.assertEqual(recovery_plan(old,[Passage('1쪽','손상도 있음')],set(),BAD),[])
        self.assertEqual(recovery_plan(old,[],set(),BAD),[])
    def test_image_transcriptions_append_without_shifting_old_references_and_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=assemble(Path(tmp),os.environ.get('FOLIO_RECOVERY_TEST_DATABASE_URL') or 'sqlite:///'+(Path(tmp)/'db').as_posix())
            try:
                doc=lib.ingest('y.txt',io.BytesIO('첫 줄\n둘째 줄'.encode()));lib.work_once()
                rows=[dict(locator='슬라이드 2 · 그림 1 · AI 판독',text='[AI 이미지 판독 · 원문 확인 필요]\n본문')]
                with self.assertRaises(Conflict):lib.catalog.append_image_transcriptions(doc['id'],9,rows)
                result=lib.catalog.append_image_transcriptions(doc['id'],0,rows)
                self.assertEqual(result['updated'],1)
                parts=lib.catalog.excerpts(doc['id'],0,10)
                self.assertEqual([(x['seq'],x['text']) for x in parts[:2]],[(0,'첫 줄'),(1,'둘째 줄')])
                self.assertEqual(parts[-1]['locator'],rows[0]['locator'])
                self.assertEqual(lib.catalog.get(doc['id'])['status'],'partial')
                self.assertEqual(lib.catalog.append_image_transcriptions(doc['id'],1,rows)['updated'],0)
                lib.update_material(doc['id'],1,{'retry':True});lib.work_once()
                after=lib.catalog.excerpts(doc['id'],0,10)
                self.assertEqual(after[-1]['locator'],rows[0]['locator'])
                self.assertEqual(after[-1]['text'],rows[0]['text'])
                self.assertEqual(lib.catalog.get(doc['id'])['status'],'partial')
            finally:lib.catalog.close()

    def test_image_only_slide_transcription_survives_reextraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=assemble(Path(tmp),os.environ.get('FOLIO_RECOVERY_TEST_DATABASE_URL') or 'sqlite:///'+(Path(tmp)/'db').as_posix())
            try:
                doc=lib.ingest('slide.txt',io.BytesIO('원본'.encode()))
                placeholder='[추출된 글자가 없어 원본 슬라이드 이미지를 확인해야 합니다.]'
                lib.extractor=lambda path,name:([Passage('슬라이드 1 · 시각 자료',placeholder)],[])
                lib.work_once();snap=lib.catalog.recovery_snapshot(doc['id'])
                changes=recovery_plan(snap['passages'],[Passage('슬라이드 1 · 시각 자료','[AI 이미지 판독 · 원문 확인 필요]\n복구된 본문')],set(),lambda t:placeholder in t)
                lib.catalog.apply_extraction_recovery(doc['id'],0,changes,partial_reason='이미지 확인 필요')
                lib.update_material(doc['id'],1,{'retry':True});lib.work_once()
                self.assertIn('복구된 본문',lib.catalog.excerpts(doc['id'],0,10)[0]['text'])
                self.assertEqual(lib.catalog.get(doc['id'])['status'],'partial')
            finally:lib.catalog.close()

    def test_atomic_recovery_preserves_snapshot_and_refuses_stale_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=assemble(Path(tmp),os.environ.get('FOLIO_RECOVERY_TEST_DATABASE_URL') or 'sqlite:///'+(Path(tmp)/'db').as_posix())
            try:
                doc=lib.ingest('x.txt',io.BytesIO('손상 글자\n정상'.encode()));lib.work_once()
                snapshot=lib.catalog.recovery_snapshot(doc['id'])
                changes=recovery_plan(snapshot['passages'],[Passage('1행','올바른 글자'),Passage('2행','정상')],set(),BAD)
                with self.assertRaises(Conflict):lib.catalog.apply_extraction_recovery(doc['id'],99,changes)
                result=lib.catalog.apply_extraction_recovery(doc['id'],0,changes)
                self.assertEqual(result['updated'],1)
                self.assertEqual(lib.catalog.excerpts(doc['id'],0,10)[0]['text'],'올바른 글자')
                self.assertEqual(lib.catalog.get(doc['id'])['rev'],1)
                snap=lib.catalog.recovery_snapshot(doc['id'])
                further=recovery_plan(snap['passages'],[Passage('1행','다시 올바름'),Passage('2행','정상')],set(),lambda text:text=='올바른 글자')
                lib.catalog.apply_extraction_recovery(doc['id'],1,further,partial_reason='이미지 AI 판독 결과 확인 필요')
                self.assertEqual(lib.catalog.get(doc['id'])['status'],'partial')
                self.assertIn('이미지 AI 판독',lib.catalog.get(doc['id'])['reason'])
            finally:lib.catalog.close()

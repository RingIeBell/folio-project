import io
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import Mock

from folio.bootstrap import assemble
from folio.domain import Conflict


class GeneratedReports(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib=assemble(Path(tmp.name),"sqlite:///"+(Path(tmp.name)/"db").as_posix())
        self.addCleanup(self.lib.catalog.close)
        self.ids=[]
        for i in range(3):
            d=self.lib.ingest(f"doc{i}.txt",io.BytesIO(f"cover\nbody {i}".encode()))
            self.lib.work_once()
            self.lib.update_material(d['id'],0,{'local':False})
            self.ids.append(d['id'])
        self.service=self.lib.requests

    def submit(self, ids=None, target=None, base=None):
        key=str(uuid4())
        self.service.submit(key,'복습','개념 비교',ids or self.ids[:2],[],target,base)
        return key

    def generate(self, receipt, items):
        self.assertEqual(receipt['purpose'],'개념 비교')
        citations=[{'id':d['id'],'seq':1} for d in items if d['role']=='source']
        return {'title':'복습','text':'핵심 차이 '+' '.join(f'[{n}]' for n in range(1,len(citations)+1)),
                'citations':citations}

    def test_initial_edit_regeneration_candidate_and_trash(self):
        key=self.submit()
        self.service.run(key,self.generate,lambda:True)
        doc=self.service.reports()[0]
        self.assertEqual(doc['id'],key)
        self.assertEqual(doc['citations'][0]['locator'],'2행')
        self.assertEqual(doc['citations'][0]['version'],self.ids[0])
        self.service.edit(key,0,{'text':''})
        stale=self.submit(self.ids,key,1)
        self.service.edit(key,1,{'text':'직접 수정'})
        self.service.run(stale,self.generate,lambda:True)
        doc=self.service.reports()[0]
        self.assertEqual(doc['text'],'직접 수정')
        self.assertEqual(doc['candidate']['base'],1)
        with self.assertRaises(Conflict):self.service.apply(key,2)
        fresh=self.submit(self.ids,key,2)
        self.service.run(fresh,self.generate,lambda:True)
        self.service.apply(key,2)
        self.assertEqual(self.service.reports()[0]['ids'],self.ids)
        self.service.edit(key,3,{'trash':True})
        self.assertTrue(self.service.reports()[0]['trash'])
        self.assertEqual(len(self.lib.list_materials()),3)
        self.service.edit(key,4,{'trash':False})
        self.assertFalse(self.service.reports()[0]['trash'])

    def test_ai_image_review_warning_does_not_block_report_request(self):
        added=self.lib.catalog.append_image_transcriptions(self.ids[0],1,[dict(locator='1쪽 · 그림 1 · AI 판독',text='[AI 이미지 판독 · 원문 확인 필요]\n판독된 내용')])
        self.assertEqual(added['updated'],1)
        key=self.submit();self.service.run(key,self.generate,lambda:True)
        self.assertEqual(self.service.reports()[0]['id'],key)

    def test_cost_policy_denial_and_changed_policy_after_dispatch(self):
        key=self.submit()
        generator=Mock()
        with self.assertRaises(PermissionError):self.service.run(key,generator,lambda:False)
        generator.assert_not_called()
        def revoke(receipt,items):
            self.lib.update_material(self.ids[0],1,{'local':True})
            return self.generate(receipt,items)
        with self.assertRaises(PermissionError):self.service.run(key,revoke,lambda:True)
        self.assertEqual(self.service.reports(),[])
        with self.assertRaises((Conflict,PermissionError)):self.service.run(key,generator,lambda:True)
        generator.assert_not_called()

    def test_invalid_evidence_never_publishes_or_retries_unknown_outcome(self):
        key=self.submit()
        invalid=Mock(return_value={'title':'x','text':'x','citations':[{'id':self.ids[0],'seq':999}]})
        with self.assertRaises(ValueError):self.service.run(key,invalid,lambda:True)
        with self.assertRaises(Conflict):self.service.run(key,invalid,lambda:True)
        self.assertEqual(invalid.call_count,1)
        self.assertEqual(self.service.reports(),[])

    def test_citation_numbers_must_match_all_and_only_real_source_references(self):
        refs=[{'id':id,'seq':1} for id in self.ids[:2]]
        cases=[
            ('번호 없음',refs),
            ('없는 번호 [1] [3]',refs),
            ('누락된 번호 [1]',refs),
            ('잘못된 번호 [0] [1] [2]',refs),
            ('범위 밖 자료 [1] [2]',[refs[0],{'id':self.ids[2],'seq':1}]),
        ]
        for text,citations in cases:
            with self.subTest(text=text):
                key=self.submit()
                with self.assertRaises(ValueError):
                    self.service.run(key,lambda receipt,items:dict(title='제목',text=text,citations=citations),lambda:True)
                self.assertNotIn(key,[report['id'] for report in self.service.reports()])

    def test_purposes_preserved_with_valid_repeated_citations(self):
        for purpose in ('시험 공부','발표 준비','두 주장 비교'):
            key=str(uuid4())
            self.service.submit(key,'제목',purpose,self.ids[:2],[])
            def generate(receipt,items):
                self.assertEqual(receipt['purpose'],purpose)
                return dict(title='제목',text='첫 주장 [1]과 예외 [2], 다시 [1]',
                            citations=[dict(id=item['id'],seq=1) for item in items])
            self.service.run(key,generate,lambda:True)
            self.assertEqual(next(r for r in self.service.reports() if r['id']==key)['purpose'],purpose)

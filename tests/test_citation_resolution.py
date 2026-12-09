import io
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from folio.bootstrap import assemble
from folio.citation_resolution import resolve_citation

class CitationResolution(unittest.TestCase):
    def setUp(self):
        self.ref={'id':'doc','version':'v1','seq':0,'locator':'1쪽','quote':'기존 문장'}
        self.doc={'version':'v1','deleted':False,'rev':2}
        self.old={'seq':0,'locator':'1쪽','text':'기존 문장','original_text':'추출된 본문'}
    def test_unique_quote_relocates_without_rewriting_original(self):
        row={'seq':4,'locator':'3쪽','text':'기존 문장','original_text':'추출된 본문'}
        result=resolve_citation(self.ref,self.doc,[row],[])
        self.assertEqual((result['status'],result['seq'],result['locator']),('moved',4,'3쪽'))
        self.assertEqual(self.ref['locator'],'1쪽')
    def test_corrected_source_is_anchored_via_saved_origin(self):
        row={'seq':4,'locator':'3쪽','text':'수정한 문장','original_text':'추출된 본문'}
        result=resolve_citation(self.ref,self.doc,[row],[[self.old]])
        self.assertEqual((result['status'],result['seq'],result['locator'],result['text']),('changed',4,'3쪽','수정한 문장'))
    def test_ambiguous_missing_or_changed_version_is_not_guessed(self):
        duplicate=[{'seq':1,'locator':'2쪽','text':'기존 문장','original_text':'x'}, {'seq':2,'locator':'3쪽','text':'기존 문장','original_text':'x'}]
        for doc,rows,history in [(self.doc,duplicate,[]),(self.doc,[],[[self.old]]),({'version':'v2','deleted':False},duplicate,[]),({'version':'v1','deleted':True},duplicate,[])]:
            with self.subTest(doc=doc,rows=rows):self.assertEqual(resolve_citation(self.ref,doc,rows,history)['status'],'unavailable')
        altered=[{'seq':0,'locator':'1쪽','text':'새 본문','original_text':'다른 본문'}]
        self.assertEqual(resolve_citation(self.ref,self.doc,altered,[[self.old]])['status'],'unavailable')

class CitationIntegration(unittest.TestCase):
    def test_correction_updates_current_view_without_mutating_saved_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=assemble(Path(tmp),os.environ.get('FOLIO_CITATION_TEST_DATABASE_URL') or 'sqlite:///'+(Path(tmp)/'db').as_posix())
            try:
                ids=[]
                for text in ['첫 줄\n원래 내용','다른 자료\n인용 내용']:
                    d=lib.ingest('자료.txt',io.BytesIO(text.encode()));lib.work_once();lib.update_material(d['id'],0,{'local':False});ids.append(d['id'])
                key=str(uuid4());lib.requests.submit(key,'정리','공부',ids,[],None,None)
                lib.requests.run(key,lambda receipt,items:{'title':'정리','text':'내용 [1] [2]','citations':[{'id':item['id'],'seq':1} for item in items]},lambda:True)
                original=lib.requests.reports()[0]
                lib.correct_passage(ids[0],1,1,'고친 내용')
                viewed=lib.reports_with_current_citations()[0]
                self.assertEqual(viewed['citations'][0]['quote'],'원래 내용')
                self.assertEqual(viewed['citations'][0]['current']['status'],'changed')
                self.assertEqual(viewed['citations'][0]['current']['text'],'고친 내용')
                self.assertEqual(lib.requests.reports()[0],original)
                from fastapi.testclient import TestClient
                from folio.web import build
                client=TestClient(build(lib,Path(tmp)/'auth'),base_url='http://127.0.0.1:8765')
                response=client.get('/api/reports')
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json()[0]['citations'][0]['current']['text'],'고친 내용')
                current=client.get(f'/api/reports/{key}/citations/0/current')
                self.assertEqual(current.status_code,200)
                self.assertEqual(current.json()['current']['status'],'changed')
                edited=client.patch(f'/api/reports/{key}',json={'rev':0,'text':'내가 쓴 정리 [1] [2]'},headers={'X-Folio':'1'})
                self.assertEqual(edited.status_code,200)
                self.assertEqual(edited.json()['citations'][0]['current']['text'],'고친 내용')
                self.assertEqual(client.get(f'/api/reports/{key}/citations/99/current').status_code,404)
            finally:lib.catalog.close()

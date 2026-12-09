import io,os,tempfile,unittest
from uuid import uuid4
import sqlalchemy as sa
from pathlib import Path
from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.web import build

class LiteralSearch(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);url=None
  if os.getenv('FOLIO_QA_POSTGRES'):
   admin=sa.create_engine(os.environ['FOLIO_QA_POSTGRES'],isolation_level='AUTOCOMMIT');self.addCleanup(admin.dispose);database='literal_test_'+uuid4().hex
   with admin.connect() as c:c.exec_driver_sql('CREATE DATABASE '+database)
   def drop():
    with admin.connect() as c:c.exec_driver_sql('DROP DATABASE '+database)
   self.addCleanup(drop);url=sa.engine.make_url(os.environ['FOLIO_QA_POSTGRES']).set(database=database)
  self.lib=assemble(Path(tmp.name),url);self.addCleanup(self.lib.catalog.close)
  self.api=TestClient(build(self.lib,Path(tmp.name)/'auth'),base_url='http://localhost',headers={'X-Folio':'1'});self.addCleanup(self.api.close)
 def add(self,name,text):
  d=self.lib.ingest(name,io.BytesIO(text.encode()));self.lib.work_once();return d
 def search(self,q):return self.api.get('/api/search',params={'q':q}).json()
 def test_only_current_title_or_current_body_containing_whole_query_matches(self):
  body=self.add('자료.txt','첫 문장\nNeural Network 구조')
  renamed=self.add('이전이름.txt','원문 별도')
  meta=self.add('다른문서.txt','관련 없는 본문')
  self.lib.update_material(renamed['id'],0,{'title':'새이름 검색어'})
  self.lib.update_material(meta['id'],0,{'note':'검색어','summary':'검색어','tags':['검색어']})
  self.assertEqual({x['doc_id'] for x in self.search('검색어')},{renamed['id']})
  self.assertEqual(self.search('이전이름'),[])
  self.assertEqual([x['doc_id'] for x in self.search('원문 별도')],[renamed['id']])
  self.assertEqual([x['doc_id'] for x in self.search('NEURAL network')],[body['id']])
  self.assertEqual(self.search('Neural 없는 단어'),[])
  self.lib.correct_passage(body['id'],0,1,'고친 특정문구')
  self.assertEqual([x['doc_id'] for x in self.search('특정문구')],[body['id']])
  self.assertEqual(self.search('NEURAL network'),[])
 def test_search_finds_word_split_across_long_passage_boundary(self):
  doc=self.add('long.txt',('a'*5998)+'NeedleSymbol'+'b'*20)
  hits=self.search('needlesymbol')
  self.assertEqual([x['doc_id'] for x in hits],[doc['id']])
  self.assertEqual(hits[0]['locator'],'1행')
 def test_search_is_literal_and_does_not_invoke_semantic_encoder(self):
  first=self.add('a.txt','코드 my_var 와 100%')
  self.add('b.txt','코드 myXvar 와 1000')
  class Trap:
   def encode(self,*_):raise AssertionError('유사도 검색은 사용하지 않습니다')
  self.lib.embedder=Trap()
  self.assertEqual([x['doc_id'] for x in self.search('my_var')],[first['id']])
  self.assertEqual([x['doc_id'] for x in self.search('100%')],[first['id']])
  self.assertEqual(self.search('  '),[])
  self.assertEqual(self.search('\x00'),[])

import unittest
from folio.classification import plan_categories
class AutoCategoryTests(unittest.TestCase):
 def rec(self,key,name,tags=None,manual=False): return dict(id=key,name=name,summary='',tags=tags or [],manual_tags=manual)
 def test_discover_topics_and_replace_wrong_automatic_category(self):
  rows=[self.rec('a','기계학습 파이썬.pptx',['브랜드 사례']),self.rec('b','기계학습 분류.txt'),self.rec('c','DB보안 암호화.pdf'),self.rec('d','DB보안 감사.pdf'),self.rec('e','전혀 다른 자료.pdf')]
  self.assertEqual(plan_categories(rows,{}),{'a':['기계학습'],'b':['기계학습'],'c':['DB보안'],'d':['DB보안'],'e':[]})
 def test_manual_category_is_preserved(self):
  rows=[self.rec('a','기계학습 파이썬.txt',['직접 분류'],True),self.rec('b','기계학습 분류.txt')]
  result=plan_categories(rows,{});self.assertNotIn('a',result);self.assertEqual(result['b'],['기계학습'])
 def test_content_similarity_joins_an_existing_group(self):
  rows=[self.rec('a','기계학습 입문.txt'),self.rec('b','기계학습 응용.txt'),self.rec('c','신경망.txt'),self.rec('d','요리.txt')]
  vectors={'a':[1,0,0],'b':[1,0,0],'c':[0.99,0.01,0],'d':[0,1,0]};result=plan_categories(rows,vectors)
  self.assertEqual(result['c'],['기계학습']);self.assertEqual(result['d'],[])
 def test_ambiguous_similarity_is_not_forced(self):
  rows=[self.rec('a','기계학습 입문.txt'),self.rec('b','기계학습 응용.txt'),self.rec('c','DB보안 입문.txt'),self.rec('d','DB보안 응용.txt'),self.rec('e','혼합자료.txt')]
  vectors={'a':[1,0],'b':[1,0],'c':[1,0.02],'d':[1,0.02],'e':[1,0.01]};self.assertEqual(plan_categories(rows,vectors)['e'],[])
 def test_generic_prefix_does_not_form_a_category(self):
  rows=[self.rec('a','자료 운동.txt'),self.rec('b','자료 미술.txt'),self.rec('c','작은 주제.txt')]
  self.assertEqual(plan_categories(rows,{}),{'a':[],'b':[],'c':[]})

 def test_related_documents_with_different_names_create_topic_from_content(self):
  rows=[self.rec('a','물가 전망.txt'),self.rec('b','금리 분석.txt')]
  rows[0]['summary']='환율 변동과 수출 전망';rows[1]['summary']='환율 변화와 금리 관계'
  self.assertEqual(plan_categories(rows,{'a':[1,0],'b':[1,0]}),{'a':['환율'],'b':['환율']})

 def test_more_than_two_related_documents_share_new_topic(self):
  rows=[self.rec('a','물가 전망.txt'),self.rec('b','금리 분석.txt'),self.rec('c','수출 동향.txt')]
  for r in rows:r['summary']='환율 변동과 경제 전망'
  self.assertEqual(plan_categories(rows,{'a':[1,0],'b':[1,0],'c':[1,0]}),{'a':['환율'],'b':['환율'],'c':['환율']})

import unittest

from folio.subscription_report import plan_chunks


class ChunkPlanning(unittest.TestCase):
    def test_each_review_prompt_exposes_only_its_actual_allowed_citations(self):
        import json
        from folio.subscription_report import compose_report
        snapshot=[dict(id='source',role='source',name='source.txt',note='',summary='',passages=[dict(seq=37,locator='37행',text='내용')]),
                  dict(id='rules',role='instruction',name='rules.txt',note='',summary='',passages=[dict(seq=4,locator='4행',text='조건')])]
        seen=[]
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            if data.get('phase')=='review':
                seen.append(data['allowed_citations'])
                return {'text':'검토','citations':data['allowed_citations']}
            return {'title':'완료','text':'본문 [1]','citations':[{'id':'source','seq':37}]}
        compose_report({'title':'제목','purpose':'공부'},snapshot,send,lambda:None,visual_provider=lambda *_:[])
        self.assertEqual(seen,[[{'id':'ref_1','seq':0}],[]])

    def test_review_uses_local_alias_and_maps_back_to_the_exact_original_passage(self):
        import json
        from folio.subscription_report import compose_report
        item=dict(id='f'*64,role='source',name='source.pdf',note='',summary='',passages=[dict(seq=21,locator='7쪽',text='사실')])
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            if data.get('phase')=='review':
                self.assertEqual(data['chunk']['id'],'ref_1')
                self.assertEqual(data['chunk']['passages'][0]['seq'],0)
                return {'text':'검토','citations':[{'id':'ref_1','seq':0}]}
            self.assertEqual(data['sources'][0]['citations'],[{'id':'ref_1','seq':0}])
            return {'title':'완료','text':'본문 [1]','citations':[{'id':'ref_1','seq':0}]}
        result=compose_report({'title':'제목','purpose':'공부'},[item],send,lambda:None,visual_provider=lambda *_:[])
        self.assertEqual(result['citations'],[{'id':'f'*64,'seq':21}])

    def test_instruction_document_citations_are_ignored_not_treated_as_source_evidence(self):
        import json
        from folio.subscription_report import compose_report
        snapshot=[dict(id='source',role='source',name='source.txt',note='',summary='',passages=[dict(seq=0,locator='1행',text='사실')]),
                  dict(id='rules',role='instruction',name='rules.txt',note='',summary='',passages=[dict(seq=5,locator='5행',text='조건')])]
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            if data.get('phase')=='review':
                c=data['chunk'];return {'text':'검토','citations':[{'id':c['id'],'seq':c['passages'][0]['seq']}]}
            self.assertEqual(data['instructions'][0]['citations'],[])
            self.assertEqual(data['sources'][0]['citations'],[{'id':'ref_1','seq':0}])
            return {'title':'완료','text':'본문 [1]','citations':[{'id':'source','seq':0}]}
        result=compose_report({'title':'제목','purpose':'공부'},snapshot,send,lambda:None,visual_provider=lambda *_:[])
        self.assertEqual(result['citations'],[{'id':'source','seq':0}])

    def test_saved_reviews_are_reused_without_sending_review_calls(self):
        from folio.subscription_report import compose_report
        import json
        snapshot=[dict(id='a',role='source',name='a',note='',summary='',passages=[dict(seq=0,locator='1',text='가'*70000)]),
                  dict(id='b',role='source',name='b',note='',summary='',passages=[dict(seq=0,locator='1',text='나'*70000)])]
        chunks=plan_chunks(snapshot)
        saved=[dict(text='저장된 검토',citations=[dict(id=c['id'],seq=0)]) for c in chunks]
        phases=[]
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            phases.append(data.get('phase','final'))
            return {'title':'완료','text':'본문 [1] [2]','citations':[{'id':'a','seq':0},{'id':'b','seq':0}]}
        result=compose_report({'title':'제목','purpose':'공부'},snapshot,send,lambda:None,cached_reviews=saved)
        self.assertEqual(phases,['final'])
        self.assertEqual(result['title'],'완료')
        with self.assertRaises(ValueError):
            compose_report({'title':'제목','purpose':'공부'},snapshot,send,lambda:None,cached_reviews=saved[:-1])

    def test_appended_image_text_is_reviewed_with_its_original_page(self):
        rows=[dict(seq=0,locator='1쪽',text='첫 쪽'),dict(seq=1,locator='2쪽',text='둘째 쪽'),dict(seq=2,locator='1쪽 · 그림 a · AI 판독',text='첫 쪽 그림')]
        chunks=plan_chunks([dict(id='a',role='source',name='a.pdf',passages=rows)])
        self.assertEqual([[p['seq'] for p in c['passages']] for c in chunks],[[0,2],[1]])
        self.assertEqual([p['seq'] for p in rows],[0,1,2])

    def test_long_passage_preserves_all_text_and_original_location(self):
        text = '가' * 180000 + '마지막 쪽 예외'
        snapshot = [dict(id='source', role='source', passages=[
            dict(seq=7, locator='마지막 쪽', text=text)])]
        chunks = plan_chunks(snapshot, limit=10000)
        fragments = [part for chunk in chunks for part in chunk['passages']]
        self.assertGreater(len(chunks), 1)
        self.assertEqual(''.join(part['text'] for part in fragments), text)
        self.assertTrue(all(chunk['id'] == 'source' and chunk['role'] == 'source' for chunk in chunks))
        self.assertTrue(all(part['seq'] == 7 and part['locator'] == '마지막 쪽' for part in fragments))
        self.assertTrue(all(len(part['text']) <= 10000 for part in fragments))
        self.assertIn('마지막 쪽 예외', fragments[-1]['text'])

    def test_instruction_sources_and_empty_passages_are_preserved(self):
        snapshot = [
            dict(id='a', role='instruction', passages=[dict(seq=0, locator='1행', text='')]),
            dict(id='b', role='source', passages=[dict(seq=1, locator='2행', text='근거')]),
        ]
        chunks = plan_chunks(snapshot, limit=20)
        self.assertEqual([(c['id'], c['role']) for c in chunks], [('a','instruction'),('b','source')])
        self.assertEqual(chunks[0]['passages'][0]['text'], '')

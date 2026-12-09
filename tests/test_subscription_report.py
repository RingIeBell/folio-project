import json
import unittest
from unittest.mock import Mock

from folio.subscription_report import compose_report


class SubscriptionReport(unittest.TestCase):
    def test_chatgpt_adapter_passes_request_cache_to_composer(self):
        from folio.chatgpt import ChatGPT
        from types import SimpleNamespace
        import tempfile
        rows=[];phases=[]
        def find(material,chunk,conditions,purpose,version):
            return next((r for r in rows if r[:5]==(material,chunk,conditions,purpose,version)),None)
        def store(material,chunk,conditions,purpose,version,result,old_purpose):
            rows.append((material,chunk,conditions,purpose,version,result,old_purpose))
        cache=SimpleNamespace(find=find,store=store,reuse=lambda result:None)
        with tempfile.TemporaryDirectory() as temp:
            gateway=ChatGPT(temp);self.addCleanup(gateway.http.close);gateway.select_model=lambda:'fixture'
            def complete(instructions,payload,permit,model=None):
                permit();data=json.loads(payload);phase=data.get('phase','final');phases.append(phase)
                if phase=='review':return {'text':'검토','citations':[{'id':data['chunk']['id'],'seq':0}]}
                return {'title':'결과','text':'본문 [1]','citations':[{'id':'a','seq':0}]}
            gateway._complete_json=complete
            def authorize():pass
            authorize.review_cache=cache;authorize.checkpoint=lambda *args:None
            item=dict(id='a',role='source',name='fixture',note='',summary='',passages=[dict(seq=0,locator='1쪽',text='본문')])
            gateway.synthesize({'title':'','purpose':'공부'},[item],authorize)
            self.assertEqual(phases,['review','final'])
            phases.clear();gateway.synthesize({'title':'','purpose':'공부'},[item],authorize)
            self.assertEqual(phases,['final'])

    def test_review_cache_reuses_unchanged_material_and_assesses_changed_purpose(self):
        class Cache:
            def __init__(self):self.rows=[];self.reused=[]
            def find(self,material,chunk,conditions,purpose,version):
                found=[r for r in self.rows if r[:3]==(material,chunk,conditions) and r[4]==version]
                return next((r for r in found if r[3]==purpose),found[0] if found else None)
            def store(self,material,chunk,conditions,purpose,version,result,old_purpose):
                self.rows.append((material,chunk,conditions,purpose,version,result,old_purpose))
            def reuse(self,result):self.reused.append(result)
        cache=Cache(); phases=[]
        docs=[dict(id='a',role='source',name='a.txt',version='v',rev=0,note='',summary='',passages=[dict(seq=0,locator='1쪽',text='가'*17000)]),
              dict(id='b',role='source',name='b.txt',version='v',rev=0,note='',summary='',passages=[dict(seq=0,locator='1쪽',text='나'*17000)])]
        def send(instructions,payload,authorize):
            data=json.loads(payload);phase=data.get('phase','final');phases.append(phase)
            if phase=='review':
                chunk=data['chunk'];return dict(text='기존 검토',citations=[dict(id=chunk['id'],seq=0)])
            if phase=='assess':return dict(sufficient=True)
            return dict(title='결과',text='본문 [1] [2]',citations=[dict(id='a',seq=0),dict(id='b',seq=0)])
        def run(purpose,items=docs,condition=''):
            def permit():pass
            permit.model='fixture-model';permit.review_cache=cache
            return compose_report(dict(title='제목',purpose=purpose,instruction_text=condition),items,send,permit,lambda stage,result:None,review_cache=cache)
        run('공부');self.assertEqual(phases.count('review'),4)
        phases.clear();run('공부');self.assertEqual(phases,['final']);self.assertEqual(len(cache.reused),4)
        phases.clear();changed=[docs[0],dict(docs[1],rev=1,passages=[dict(seq=0,locator='1쪽',text='수정'*8500)])]
        run('공부',changed);self.assertEqual(phases.count('review'),2)
        phases.clear();run('발표 준비');self.assertEqual(phases.count('assess'),4);self.assertNotIn('review',phases)
        phases.clear();run('공부',docs,'다른 조건');self.assertEqual(phases.count('review'),4)

    def test_purpose_assessment_replaces_insufficient_result_and_rejects_malformed(self):
        class Cache:
            def find(self,*args):return (*args[:3],'old-purpose',args[4],{'text':'이전 검토','citations':[{'id':'a','seq':0}]},'이전 목적')
            def store(self,*args):self.stored=args[-2]
            def reuse(self,result):raise AssertionError('목적이 달라 자동 재사용하면 안 됩니다')
        cache=Cache();doc=dict(id='a',role='source',name='a.txt',note='',summary='',passages=[dict(seq=0,locator='1쪽',text='본문')])
        def run(assessment):
            def send(instructions,payload,permit):
                data=json.loads(payload)
                return assessment if data.get('phase')=='assess' else {'title':'결과','text':'내용 [1]','citations':[{'id':'a','seq':0}]}
            def permit():pass
            permit.model='fixture'
            return compose_report({'title':'','purpose':'새 목적'},[doc],send,permit,lambda *_:None,review_cache=cache)
        run({'sufficient':False,'text':'추가 검토','citations':[{'id':'a','seq':0}]})
        self.assertEqual(cache.stored['text'],'추가 검토')
        with self.assertRaises(ValueError):run({'sufficient':'true'})

    def test_embedded_pictures_are_reviewed_with_document_context_and_distinct_citations(self):
        doc=dict(id='a',role='source',name='수업.hwpx',version='v',note='',summary='',passages=[
            dict(seq=0,locator='본문 1',text='강의의 주변 맥락'),
            dict(seq=1,locator='내부 그림 1',text='첫 그림'),dict(seq=2,locator='내부 그림 2',text='둘째 그림')])
        visual_calls=[]
        def provider(item,chunk):
            markers=[p for p in chunk['passages'] if p['locator'].startswith('내부 그림')]
            if not markers:return []
            self.assertEqual(len(markers),1);return [markers[0]['locator'].encode()]
        def send(instructions,payload,permit,images=None):
            data=json.loads(payload)
            if data.get('phase')=='review':
                chunk=data['chunk']
                if images:
                    visual_calls.append((images[0],data.get('document_context')))
                return {'text':'내용','citations':[{'id':chunk['id'],'seq':chunk['passages'][0]['seq']}]}
            return {'title':'결과','text':'근거 [1]','citations':[{'id':'a','seq':1}]}
        compose_report({'title':'','purpose':'공부'},[doc],send,lambda:None,visual_provider=provider)
        self.assertEqual(len(visual_calls),2)
        self.assertTrue(all('강의의 주변 맥락' in context for _,context in visual_calls))

    def test_gateway_injects_visuals_into_the_review_and_retains_evidence(self):
        import tempfile
        from contextlib import contextmanager
        from folio.chatgpt import ChatGPT
        seen=[]
        @contextmanager
        def factory():
            yield lambda item,chunk:[b'page-image']
        with tempfile.TemporaryDirectory() as temp:
            gateway=ChatGPT(temp,visual_factory=factory);self.addCleanup(gateway.http.close);gateway.select_model=lambda:'fixture'
            def complete(instructions,payload,permit,model=None,images=None):
                data=json.loads(payload);seen.append((data.get('phase'),images))
                if data.get('phase')=='review':return {'text':'표의 내용','citations':[{'id':'a','seq':0}]}
                return {'title':'결과','text':'표 [1]','citations':[{'id':'a','seq':0}]}
            gateway._complete_json=complete
            item=dict(id='a',role='source',name='test.pdf',version='x',note='',summary='',passages=[dict(seq=0,locator='1쪽',text='본문')])
            result=gateway.synthesize({'title':'','purpose':'공부'},[item],lambda:None)
            self.assertEqual(seen[0],('review',[b'page-image']))
            self.assertEqual(result['citations'],[{'id':'a','seq':0}])

    def test_pdf_pages_are_reviewed_with_visuals_and_sources(self):
        from folio.subscription_report import compose_report
        doc=dict(id='a',role='source',name='수업.pdf',version='v',note='',summary='',passages=[
            dict(seq=0,locator='1쪽',text='첫 쪽'),dict(seq=1,locator='2쪽',text='둘째 쪽')])
        seen=[]
        def images(item,chunk):
            self.assertEqual(item['version'],'v')
            return [b'image:'+chunk['passages'][0]['locator'].encode()]
        def send(instructions,payload,authorize,visuals=None):
            data=json.loads(payload);phase=data.get('phase','final')
            if phase=='review':
                seen.append((data['chunk']['passages'][0]['locator'],visuals))
                return {'text':'그림 내용 포함','citations':[{'id':data['chunk']['id'],'seq':data['chunk']['passages'][0]['seq']}]}
            return {'title':'결과','text':'근거 [1] [2]','citations':[{'id':'a','seq':0},{'id':'a','seq':1}]}
        result=compose_report({'title':'','purpose':'공부'},[doc],send,lambda:None,visual_provider=images)
        self.assertEqual([x[0] for x in seen],['1쪽','2쪽'])
        self.assertTrue(all(x[1] for x in seen))
        self.assertEqual(len(result['citations']),2)

    def test_study_request_excludes_exam_tips_and_requires_specific_evidence(self):
        from folio.subscription_report import INSTRUCTIONS, REVIEW_INSTRUCTIONS
        source=[dict(id='a',role='source',name='수업.pdf',note='',summary='',passages=[dict(seq=3,locator='5쪽',text='개념')])]
        send=Mock(return_value={'title':'정리','text':'내용 [1]','citations':[{'id':'a','seq':3}]})
        compose_report({'title':'','purpose':'중간고사 공부'},source,send,lambda:None)
        payload=json.loads(send.call_args.args[1])
        self.assertIn('답안',payload['content_rules'])
        self.assertIn('자료',INSTRUCTIONS)
        self.assertIn('출처',REVIEW_INSTRUCTIONS)
        self.assertEqual(payload['sources'][0]['passages'][0]['locator'],'5쪽')

    def test_format_request_is_passed_as_server_defined_instruction_with_existing_draft(self):
        snapshot=[dict(id='source',role='source',name='원문',note='',summary='',passages=[dict(seq=0,locator='1쪽',text='본문')]),
                  dict(id='draft',role='instruction',name='기존 정리 문서',note='',summary='',passages=[dict(seq=0,locator='기존',text='사용자가 편집한 내용')])]
        send=Mock(return_value={'title':'결과','text':'내용 [1]','citations':[{'id':'source','seq':0}]})
        compose_report({'title':'정리','purpose':'복습','report_format':'steps'},snapshot,send,lambda:None)
        payload=json.loads(send.call_args.args[1])
        self.assertIn('단계',payload['format_request'])
        self.assertEqual(payload['instructions'][0]['passages'][0]['text'],'사용자가 편집한 내용')

    def test_subscription_request_sends_page_image_with_text(self):
        import tempfile,httpx,base64
        from folio.chatgpt import ChatGPT
        seen=[]
        event='data: '+json.dumps({'type':'response.output_text.delta','delta':'{"ok":true}'})+'\n\n'+'data: '+json.dumps({'type':'response.completed'})+'\n\n'
        with tempfile.TemporaryDirectory() as temp:
            gateway=ChatGPT(temp);gateway.http.close()
            def transport(req):
                seen.append(json.loads(req.content));return httpx.Response(200,text=event)
            gateway.http=httpx.Client(transport=httpx.MockTransport(transport));self.addCleanup(gateway.http.close)
            gateway.token=lambda:'fixture-token'
            self.assertEqual(gateway._complete_json('검토','본문',lambda:None,model='fixture',images=[b'png-bytes']),{'ok':True})
            content=seen[0]['input'][0]['content']
            self.assertEqual(content[0]['type'],'input_text')
            self.assertEqual(content[1]['image_url'],'data:image/png;base64,'+base64.b64encode(b'png-bytes').decode())

    def test_complete_response_is_saved_before_invalid_json_is_parsed(self):
        import tempfile
        import httpx
        from folio.chatgpt import ChatGPT
        with tempfile.TemporaryDirectory() as temp:
            gateway=ChatGPT(temp)
            gateway.http.close()
            raw='응답 형식이 잘못됨'
            body='data: '+json.dumps({'type':'response.output_text.delta','delta':raw},ensure_ascii=False)+'\n\n'
            body+='data: '+json.dumps({'type':'response.completed'})+'\n\n'
            gateway.http=httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,text=body)))
            self.addCleanup(gateway.http.close)
            gateway.token=lambda:'fixture-token'
            saved=[]
            def authorize():pass
            authorize.final_response=True
            authorize.save_final=saved.append
            with self.assertRaises(json.JSONDecodeError):
                gateway._complete_json('조건','입력',authorize,model='fixture')
            self.assertEqual(saved,[raw])

    def test_instructions_and_input_evidence_have_separate_roles(self):
        snapshot=[dict(id='v1',role='source',title='제목',name='원본.txt',note='메모',summary='요약',
                       passages=[dict(seq=0,locator='1쪽',text='표지'),dict(seq=1,locator='2쪽',text='근거')]),
                  dict(id='v2',role='instruction',name='기준.txt',note='',summary='',
                       passages=[dict(seq=0,locator='1쪽',text='개념별 비교')])]
        receipt=dict(title='노트',purpose='비교용',instruction_text='예외를 먼저 정리')
        transport=Mock(return_value={'title':'노트','text':'정리 [1]','citations':[{'id':'v1','seq':1}]})
        authorize=Mock()
        result=compose_report(receipt,snapshot,transport,authorize)
        args=transport.call_args.args
        data=json.loads(args[1])
        self.assertEqual(data['purpose'],'비교용')
        self.assertEqual(data['instruction_text'],'예외를 먼저 정리')
        self.assertEqual(data['sources'][0]['passages'][1]['text'],'근거')
        self.assertEqual(data['instructions'][0]['id'],'v2')
        self.assertIs(args[2],authorize)
        self.assertEqual(result['citations'][0]['seq'],1)

    def test_final_prompt_carries_evidence_for_every_selected_source(self):
        snapshot=[{'id':id,'name':name,'role':'source','note':'','summary':'',
                   'passages':[{'text':body,'seq':seq,'locator':'1쪽'}]}
                  for id,name,body,seq in [('a'*64,'첫 자료.txt','첫 자료의 사실',7),('b'*64,'둘째 자료.txt','둘째 자료의 사실',9)]]
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            if data.get('phase')=='review':
                chunk=data['chunk'];return {'text':chunk['passages'][0]['text'],'citations':data['allowed_citations']}
            required=data['required_sources']
            self.assertEqual([r['title'] for r in required],['첫 자료.txt','둘째 자료.txt'])
            self.assertTrue(all(r['text'] and r['citations'] for r in required))
            refs=[r['citations'][0] for r in required]
            self.assertTrue(all(ref['id'].startswith('ref_') and ref['seq']==0 for ref in refs))
            return {'title':'완료','text':'본문 [1] [2]','citations':refs}
        result=compose_report({'title':'','purpose':'공부'},snapshot,send,lambda:None,visual_provider=lambda *_:[])
        self.assertEqual(result['citations'],[{'id':'a'*64,'seq':7},{'id':'b'*64,'seq':9}])

    def test_final_citations_use_compact_aliases_and_restore_exact_source_locations(self):
        snapshot=[{'id':id,'name':'fixture.txt','role':'source','note':'','summary':'',
                   'passages':[{'text':'내용','seq':seq,'locator':'1쪽'}]}
                  for id,seq in [('a'*64,173),('b'*64,221)]]
        saved=[]
        def authorize():pass
        authorize.save_final=lambda raw:saved.append(json.loads(raw))
        def send(instructions,payload,authorize):
            data=json.loads(payload)
            if data.get('phase')=='review':
                chunk=data['chunk'];return {'text':'검토','citations':[{'id':chunk['id'],'seq':chunk['passages'][0]['seq']}]}
            refs=[item['citations'][0] for item in data['sources']]
            self.assertTrue(all(ref['id'].startswith('ref_') and ref['seq']==0 for ref in refs))
            result={'title':'결과','text':'내용 [1] [2]','citations':refs}
            authorize.save_final(json.dumps(result));return result
        result=compose_report({'title':'','purpose':'공부'},snapshot,send,authorize,visual_provider=lambda *_:[])
        self.assertEqual(saved[0]['citations'],[{'id':'a'*64,'seq':173},{'id':'b'*64,'seq':221}])
        self.assertEqual(result['citations'],[{'id':'a'*64,'seq':173},{'id':'b'*64,'seq':221}])

    def test_unknown_final_alias_is_never_guessed_or_remapped(self):
        from folio.subscription_report import _restore_final_references
        original={'citations':[{'id':'ref_999','seq':0},{'id':'ref_1','seq':1},{'id':'ref_1','seq':False}]}
        self.assertEqual(_restore_final_references(original,{'ref_1':('real',7)}),original)

    def test_resume_reuses_validated_reductions_and_only_calls_final(self):
        snapshot=[{'id':str(i),'name':'fixture','role':'source','note':'','summary':'',
                   'passages':[{'text':'내용','seq':0,'locator':'1쪽'}]} for i in range(40)]
        saved=[]
        def send(instructions,payload,authorize):
            data=json.loads(payload);phase=data.get('phase')
            if phase=='review':return {'text':'검'*3000,'citations':data['allowed_citations']}
            if phase=='reduce':return {'text':'압축','citations':[ref for item in data['items'] for ref in item['citations']]}
            return {'title':'완료','text':'본문','citations':[]}
        receipt={'title':'','purpose':'공부'}
        compose_report(receipt,snapshot,send,lambda:None,lambda stage,result:saved.append(result),visual_provider=lambda *_:[])
        self.assertGreater(len(saved),40)
        calls=[]
        def final_only(instructions,payload,authorize):
            calls.append(json.loads(payload).get('phase','final'))
            return {'title':'완료','text':'본문','citations':[]}
        result=compose_report(receipt,snapshot,final_only,lambda:None,cached_reviews=saved[:40],cached_reductions=saved[40:],visual_provider=lambda *_:[])
        self.assertEqual(result['title'],'완료');self.assertEqual(calls,['final'])
        with self.assertRaises(ValueError):
            compose_report(receipt,snapshot,final_only,lambda:None,cached_reviews=saved[:40],cached_reductions=[],visual_provider=lambda *_:[])

    def test_reduction_allows_a_longer_result_when_it_still_shrinks_safely(self):
        snapshot=[{'id':str(i),'name':'fixture','role':'source','note':'','summary':'',
                   'passages':[{'text':'내용','seq':0,'locator':'1쪽'}]} for i in range(40)]
        calls=[]
        def send(instructions,payload,authorize):
            data=json.loads(payload);phase=data.get('phase');calls.append(phase)
            if phase=='review':return {'text':'검'*3000,'citations':[{'id':data['chunk']['id'],'seq':0}]}
            if phase=='reduce':
                refs=[ref for item in data['items'] for ref in item['citations']]
                self.assertTrue(all(ref['id'].startswith('ref_') and ref['seq']==0 for ref in refs))
                return {'text':'압'*8000,'citations':refs}
            return {'title':'결과','text':'완료','citations':[]}
        result=compose_report({'title':'','purpose':'공부'},snapshot,send,lambda:None,visual_provider=lambda *_:[])
        self.assertEqual(result['title'],'결과')
        self.assertIn('reduce',calls)

    def test_long_many_documents_are_reviewed_and_reduced_without_truncation(self):
        snapshot=[]
        for i in range(100):
            text='자료 내용 '*1000 + ('마지막의 유일한 예외' if i==99 else '')
            snapshot.append({'id':str(i),'name':'fixture','role':'source','note':'','summary':'',
                             'passages':[{'text':text,'seq':0,'locator':'1쪽'}]})
        seen=[]
        checkpoints=[]
        def send(instructions,payload,authorize):
            authorize()
            data=json.loads(payload)
            self.assertLessEqual(len(payload),120000)
            if data.get('phase')=='review':
                chunk=data['chunk']
                seen.extend(p['text'] for p in chunk['passages'])
                return {'text':'요'*3000+('예외 포함' if '마지막의 유일한 예외' in payload else ''),
                        'citations':[{'id':chunk['id'],'seq':0}]}
            if data.get('phase')=='reduce':
                refs=[ref for item in data['items'] for ref in item['citations']]
                return {'text':'예외 포함' if '예외 포함' in payload else '요약','citations':refs}
            self.assertEqual(data['purpose'],'시험 공부')
            return {'title':'결과','text':'완료','citations':[]}
        result=compose_report({'title':'','purpose':'시험 공부'},snapshot,send,lambda:None,
                              lambda stage,data:checkpoints.append((stage,data)))
        self.assertEqual(result['title'],'결과')
        self.assertEqual(''.join(seen),''.join(item['passages'][0]['text'] for item in snapshot))
        self.assertTrue(any('예외 포함' in row[1]['text'] for row in checkpoints))
        self.assertGreaterEqual(len(checkpoints),len(seen))

    def test_invalid_chunk_citations_are_rejected_before_next_call(self):
        item={'id':'v','name':'lecture','role':'source','note':'','summary':'',
              'passages':[{'text':'x'*140000,'seq':0,'locator':'1쪽'}]}
        send=Mock(return_value={'text':'잘못된 근거','citations':[{'id':'other','seq':0}]})
        with self.assertRaises(ValueError):
            compose_report({'title':'','purpose':'p'},[item],send,lambda:None,lambda stage,data:None)
        self.assertEqual(send.call_count,1)

    def test_stops_before_next_chunk_when_authorization_changes(self):
        item={'id':'v','name':'lecture','role':'source','note':'','summary':'',
              'passages':[{'text':'x'*140000,'seq':0,'locator':'1쪽'}]}
        sent=[]
        def authorize():
            if len(sent)==1:raise PermissionError()
        def send(instructions,payload,permit):
            permit()
            sent.append(1)
            return {'text':'검토','citations':[{'id':'v','seq':0}]}
        with self.assertRaises(PermissionError):
            compose_report({'title':'','purpose':'p'},[item],send,authorize,lambda stage,data:None)
        self.assertEqual(len(sent),1)

    def test_long_request_uses_one_model_for_every_stage(self):
        from folio.chatgpt import ChatGPT
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            gateway=ChatGPT(temp)
            self.addCleanup(gateway.http.close)
            gateway.select_model=Mock(side_effect=['fixed-model','other-model'])
            seen=[]
            def complete(instructions,payload,authorize,model=None):
                seen.append(model)
                data=json.loads(payload)
                if data.get('phase')=='review':
                    chunk=data['chunk']
                    return {'text':'검토','citations':[{'id':chunk['id'],'seq':0}]}
                return {'title':'결과','text':'완료','citations':[]}
            gateway._complete_json=complete
            item={'id':'v','name':'lecture','role':'source','note':'','summary':'',
                  'passages':[{'text':'x'*140000,'seq':0,'locator':'1쪽'}]}
            authorize=Mock()
            gateway.synthesize({'title':'','purpose':'p'},[item],authorize)
            self.assertGreater(len(seen),2)
            self.assertEqual(set(seen),{'fixed-model'})
            gateway.select_model.assert_called_once()

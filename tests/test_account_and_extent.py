import io
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from folio.bootstrap import assemble
from folio.chatgpt import ChatGPT
from folio.web import build
from folio.subscription_access import CostTerms, SubscriptionAccess


class PersonalContracts(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib=assemble(Path(temp.name))
        self.addCleanup(self.lib.catalog.close)
        self.plan=ChatGPT(Path(temp.name)/'auth')
        self.plan.http.close()
        self.calls=[]
        self.status=200
        def reply(request):
            self.calls.append((request.method,request.url.path))
            return httpx.Response(self.status,json={'models':[{'slug':'fixture','visibility':'list'}]})
        self.plan.http=httpx.Client(transport=httpx.MockTransport(reply))
        self.addCleanup(self.plan.http.close)
        self.api=TestClient(build(self.lib,gateway=self.plan),base_url='http://localhost',headers={'X-Folio':'1'})
        self.addCleanup(self.api.close)

    def test_account_probe_never_sends_material_or_assumes_free_usage(self):
        account='/api/account'
        self.assertEqual(self.api.get(account).json().get('state'),'not_connected')
        p=dict(sub='test-user',client_id='local',grant='fake-oauth-session',access='test',expires=9999999999,scope='openid')
        self.plan.store(p)
        self.assertEqual(self.api.post(account+'/check').json()['state'],'permission_required')
        self.assertEqual(self.calls,[])
        p['scope']='resource.invoke chatgpt.tokens.use.direct'
        self.plan.store(p)
        self.assertEqual(self.api.post(account+'/check').json()['state'],'cost_unverified')
        self.status=429
        self.assertEqual(self.api.post(account+'/check').json()['state'],'limit_reached')
        self.assertEqual(self.api.get(account).json()['state'],'limit_reached')
        url='/api/report-requests/11111111-1111-4111-8111-111111111111/run'
        self.assertEqual(self.api.post(url,json={'included_only':True}).status_code,403)
        self.assertEqual(self.calls,[('GET','/v1/models')]*2)
        self.status=401
        self.assertEqual(self.api.post(account+'/check').json()['state'],'reconnect')
        self.assertFalse(self.api.get(account).json()['included_only'])

    def test_user_confirmed_settings_are_bound_to_oauth_grant(self):
        import time
        p=dict(sub='test-user',client_id='local',grant='grant-a',access='test',expires=time.time()+3600,
               scope='resource.invoke chatgpt.tokens.use.direct',admission='accepted',checked_at=time.time())
        self.plan.store(p)
        endpoint='/api/account/confirm-settings'
        self.assertEqual(self.api.get('/api/account').json()['state'],'cost_unverified')
        self.assertEqual(self.api.post(endpoint,json={'credits_disabled':False,'reload_disabled':True}).status_code,422)
        response=self.api.post(endpoint,json={'credits_disabled':True,'reload_disabled':True})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['state'],'ready')
        self.assertEqual(response.json()['cost_evidence'],'user_confirmation')
        self.assertEqual(self.calls,[])
        profile=self.plan.load()
        self.assertGreater(profile['cost_confirmation']['valid_until'],time.time()+365*24*60*60)
        profile['grant']='grant-b'
        self.plan.store(profile)
        self.assertEqual(self.api.get('/api/account').json()['state'],'cost_unverified')
        profile['grant']='grant-a'
        profile['cost_confirmation']['valid_until']=time.time()-1
        self.plan.store(profile)
        self.assertEqual(self.api.get('/api/account').json()['state'],'cost_unverified')
        self.assertFalse(self.api.get('/api/account').json()['included_only'])

    def test_verified_terms_apply_only_to_one_fresh_session_and_account(self):
        now=[100.]
        session=dict(linked=True,permitted=True,subject='s',client_id='c',grant='first',
                     admission='accepted',checked_at=100.,expires=1000.)
        terms=[CostTerms('s','c',150.,True,True)]
        access=SubscriptionAccess(lambda:session,lambda sub,client:terms[0],lambda:now[0])
        allowed=access.for_request()
        self.assertTrue(allowed())
        for invalid in [None,CostTerms('other','c',150.,True,True),CostTerms('s','other',150.,True,True),
                        CostTerms('s','c',150.,True,False),CostTerms('s','c',100.,True,True)]:
            with self.subTest(invalid=invalid):
                terms[0]=invalid
                self.assertFalse(allowed())
        terms[0]=CostTerms('s','c',2500.,True,True)
        session['grant']='reconnected'
        self.assertFalse(allowed())
        self.assertTrue(access.for_request()())
        now[0]=701.
        self.assertEqual(access.status()['state'],'check_required')
        now[0]=1100.
        self.assertEqual(access.status()['state'],'reconnect')

    def test_historical_pdf_extent_does_not_change_revision_or_reindex(self):
        writer=PdfWriter()
        writer.add_blank_page(width=80,height=80)
        raw=io.BytesIO()
        writer.write(raw)
        raw.seek(0)
        doc=self.lib.ingest('import.PDF',raw)
        job=self.lib.catalog.claim()
        self.lib.catalog.finish(job,[], 'partial','old parser')
        self.lib.update_material(doc['id'],0,{'note':'keep'})
        self.assertTrue(self.lib.work_once())
        self.assertFalse(self.lib.work_once())
        row=self.lib.list_materials()[0]
        self.assertEqual((row['page_count'],row['rev'],row['note'],row['reason']),(1,1,'keep','old parser'))

    def test_pdf_extent_counts_blank_pages_and_survives_edits(self):
        raw=io.BytesIO()
        writer=PdfWriter()
        for _ in range(2):writer.add_blank_page(width=80,height=80)
        writer.write(raw)
        raw.seek(0)
        doc=self.lib.ingest('blank.pdf',raw)
        while self.lib.work_once():pass
        self.assertEqual(self.lib.list_materials()[0].get('page_count'),2)
        edited=self.lib.update_material(doc['id'],0,{'title':'페이지 검증'})
        self.assertEqual(edited['page_count'],2)
        rows=self.lib.catalog.excerpts(doc['id'])
        self.assertEqual([row['locator'] for row in rows],['1쪽','2쪽'])
        self.assertTrue(all('원본 페이지 이미지' in row['text'] for row in rows))

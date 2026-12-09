import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from folio.chatgpt import ChatGPT, PlanError


class Relogin(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.plan=ChatGPT(self.root)
        self.addCleanup(self.plan.http.close)

    def params(self,plan=None):
        url,state=(plan or self.plan).begin()
        return parse_qs(urlsplit(url).query),state

    def test_relogin_reuses_saved_registration_and_validated_identity_hint(self):
        self.plan.store({'client_id':'saved-client','host':'urn:uuid:stable-host','sub':'owner',
                         'id_token':'prior-signed-id-token'})
        params,_=self.params()
        self.assertEqual(params['client_id'],['saved-client'])
        self.assertEqual(params['ext_agent_host_id'],['urn:uuid:stable-host'])
        self.assertEqual(params['id_token_hint'],['prior-signed-id-token'])
        self.assertNotIn('agent_name_hint',params)
        again=ChatGPT(self.root)
        self.addCleanup(again.http.close)
        self.assertEqual(self.params(again)[0]['client_id'],['saved-client'])

    def test_validated_identity_is_saved_and_used_on_next_login(self):
        params,state=self.params()
        nonce=self.plan.pending[state][0]
        self.plan.http.close()
        self.plan.http=httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={
            'id_token':'fresh-identity-token','access_token':'access','refresh_token':'refresh',
            'expires_in':3600,'scope':'openid resource.invoke chatgpt.tokens.use.direct'})))
        signing=Mock()
        signing.get_signing_key_from_jwt.return_value=Mock(key='key')
        with patch('folio.chatgpt.jwt.PyJWKClient',return_value=signing),patch('folio.chatgpt.jwt.decode',return_value={
            'sub':'owner','nonce':nonce}):
            self.plan.callback(state,'code','issued-client')
        params,_=self.params()
        self.assertEqual(params['client_id'],['issued-client'])
        self.assertEqual(params['id_token_hint'],['fresh-identity-token'])
        self.assertNotIn('agent_name_hint',params)

    def test_existing_profile_without_id_token_still_reuses_registration(self):
        self.plan.store({'client_id':'saved-client','host':'urn:uuid:stable-host','sub':'owner'})
        params,_=self.params()
        self.assertEqual(params['client_id'],['saved-client'])
        self.assertEqual(params['ext_agent_host_id'],['urn:uuid:stable-host'])
        self.assertNotIn('agent_name_hint',params)

    def test_logout_revokes_session_but_keeps_registration_for_next_login(self):
        self.plan.store({'client_id':'saved-client','host':'urn:uuid:stable-host','sub':'owner',
                         'id_token':'id-token','access':'token','refresh':'refresh','grant':'first'})
        calls=[]
        def transport(request):
            calls.append(request)
            if request.method=='GET':
                return httpx.Response(200,json={'revocation_endpoint':'https://auth.openai.com/revoke'})
            return httpx.Response(200)
        self.plan.http.close()
        self.plan.http=httpx.Client(transport=httpx.MockTransport(transport))
        self.plan.disconnect()
        self.assertEqual(self.plan.load(),{'client_id':'saved-client','host':'urn:uuid:stable-host','sub':'owner'})
        self.assertEqual([r.method for r in calls],['GET','POST'])
        params,_=self.params()
        self.assertEqual(params['client_id'],['saved-client'])
        self.assertEqual(params['ext_agent_host_id'],['urn:uuid:stable-host'])
        self.assertNotIn('agent_name_hint',params)

    def test_logout_network_failure_keeps_session_for_retry(self):
        profile={'client_id':'saved-client','host':'urn:uuid:stable-host','sub':'owner',
                 'access':'token','refresh':'refresh'}
        self.plan.store(profile)
        def unavailable(request):
            raise httpx.ConnectError('offline',request=request)
        self.plan.http.close()
        self.plan.http=httpx.Client(transport=httpx.MockTransport(unavailable))
        with self.assertRaisesRegex(PlanError,'로그아웃'):
            self.plan.disconnect()
        self.assertEqual(self.plan.load(),profile)

    def test_failed_identity_validation_never_replaces_saved_registration(self):
        profile={'client_id':'old-client','host':'urn:uuid:old','sub':'owner','id_token':'previous'}
        self.plan.store(profile)
        _,state=self.params()
        self.plan.http.close()
        self.plan.http=httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={
            'id_token':'other-token','access_token':'access','expires_in':3600})))
        signing=Mock()
        signing.get_signing_key_from_jwt.return_value=Mock(key='key')
        with patch('folio.chatgpt.jwt.PyJWKClient',return_value=signing),patch('folio.chatgpt.jwt.decode',return_value={
            'sub':'another-owner','nonce':self.plan.pending[state][0]}):
            with self.assertRaises(PlanError):self.plan.callback(state,'code','old-client')
        self.assertEqual(self.plan.load(),profile)

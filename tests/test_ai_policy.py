import io
import tempfile
import unittest
from pathlib import Path
from folio.bootstrap import assemble
from folio.domain import Conflict

class Gateway:
    def __init__(self,block=None):self.block=block;self.sends=0
    def analyze(self,name,passages,authorize):
        if self.block:self.block()
        authorize()
        self.sends+=1
        return '새 요약',['AI 분류'],[0]

class PolicyTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib=assemble(Path(temp.name));self.cat=self.lib.catalog
        self.addCleanup(self.cat.close)
        self.doc=self.lib.ingest('1.txt',io.BytesIO('원문'.encode()))
        self.lib.work_once()
        self.key=self.doc['id']

    def test_draft_does_not_replace_manual_edit_until_apply(self):
        self.cat.edit(self.key,0,{'local':False,'summary':'내 요약','tags':['내 분류']})
        draft=self.lib.propose(self.key,Gateway())
        self.assertEqual(self.cat.get(self.key)['summary'],'내 요약')
        self.assertEqual(draft['sources'][0]['locator'],'1행')
        r=self.lib.accept(self.key,draft)
        self.assertIn('새 요약',r['summary'])
        self.assertEqual(r['tags'],['내 분류'])

    def test_recheck_policy_after_token_or_model_lookup(self):
        self.cat.edit(self.key,0,{'local':False})
        gateway=Gateway(lambda:self.cat.edit(self.key,1,{'local':True}))
        with self.assertRaises(PermissionError):self.lib.propose(self.key,gateway)
        self.assertEqual(gateway.sends,0)

    def test_automatic_enrichment_only_for_new_opted_in_documents(self):
        self.cat.configure_auto(True)
        doc=self.lib.ingest('2.txt',io.BytesIO(b'second'))
        self.assertFalse(doc['local'])
        self.assertTrue(self.cat.get(self.key)['local'])
        self.lib.work_once()
        self.assertTrue(self.lib.ai_once(Gateway()))
        self.assertIn('새 요약',self.cat.get(doc['id'])['summary'])
        self.assertFalse(self.lib.ai_once(Gateway()))


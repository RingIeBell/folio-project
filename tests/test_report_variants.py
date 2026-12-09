import unittest
from folio import report_variants

class LegacyVariants(unittest.TestCase):
    def test_existing_candidate_is_preserved_when_variants_are_initialized(self):
        original={'title':'기존','text':'내용','ids':['a'],'edited':True,
                  'candidate':{'base':0,'request_id':'candidate','text':'새 결과','report_format':'steps'}}
        doc=report_variants.ensure(original,lambda:'original')
        self.assertEqual([v['id'] for v in doc['variants']],['original','candidate'])
        self.assertEqual(doc['candidate']['variant_id'],'candidate')
        self.assertFalse(doc['variants'][1]['reviewed'])
        self.assertEqual(original['candidate']['text'],'새 결과')

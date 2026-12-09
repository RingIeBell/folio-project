import unittest
from folio.application import Library

class FixedEmbedder:
    def encode(self, texts):
        return [[1., 0.] for text in texts]

class FixedIndex:
    def search(self, q): return []
    def nearest(self, vector):
        return [{'doc_id':'pass','seq':2,'locator':'3행','version':'v','text':'항공권 예매','score':0.88}]

class SemanticTests(unittest.TestCase):
    def test_paraphrase_without_shared_words_returns_source(self):
        library=Library(None,FixedIndex(),None,embedder=FixedEmbedder())
        self.assertEqual(library.search('비행기 표 예약')[0]['locator'],'3행')


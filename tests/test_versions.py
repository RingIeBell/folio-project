import io
import tempfile
import unittest
from pathlib import Path
from folio.bootstrap import assemble
from folio.domain import Conflict

class VersionTests(unittest.TestCase):
    def test_versions_keep_citations_aliases_and_originals(self):
        with tempfile.TemporaryDirectory() as temp:
            lib=assemble(Path(temp))
            try:
                old=lib.ingest('초안.txt',io.BytesIO(b'first draft'))
                lib.ingest('회의안.txt',io.BytesIO(b'first draft'))
                new=lib.ingest('최종안.txt',io.BytesIO(b'final copy'),previous=old['id'])
                self.assertEqual({r['id'] for r in lib.catalog.versions(new['id'])},{old['id'],new['id']})
                self.assertEqual(lib.catalog.search('회의안')[0]['doc_id'],old['id'])
                self.assertEqual(lib.original(old['id']).read_bytes(),b'first draft')
                self.assertNotEqual(old['version'],new['version'])
                with self.assertRaises(Conflict):
                    lib.purge(old['id'],0)
                lib.catalog.edit(old['id'],0,{'deleted':True})
                lib.purge(old['id'],1)
                self.assertFalse(lib.blobs.path(old['version']).exists())
                self.assertEqual(lib.original(new['id']).read_bytes(),b'final copy')
                self.assertEqual(lib.catalog.search('회의안'),[])
            finally:lib.catalog.close()


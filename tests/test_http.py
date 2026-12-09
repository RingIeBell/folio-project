import io
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from folio.web import build
from folio.bootstrap import assemble

class HttpTest(unittest.TestCase):
    def test_upload_search_locate_download_and_privacy(self):
        with tempfile.TemporaryDirectory() as temp:
            lib=assemble(Path(temp), 'sqlite:///'+str(Path(temp)/'db'))
            try:
                client=TestClient(build(lib,Path(temp)/'auth'),base_url='http://127.0.0.1:8765')
                data='공지\n최종 제출은 11월 20일'.encode()
                r=client.post('/api/documents',files={'file':('공지.txt',data)},headers={'X-Folio':'1'})
                self.assertEqual(r.status_code,202,r.text)
                doc=r.json()
                lib.work_once()
                hit=client.get('/api/search',params={'q':'최종 제출'}).json()[0]
                self.assertEqual(hit['locator'],'2행')
                self.assertEqual(client.get('/api/documents/'+doc['id']+'/original').content,data)
                r=client.post('/api/documents/'+doc['id']+'/analyze',headers={'X-Folio':'1'})
                self.assertEqual(r.status_code,403)
                r=client.post('/api/documents',files={'file':('test.txt',data)},headers={'Origin':'https://outsider.invalid'})
                self.assertEqual(r.status_code,403)
            finally:
                lib.catalog.close()


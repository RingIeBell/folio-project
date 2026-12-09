import io
import tempfile
import unittest
from pathlib import Path
from folio.bootstrap import assemble

class DateSearch(unittest.TestCase):
    def test_document_date_is_distinct_from_storage_and_event_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=assemble(Path(tmp))
            try:
                paper=lib.ingest('브랜드 기사.txt',io.BytesIO('발행일: 2014년 10월 3일\n브랜드 연구'.encode()))
                lib.ingest('브랜드 행사.txt',io.BytesIO('개최일: 2014년 10월 3일\n브랜드 행사'.encode()))
                while lib.work_once(): pass
                hits=lib.search('2014년 10월에 발행된 브랜드')
                self.assertEqual([h['doc_id'] for h in hits],[paper['id']])
                self.assertEqual(lib.search('2014년 10월에 저장한 브랜드'),[])
                self.assertEqual(lib.search('2014년 10월 발행')[0]['locator'],'1행')
            finally:lib.catalog.close()

import io
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.web import build


class PersonalLibrary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.url = "sqlite:///" + (self.root / "db").as_posix()
        self.lib = assemble(self.root, self.url)
        self.addCleanup(self.lib.catalog.close)
        self.client = TestClient(build(self.lib, self.root / "auth"), base_url="http://localhost",
                                 headers={"X-Folio": "1"})

    def test_rename_before_extraction_keeps_original_and_search_after_restart(self):
        raw = b"chapter one\ninner passage"
        doc = self.lib.ingest("lecture.txt", io.BytesIO(raw))
        url = "/api/documents/" + doc["id"]
        changes = {"rev": 0, "title": "공부자료", "note": "내 메모"}
        self.assertEqual(self.client.patch(url, json=changes).status_code, 200)
        self.assertEqual(self.client.patch(url, json=changes).status_code, 409)
        self.assertEqual(self.client.patch(url, json={"rev": 1, "title": " "}).status_code, 422)
        self.lib.work_once()
        again = assemble(self.root, self.url)
        self.addCleanup(again.catalog.close)
        self.assertEqual(again.catalog.get(doc["id"])["name"], "lecture.txt")
        self.assertEqual(again.catalog.list()[0]["title"], "공부자료")
        self.assertEqual(again.catalog.list()[0]["note"], "내 메모")
        for query in ["공부자료", "lecture", "inner", "메모"]:
            self.assertEqual(again.search(query)[0]["doc_id"], doc["id"])
        self.assertEqual(again.original(doc["id"]).read_bytes(), raw)

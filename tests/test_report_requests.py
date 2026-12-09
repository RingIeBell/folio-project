import io
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.web import build

class CitationParsing(unittest.TestCase):
    def test_code_is_excluded_but_real_citations_remain_checked(self):
        from folio.report_requests import citation_numbers
        self.assertEqual(citation_numbers('근거 [1] `buf[100]` [2]\n```c\na[42]\n```\n[3]'),{1,2,3})
        self.assertEqual(citation_numbers('`미완성 [7]'),{7})
        self.assertEqual(citation_numbers('근거 [1] [100]'),{1,100})
        self.assertEqual(citation_numbers('~~~c\na[99]\n~~~\n[1]'),{1})


class ReportRequests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = assemble(Path(tmp.name), "sqlite:///" + (Path(tmp.name) / "db").as_posix())
        self.addCleanup(self.lib.catalog.close)
        self.gateway = Mock()
        with patch.dict("os.environ", {"FOLIO_AUTOMATION_DISABLED":"1"}):
            self.client = TestClient(build(self.lib, tmp.name, self.gateway), base_url="http://localhost",
                                     headers={"X-Folio":"1"})
        self.ids = []
        for i in range(3):
            doc = self.lib.ingest(f"chapter{i}.txt", io.BytesIO(f"cover {i}\nimportant material {i}".encode()))
            self.lib.work_once()
            self.lib.update_material(doc["id"], 0, {"local":False})
            self.ids.append(doc["id"])
        self.url = "/api/report-requests"
        self.payload = {"request_id":str(uuid4()), "title":"핵심 노트", "purpose":"비교 정리",
                        "sources":self.ids[:2], "instructions":self.ids[2:]}

    def post(self, **changes):
        return self.client.post(self.url, json={**self.payload, **changes})

    def test_submit_snapshot_replay_conflict_and_cancel_preserves_originals(self):
        response = self.post()
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["sources"], self.ids[:2])
        self.assertEqual(response.json()["instructions"], self.ids[2:])
        self.assertEqual(self.post().json(), response.json())
        self.assertEqual(self.post(purpose="changed").status_code, 409)
        self.lib.update_material(self.ids[0], 1, {"note":"changed after submission","deleted":True})
        snapshot = self.lib.requests.read_inputs(self.payload["request_id"])
        self.assertEqual(snapshot[0]["note"], "")
        self.assertEqual(snapshot[0]["passages"][1]["text"], "important material 0")
        self.assertEqual(snapshot[-1]["role"], "instruction")
        self.assertEqual(len(self.client.get(self.url).json()), 1)
        self.assertEqual(self.client.delete("/api/documents/"+self.ids[0]+"?rev=2").status_code, 409)
        self.assertEqual(self.client.delete(self.url+"/"+self.payload["request_id"]).status_code, 200)
        self.assertEqual(self.client.get(self.url).json(), [])
        self.assertEqual(len(self.lib.list_materials()), 3)
        self.assertFalse(self.gateway.mock_calls)

    def test_one_source_requires_an_existing_active_revision(self):
        key=self.post().json()['request_id']
        self.lib.requests.run(key,lambda receipt,items: {
            'title':'첫 문서','text':'본문 [1] [2]',
            'citations':[{'id':id,'seq':0} for id in self.ids[:2]]},lambda:True)
        one={'request_id':str(uuid4()),'sources':self.ids[:1],'instructions':[]}
        self.assertEqual(self.post(**one).status_code,422)
        self.assertEqual(self.post(**one,target=str(uuid4()),base=0).status_code,404)
        self.assertEqual(self.post(**one,target=key,base=1).status_code,409)
        response=self.post(**one,target=key,base=0)
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(self.post(**one,target=key,base=0).json(),response.json())

    def test_format_request_freezes_existing_edited_document_as_instruction(self):
        key=self.post(instructions=[]).json()['request_id']
        self.lib.requests.run(key,lambda receipt,items: {
            'title':'첫 문서','text':'내가 편집한 내용 [1] [2]',
            'citations':[{'id':id,'seq':0} for id in self.ids[:2]]},lambda:True)
        new=str(uuid4())
        response=self.post(request_id=new,instructions=[],target=key,base=0,report_format='steps')
        self.assertEqual(response.status_code,202,response.text)
        self.assertNotIn('format_context',response.json())
        snapshot=self.lib.requests.read_inputs(new)
        self.assertEqual(snapshot[-1]['role'],'instruction')
        self.assertIn('내가 편집한 내용',snapshot[-1]['passages'][0]['text'])
        self.assertEqual(self.post(request_id=new,instructions=[],target=key,base=0,report_format='steps').status_code,202)
        self.assertEqual(self.post(request_id=str(uuid4()),instructions=[],target=key,base=0,report_format='invalid').status_code,422)

    def test_direct_conditions_are_snapshotted_and_idempotent(self):
        text='중요한 비교 조건\n사례와 예외를 포함해 주세요.'
        response=self.post(instruction_text=text)
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(response.json()['instruction_text'],text)
        self.assertEqual(self.post(instruction_text=text).json(),response.json())
        self.assertEqual(self.post(instruction_text='다른 조건').status_code,409)
        self.assertEqual(self.client.get(self.url).json()[0]['instruction_text'],text)
        self.assertEqual(self.post(request_id=str(uuid4()),instruction_text='가'*10001).status_code,422)

    def test_legacy_request_without_direct_conditions_can_be_replayed(self):
        key=self.post().json()['request_id']
        from folio.adapters import requests
        import sqlalchemy as sa
        with self.lib.catalog.engine.begin() as c:
            data=c.scalar(sa.select(requests.c.input).where(requests.c.id==key))
            data.pop('instruction_text',None)
            c.execute(requests.update().where(requests.c.id==key).values(input=data))
        self.assertEqual(self.post().status_code,202)

    def test_invalid_or_blocked_input_commits_no_request(self):
        for changes in [{"sources":self.ids[:1]}, {"sources":[self.ids[0]]*2}, {"purpose":"   "},
                        {"instructions":self.ids[:1]}]:
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, 422)
        self.lib.update_material(self.ids[2], 1, {"local":True})
        self.assertEqual(self.post().status_code, 403)
        self.assertEqual(self.client.get(self.url).json(), [])
        self.assertFalse(self.gateway.mock_calls)

    def test_personal_legacy_analysis_also_requires_cost_clearance(self):
        for suffix in ["analyze","scan"]:
            response=self.client.post("/api/documents/"+self.ids[0]+"/"+suffix)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(self.gateway.mock_calls)

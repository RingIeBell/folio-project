import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from folio.bootstrap import assemble
from folio.exam_import import transfer


class ExamMigration(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib=assemble(Path(tmp.name))
        self.addCleanup(self.lib.catalog.close)
        data=b"synthetic lecture"
        self.item=dict(exam="e",material="v1",name="lecture.txt",size=len(data),exam_name="school",
                       exam_date=None,status="partial",old_results=[{"attempt":1,"blocks":[]}],
                       digest=hashlib.sha256(data).hexdigest(),raw=base64.b64encode(data).decode())

    def stream(self,items,**overrides):
        head=dict(format=1,materials=len(items),guides=0,candidates=0,archives=0,notices=0,reviews=0,results=0)
        return io.StringIO('\n'.join(json.dumps(row) for row in [{**head,**overrides},*items]))

    def test_replay_preserves_identity_original_metadata_and_current_edits(self):
        transfer(self.lib,self.stream([self.item]))
        self.lib.update_material(self.item['digest'],0,{'note':'keep'})
        transfer(self.lib,self.stream([self.item]))
        self.assertEqual(len(self.lib.list_materials()),1)
        self.assertEqual(self.lib.list_materials()[0]['note'],'keep')
        self.assertTrue(self.lib.list_materials()[0]['local'])
        self.assertEqual(self.lib.catalog.exam_origin('e','v1')['old_results'],self.item['old_results'])

    def test_incomplete_guides_corruption_and_missing_rows_stop_before_ingest(self):
        for stream in (self.stream([self.item],guides=1),self.stream([self.item],materials=2),
                       self.stream([dict(self.item,digest='0'*64)])):
            with self.subTest(),self.assertRaises(ValueError):
                transfer(self.lib,stream)
            self.assertEqual(self.lib.list_materials(),[])

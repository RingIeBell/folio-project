import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import sqlalchemy as sa

from folio.bootstrap import assemble


class AllMaterialsAI(unittest.TestCase):
    def test_existing_restored_and_new_materials_become_eligible_without_auto_analysis(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            url='sqlite:///'+(root/'db').as_posix()
            postgres=os.getenv('FOLIO_QA_POSTGRES')
            if postgres:
                database='all_ai_test_'+uuid4().hex
                admin=sa.create_engine(postgres,isolation_level='AUTOCOMMIT')
                self.addCleanup(admin.dispose)
                def drop_database():
                    with admin.connect() as c:c.exec_driver_sql('DROP DATABASE '+database)
                with admin.connect() as c:c.exec_driver_sql('CREATE DATABASE '+database)
                self.addCleanup(drop_database)
                url=sa.engine.make_url(postgres).set(database=database)
            with patch.dict(os.environ,{'FOLIO_ALL_MATERIALS_AI':'0'}):
                legacy=assemble(root,url)
                a=legacy.ingest('old.txt',io.BytesIO(b'old text'))
                legacy.work_once()
                self.assertTrue(legacy.catalog.get(a['id'])['local'])
                legacy.catalog.close()
            with patch.dict(os.environ,{'FOLIO_ALL_MATERIALS_AI':'1'}):
                lib=assemble(root,url)
                try:
                    old=lib.catalog.get(a['id'])
                    self.assertFalse(old['local'])
                    self.assertEqual(old['rev'],1)
                    new=lib.ingest('new.txt',io.BytesIO(b'new text'))
                    self.assertFalse(new['local'])
                    lib.work_once()
                    receipt=lib.requests.submit(str(uuid4()),'','비교',[a['id'],new['id']],[])
                    self.assertEqual(receipt['status'],'awaiting_subscription')
                    self.assertFalse(lib.catalog.auto_status()['enabled'])
                    with self.assertRaises(ValueError):
                        lib.update_material(a['id'],old['rev'],{'local':True})
                    lib.catalog.initialize()
                    self.assertEqual(lib.catalog.get(a['id'])['rev'],old['rev'])
                finally:lib.catalog.close()

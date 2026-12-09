import ast
import io
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook
from folio.application import Library
from folio.adapters import BlobStore, Catalog
from folio.extract import extract
from folio.domain import Conflict

class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = Catalog('sqlite:///' + (self.root / 'test.db').as_posix())
        self.addCleanup(self.catalog.close)
        self.catalog.initialize()
        self.lib = Library(BlobStore(self.root / 'files'), self.catalog, extract)
        book = Workbook()
        sheet = book.active
        sheet.title = '인쇄'
        sheet.append(['품목', '규격', '수량', '인쇄비'])
        sheet['A8'], sheet['B8'], sheet['C8'], sheet['D8'] = '포스터', 'A2', '100부', 480000
        buf = io.BytesIO()
        book.save(buf)
        self.data = buf.getvalue()

    def ingest(self, data=None, name='견적.xlsx'):
        return self.lib.ingest(name, io.BytesIO(self.data if data is None else data))

    def test_new_uploads_reclassify_existing_related_documents_and_preserve_manual_tags(self):
        first=self.ingest(b'first text', '기계학습 intro.txt')
        self.lib.work_once()
        self.assertEqual(self.catalog.get(first['id'])['tags'],[])
        second=self.ingest(b'second text', '기계학습 advanced.txt')
        self.lib.work_once()
        self.assertEqual(self.catalog.get(first['id'])['tags'],['기계학습'])
        self.assertEqual(self.catalog.get(second['id'])['tags'],['기계학습'])
        self.lib.update_material(first['id'],0,{'tags':['직접 지정']})
        third=self.ingest(b'third text', '기계학습 exercise.txt')
        self.lib.work_once()
        self.assertEqual(self.catalog.get(first['id'])['tags'],['직접 지정'])
        self.assertEqual(self.catalog.get(third['id'])['tags'],['기계학습'])

    def test_automatic_category_does_not_overwrite_concurrent_manual_change(self):
        doc=self.ingest(b'unique material', '새로운 항목.txt')
        self.lib.work_once()
        old=self.catalog.category_records()
        self.lib.update_material(doc['id'],0,{'tags':['직접 지정']})
        self.catalog.apply_auto_categories(old,{doc['id']:['자동 제안']})
        self.assertEqual(self.catalog.get(doc['id'])['tags'],['직접 지정'])

    def test_an_unrelated_package_mention_does_not_force_a_brand_category(self):
        doc=self.ingest('파이썬 패키지 설치'.encode('utf-8'),'파이썬.txt')
        self.lib.work_once()
        self.assertEqual(self.catalog.get(doc['id'])['tags'],[])

    def test_modified_timestamp_changes_for_content_edit(self):
        from unittest.mock import patch
        with patch('folio.adapters.time.time',return_value=1000):
            doc=self.ingest(b'fixture','sample.txt')
        self.assertEqual(doc['modified_at'],1000)
        with patch('folio.adapters.time.time',return_value=2000):
            updated=self.catalog.edit(doc['id'],0,{'note':'새 메모'})
        self.assertEqual(updated['modified_at'],2000)
        self.assertEqual(updated['size'],len(b'fixture'))

    def test_legacy_schema_migrates_without_inventing_modified_dates(self):
        doc=self.ingest(b'legacy','legacy.txt')
        with self.catalog.engine.begin() as c:
            c.exec_driver_sql('ALTER TABLE documents DROP COLUMN modified_at')
            c.exec_driver_sql('ALTER TABLE reports DROP COLUMN created_at')
            c.exec_driver_sql('ALTER TABLE reports DROP COLUMN modified_at')
            c.exec_driver_sql('ALTER TABLE report_requests DROP COLUMN history_hidden')
        self.catalog.initialize()
        restored=self.catalog.get(doc['id'])
        self.assertIsNone(restored['modified_at'])
        self.assertEqual(restored['size'],len(b'legacy'))
        import sqlalchemy as sa
        self.assertIn('history_hidden',{col['name'] for col in sa.inspect(self.catalog.engine).get_columns('report_requests')})

    def test_duplicate_search_and_source(self):
        doc = self.ingest()
        self.assertEqual(self.ingest()['id'], doc['id'])
        self.assertTrue(self.lib.work_once())
        self.assertFalse(self.lib.work_once())
        hit = self.catalog.search('100부 인쇄비 얼마였지?')[0]
        self.assertEqual(hit['doc_id'], doc['id'])
        self.assertEqual(hit['locator'], '인쇄!D8')
        self.assertIn('480000', hit['text'])
        self.assertEqual(self.lib.original(doc['id']).read_bytes(), self.data)

    def test_code_file_can_be_indexed_searched_and_retrieved(self):
        raw=b'#include "config.h"\nint distinct_function_name(void) { return 42; }\n'
        doc=self.ingest(raw,'program.c')
        self.assertTrue(self.lib.work_once())
        self.assertEqual(self.catalog.get(doc['id'])['status'],'ready')
        hits=self.catalog.search('distinct_function_name')
        self.assertTrue(any(hit['doc_id']==doc['id'] and hit['locator']=='2행' for hit in hits))
        self.assertEqual(self.lib.original(doc['id']).read_bytes(),raw)

    def test_edit_conflict_delete_and_restore(self):
        doc = self.ingest(b'hello', 'memo.txt')
        self.catalog.edit(doc['id'], 0, {'note':'changed', 'tags':['수업']})
        with self.assertRaises(Conflict):
            self.catalog.edit(doc['id'], 0, {'note':'old'})
        self.lib.work_once()
        self.assertEqual(self.catalog.get(doc['id'])['tags'], ['수업'])
        self.catalog.edit(doc['id'], 1, {'deleted':True})
        self.assertFalse(self.catalog.search('hello'))
        self.catalog.edit(doc['id'], 2, {'deleted':False})
        self.assertTrue(self.catalog.search('hello'))

    def test_original_storage_limit_is_injected_and_independent_of_parsing(self):
        store = BlobStore(self.root / 'bounded', max_bytes=4)
        self.assertEqual(store.put(io.BytesIO(b'abcd'))[1],4)
        with self.assertRaises(ValueError): store.put(io.BytesIO(b'abcde'))
        unlimited = BlobStore(self.root / 'unlimited', max_bytes=0)
        sample=b'x'*(1024*1024+1)
        digest,size=unlimited.put(io.BytesIO(sample))
        self.assertEqual(size,len(sample))
        self.assertEqual(unlimited.path(digest).read_bytes(),sample)

    def test_old_worker_cannot_publish(self):
        doc = self.ingest(b'one', 'a.txt')
        old = self.catalog.claim(now=1)
        new = self.catalog.claim(now=9999)
        self.assertFalse(self.catalog.finish(old, [], 'failed', 'old'))
        self.assertTrue(self.catalog.finish(new, [], 'partial', 'new'))
        self.assertEqual(self.catalog.get(doc['id'])['reason'], 'new')

    def test_tabular_passages_keep_cell_locations_without_repeated_row_context(self):
        book=Workbook()
        sheet=book.active
        sheet.title='첫 시트'
        sheet.append(['name','value','other'])
        sheet.append(['QA Alpha',73,73])
        sheet.merge_cells('A3:B3')
        sheet['A3']='병합'
        book.create_sheet('둘째').append(['다른 내용'])
        buffer=io.BytesIO()
        book.save(buffer)
        for name, data, prefix in [
            ('qa.csv',b'name,value,other\nQA Alpha,73,73\nmerged,,\n','표'),
            ('qa.xlsx',buffer.getvalue(),'첫 시트')
        ]:
            with self.subTest(name=name):
                entry=self.ingest(data,name)
                self.lib.work_once()
                rows=self.catalog.excerpts(entry['id'])
                self.assertEqual([(r['locator'],r['text']) for r in rows[:6]],[
                    (prefix+'!A1','name'),(prefix+'!B1','value'),(prefix+'!C1','other'),
                    (prefix+'!A2','name QA Alpha'),(prefix+'!B2','value 73'),(prefix+'!C2','other 73'),
                ])
                self.assertFalse(any(r['locator']==prefix+'!B3' for r in rows))
                self.assertEqual(self.catalog.search_literal('QA Alpha')[0]['locator'],prefix+'!A2')
                self.assertIn('name QA Alpha · value 73 · other 73',self.catalog.get(entry['id'])['summary'])
                if name.endswith('xlsx'):
                    self.assertEqual(rows[-1]['locator'],'둘째!A1')

    def test_pdf_open_errors_are_actionable_and_preserve_original(self):
        from pypdf import PdfWriter
        writer=PdfWriter()
        writer.add_blank_page(width=90,height=90)
        writer.encrypt('fixture-password')
        encrypted=io.BytesIO()
        writer.write(encrypted)
        for name,raw,expected in [
            ('bad.pdf',b'%PDF-1.7\ncut off','손상'),
            ('locked.pdf',encrypted.getvalue(),'암호'),
            ('unknown.bin',b'fixture','지원하지 않는 형식'),
        ]:
            with self.subTest(name=name):
                entry=self.ingest(raw,name)
                self.lib.work_once()
                saved=self.catalog.get(entry['id'])
                self.assertEqual(saved['status'],'attention')
                self.assertIn(expected,saved['reason'])
                self.assertIn('원본',saved['reason'])
                self.assertNotIn('Error',saved['reason'])
                self.assertEqual(self.lib.original(entry['id']).read_bytes(),raw)

    def test_unsupported_preserves_original(self):
        doc = self.ingest(b'unknown', 'sample.bin')
        self.lib.work_once()
        self.assertEqual(self.catalog.get(doc['id'])['status'], 'attention')
        self.assertEqual(self.lib.original(doc['id']).read_bytes(), b'unknown')

    def test_dependency_direction(self):
        for name in ['domain','application']:
            tree = ast.parse(Path('folio',name+'.py').read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                modules = [node.module or ''] if isinstance(node, ast.ImportFrom) else [x.name for x in node.names] if isinstance(node,ast.Import) else []
                for mod in modules:
                    self.assertNotIn(mod.split('.')[0], {'fastapi','sqlalchemy','httpx','openpyxl','psycopg','adapters','extract'})


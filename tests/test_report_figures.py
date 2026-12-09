import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace

from folio.report_figures import candidates, validate
from folio.application import Library
from folio.domain import Conflict


class FiguresContract(unittest.TestCase):
    def test_candidates_require_a_real_image_or_an_indicated_pdf_page(self):
        items=[{'id':'a','role':'source','name':'slides.pdf','passages':[{'seq':0,'locator':'2쪽','text':'그림 1 구조'}, {'seq':1,'locator':'3쪽','text':'일반 내용'}]},
               {'id':'b','role':'source','name':'photo.png','passages':[{'seq':0,'locator':'이미지','text':'설명'}]}]
        self.assertEqual(candidates(items),[{'id':'a','seq':0},{'id':'a','seq':1},{'id':'b','seq':0}])

    def test_untrusted_figures_are_bounded_and_must_reference_source(self):
        refs=[{'id':'a','seq':0},{'id':'b','seq':0}]
        allowed=[{'id':'a','seq':0}]
        result=validate([{'kind':'source','citation':1},
                         {'kind':'source','citation':2},
                         {'kind':'diagram','citation':2,'title':'관계','nodes':['하나','둘'],'edges':[{'from':0,'to':1}]},
                         {'kind':'diagram','citation':1,'title':'bad','nodes':['<script>','x'],'edges':[{'from':0,'to':99}]}],refs,allowed)
        self.assertEqual([x['kind'] for x in result],['source','diagram'])
        self.assertEqual(result[1]['nodes'],['하나','둘'])

    def test_embedded_image_is_a_source_figure_with_checked_version(self):
        items=[{'id':'a','role':'source','name':'lecture.hwpx','passages':[{'seq':3,'locator':'내부 그림 1','text':'그림'}]}]
        refs=[{'id':'a','seq':3}]
        self.assertEqual(candidates(items),refs)
        self.assertEqual(validate([{'kind':'source','citation':1}],refs,candidates(items)),[{'kind':'source','citation':1}])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'source';path.write_bytes(b'fixture')
            record={'id':'a','name':'lecture.hwpx','version':'v1','deleted':False}
            reference={'id':'a','version':'v1','locator':'내부 그림 1'}
            lib=Library(SimpleNamespace(path=lambda _:path),SimpleNamespace(get=lambda _:record),None,
                        requests=SimpleNamespace(figure_reference=lambda *_:reference))
            calls=[]
            def render(source,kind,index):calls.append((source,kind,index));return b'png'
            self.assertEqual(lib.report_figure('r',0,lambda *_:None,render),('bytes',b'png','image/png'))
            self.assertEqual(calls,[(path,'.hwpx',0)])
            record['version']='changed'
            with self.assertRaises(Conflict):lib.report_figure('r',0,lambda *_:None,render)

    def test_pdf_page_rendering_uses_snapshot_version_and_injected_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'document';path.write_bytes(b'%PDF-test')
            record={'id':'a','version':'v1','deleted':False}
            lib=Library(SimpleNamespace(path=lambda _:path),SimpleNamespace(get=lambda _:record),None,
                        requests=SimpleNamespace(figure_reference=lambda *_:{'id':'a','version':'v1','locator':'3쪽'}))
            calls=[]
            def render(source,page):calls.append((source,page));return b'image'
            self.assertEqual(lib.report_figure('r',0,render),('bytes',b'image','image/png'))
            self.assertEqual(calls,[(path,3)])
            record['version']='v2'
            with self.assertRaises(Conflict):lib.report_figure('r',0,render)
            self.assertEqual(len(calls),1)

if __name__=='__main__': unittest.main()

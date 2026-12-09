import io,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from pypdf import PdfWriter
from folio.visual_source import VisualReader

class VisualReaderTests(unittest.TestCase):
 def test_pdf_renders_the_referenced_snapshot_page(self):
  with tempfile.TemporaryDirectory() as root:
   digest='a'*64;path=Path(root)/'originals'/digest[:2]/digest;path.parent.mkdir(parents=True)
   pdf=PdfWriter();pdf.add_blank_page(width=100,height=100);pdf.add_blank_page(width=100,height=100)
   with path.open('wb') as f:pdf.write(f)
   reader=VisualReader(Path(root)/'originals',Path(root)/'temp');reader.temp.mkdir()
   item=dict(name='test.pdf',version=digest)
   images=reader(item,dict(passages=[dict(locator='2쪽')]))
   self.assertTrue(images[0].startswith(b'\x89PNG\r\n\x1a\n'))
   with self.assertRaises(ValueError):reader(item,dict(passages=[dict(locator='3쪽')]))
 def test_pptx_renders_referenced_slide(self):
  from pptx import Presentation
  with tempfile.TemporaryDirectory() as root:
   digest='b'*64;path=Path(root)/'originals'/digest[:2]/digest;path.parent.mkdir(parents=True)
   ppt=Presentation();ppt.slides.add_slide(ppt.slide_layouts[6]);ppt.slides.add_slide(ppt.slide_layouts[6]);ppt.save(path)
   temp=Path(root)/'temp';temp.mkdir();reader=VisualReader(Path(root)/'originals',temp)
   images=reader(dict(name='lesson.pptx',version=digest),dict(passages=[dict(locator='슬라이드 2 · 블록 1')]))
   self.assertTrue(images[0].startswith(b'\x89PNG\r\n\x1a\n'))

 def test_text_has_no_visual_and_image_requires_real_version(self):
  with tempfile.TemporaryDirectory() as root:
   reader=VisualReader(Path(root),Path(root))
   self.assertEqual(reader(dict(name='test.txt'),dict(passages=[])),[])
   with self.assertRaises(ValueError):reader(dict(name='test.png',version='../bad'),dict(passages=[]))

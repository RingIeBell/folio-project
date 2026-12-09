import io,tempfile,unittest,zipfile,zlib
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from docx import Document
from folio.extract import extract
from folio.visual_source import VisualReader

def png():
 b=io.BytesIO();Image.new('RGB',(32,24),'blue').save(b,'PNG');return b.getvalue()

class EmbeddedVisualTests(unittest.TestCase):
 def test_docx_and_hwpx_embedded_images_are_in_snapshot_and_rendered(self):
  for kind in ('docx','hwpx'):
   with self.subTest(kind=kind),tempfile.TemporaryDirectory() as root:
    base=Path(root);source=base/('sample.'+kind)
    if kind=='docx':
     d=Document();d.add_paragraph('본문 설명');d.add_picture(io.BytesIO(png()));d.save(source)
    else:
     with zipfile.ZipFile(source,'w') as z:
      z.writestr('Contents/section0.xml','<root><p><t>본문 설명</t></p></root>');z.writestr('BinData/image1.png',png())
    passages,warnings=extract(source,source.name);markers=[x for x in passages if x.locator.startswith('내부 그림 ')]
    self.assertEqual(len(markers),1);self.assertFalse(warnings)
    digest='d'*64;blob=base/'originals'/digest[:2]/digest;blob.parent.mkdir(parents=True);blob.write_bytes(source.read_bytes());temp=base/'temp';temp.mkdir()
    result=VisualReader(base/'originals',temp)({'name':source.name,'version':digest},{'passages':[{'locator':markers[0].locator}]})
    self.assertTrue(result[0].startswith(b'\x89PNG\r\n\x1a\n'))
 def test_svg_embedded_picture_is_rendered_without_external_resources(self):
  with tempfile.TemporaryDirectory() as root:
   base=Path(root);digest='e'*64;blob=base/'originals'/digest[:2]/digest;blob.parent.mkdir(parents=True)
   svg='<svg xmlns="http://www.w3.org/2000/svg" width="30" height="30"><rect width="30" height="30" fill="blue"/></svg>'
   with zipfile.ZipFile(blob,'w') as z:z.writestr('BinData/picture.svg',svg)
   temp=base/'temp';temp.mkdir();reader=VisualReader(base/'originals',temp)
   self.assertTrue(reader({'name':'figure.hwpx','version':digest},{'passages':[{'locator':'내부 그림 1'}]})[0].startswith(b'\x89PNG'))
   svg='<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.com/image.png"/></svg>'
   with zipfile.ZipFile(blob,'w') as z:z.writestr('BinData/picture.svg',svg)
   with self.assertRaises(ValueError):reader({'name':'figure.hwpx','version':digest},{'passages':[{'locator':'내부 그림 1'}]})

 def test_compressed_hwp_image_is_decoded(self):
  from folio.embedded_images import image_refs,read_image
  compressor=zlib.compressobj(wbits=-15);compressed=compressor.compress(png())+compressor.flush()
  class FakeOle:
   def __init__(self,*args):pass
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def listdir(self):return [['BinData','BIN0001.png']]
   def openstream(self,key):return io.BytesIO((b'\0'*36+b'\x01\0\0\0') if key=='FileHeader' else compressed)
  with patch('olefile.OleFileIO',FakeOle):
   refs=image_refs(Path('fixture'),'hwp');self.assertEqual(len(refs),1)
   self.assertEqual(read_image(Path('fixture'),'hwp',0),png())

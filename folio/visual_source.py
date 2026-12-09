"""Render immutable source pages for multimodal report reviews."""
import io
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from .adapters import BlobStore
from .scan_pdf import render_pdf_page

def render_embedded_png(path,kind,index):
    from .embedded_images import read_image,image_refs
    from PIL import Image,ImageOps,UnidentifiedImageError
    raw=read_image(path,kind,index)
    try:image=Image.open(io.BytesIO(raw))
    except UnidentifiedImageError:
        ref=image_refs(path,kind)[index]
        suffix=Path(ref[-1] if isinstance(ref,tuple) else ref).suffix.lower()
        if suffix not in ('.svg','.wmf','.emf'):raise ValueError('지원하지 않는 내부 그림 형식입니다.')
        if suffix=='.svg':
            from defusedxml import ElementTree
            root=ElementTree.fromstring(raw)
            text=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8','replace')
            unsafe=re.compile(r'(?i)@import|@font-face|<\?xml-stylesheet|url\(\s*[\"\']?(?!#)')
            if unsafe.search(text):raise ValueError('외부 리소스가 포함된 SVG는 처리할 수 없습니다.')
            for node in root.iter():
                if node.tag.rsplit('}',1)[-1].lower() in ('script','foreignobject'):raise ValueError('SVG 안에 지원하지 않는 요소가 있습니다.')
                if unsafe.search(node.text or ''):raise ValueError('외부 리소스가 포함된 SVG는 처리할 수 없습니다.')
                for key,value in node.attrib.items():
                    if unsafe.search(value):raise ValueError('외부 리소스가 포함된 SVG는 처리할 수 없습니다.')
                    if key.rsplit('}',1)[-1].lower() in ('href','src') and not (value.startswith('#') or re.match(r'^data:image/(png|jpeg|gif|webp);base64,',value,re.I)):
                        raise ValueError('외부 리소스가 포함된 SVG는 처리할 수 없습니다.')
        with tempfile.TemporaryDirectory(prefix='folio-embedded-') as work:
            directory=Path(work);source=directory/('image'+suffix);source.write_bytes(raw)
            subprocess.run(['libreoffice','-env:UserInstallation='+(directory/'profile').as_uri(),'--headless','--convert-to','png','--outdir',str(directory),str(source)],capture_output=True,timeout=90,check=True)
            target=directory/'image.png'
            if not target.is_file():raise ValueError('문서 내부 그림을 변환할 수 없습니다.')
            with Image.open(target) as converted:
                converted=ImageOps.exif_transpose(converted);converted.thumbnail((1800,1800));output=io.BytesIO();converted.convert('RGB').save(output,'PNG');return output.getvalue()
    with image:
        image=ImageOps.exif_transpose(image);image.thumbnail((1800,1800));output=io.BytesIO();image.convert('RGB').save(output,'PNG');return output.getvalue()

class VisualReader:
    def __init__(self,root,temp):
        self.blobs=BlobStore(root)
        self.temp=Path(temp)
    def __call__(self,item,chunk):
        suffix=Path(item.get('name','')).suffix.lower()
        if suffix not in {'.pdf','.pptx','.png','.jpg','.jpeg','.webp','.gif','.tiff','.bmp','.hwp','.hwpx','.docx'}:return []
        if suffix in {'.hwp','.hwpx','.docx'}:
            markers=[re.fullmatch(r'내부 그림 (\d+)',p.get('locator','')) for p in chunk.get('passages',[])]
            markers=[m for m in markers if m]
            if not markers:return []
            if len(markers)!=1:raise ValueError('문서 내부 그림 검토 단위를 확인하세요.')
            return [render_embedded_png(self.blobs.path(item.get('version','')),suffix,int(markers[0].group(1))-1)]
        path=self.blobs.path(item.get('version',''))
        if suffix in {'.png','.jpg','.jpeg','.webp','.gif','.tiff','.bmp'}:
            from PIL import Image
            with Image.open(path) as image:
                image.seek(0);image.thumbnail((1800,1800));output=io.BytesIO();image.convert('RGB').save(output,'PNG');return [output.getvalue()]
        pages=[]
        for passage in chunk.get('passages',[]):
            match=re.search(r'(\d+)쪽|슬라이드\s*(\d+)',passage.get('locator',''))
            if match:
                number=int(next(x for x in match.groups() if x))
                if number not in pages:pages.append(number)
        if not pages:raise ValueError('그림·표의 원문 쪽을 확인할 수 없습니다.')
        if len(pages)>1:raise ValueError('그림·표 검토 단위를 확인하세요.')
        if suffix=='.pptx':
            dest=self.temp/(item['version']+'.pdf')
            if not dest.exists():
                source=self.temp/(item['version']+'.pptx');shutil.copyfile(path,source)
                profile=(self.temp/'office-profile').as_uri()
                subprocess.run(['libreoffice','-env:UserInstallation='+profile,'--headless','--convert-to','pdf','--outdir',str(self.temp),str(source)],capture_output=True,timeout=180,check=True)
                if not dest.exists():raise ValueError('슬라이드 그림을 읽을 수 없습니다.')
            path=dest
        return [render_pdf_page(path,pages[0])]

@contextmanager
def visual_reader(root):
    with tempfile.TemporaryDirectory(prefix='folio-report-visual-') as work:
        yield VisualReader(Path(root)/'originals',Path(work))

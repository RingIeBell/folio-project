"""Local PDF rasterization and OCR adapters used by scan analysis."""
import subprocess
import tempfile
from pathlib import Path
from .scan_analysis import PageInput

def render_pdf_pages(path):
    from pypdf import PdfReader
    reader=PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(''): raise ValueError('암호가 필요합니다.')
    with tempfile.TemporaryDirectory(prefix='folio-scan-') as work:
        for number in range(1,len(reader.pages)+1):
            target=Path(work)/'page'
            subprocess.run(['pdftoppm','-f',str(number),'-l',str(number),'-scale-to','1800',
                            '-singlefile','-png',str(path),str(target)],
                           timeout=90,check=True,capture_output=True)
            image=target.with_suffix('.png').read_bytes()
            target.with_suffix('.png').unlink()
            yield PageInput(number,image)

def recognize_page(image):
    proc=subprocess.run(['tesseract','stdin','stdout','-l','kor+eng'],input=image,
                        capture_output=True,timeout=90,check=True)
    return proc.stdout.decode('utf-8','replace').strip()

def render_pdf_page(path,number):
    from pypdf import PdfReader
    reader=PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(''):raise ValueError('암호가 필요합니다.')
    if number<1 or number>len(reader.pages):raise ValueError('쪽 번호를 확인하세요.')
    with tempfile.TemporaryDirectory(prefix='folio-scan-') as work:
        target=Path(work)/'page'
        subprocess.run(['pdftoppm','-f',str(number),'-l',str(number),'-scale-to','1800',
                        '-singlefile','-png',str(path),str(target)],timeout=90,check=True,capture_output=True)
        return target.with_suffix('.png').read_bytes()

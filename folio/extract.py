"""Local format adapters. Original bytes are never edited."""
import csv
import codecs
import io
import re
import shutil
import struct
import subprocess
import tempfile
import unicodedata
import zipfile
import zlib
from pathlib import Path
from defusedxml import ElementTree as XML
from openpyxl.utils import get_column_letter
from .domain import DAMAGED_PDF, LOCKED_PDF, DocumentReadError, Passage

MAX_PARTS = 30000
MAX_TEXT = 6000
SOURCE_EXTENSIONS={'.c','.h','.cc','.cpp','.cxx','.hpp','.hxx','.py','.java','.js','.jsx','.ts','.tsx','.css','.html','.sql','.sh','.ps1','.xml','.yaml','.yml','.ini','.toml'}

def decode(raw):
    for enc in ('utf-8-sig', 'utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'cp949'):
        try: return raw.decode(enc)
        except UnicodeError: pass
    return raw.decode('utf-8','replace')

def text_encoding(path):
    with path.open('rb') as stream:
        start=stream.read(3)
        if start.startswith((b'\xff\xfe',b'\xfe\xff')): return 'utf-16'
        stream.seek(0)
        decoder=codecs.getincrementaldecoder('utf-8-sig')('strict')
        try:
            while chunk:=stream.read(65536): decoder.decode(chunk)
            decoder.decode(b'',final=True)
            return 'utf-8-sig'
        except UnicodeError: return 'cp949'

def text_passages(path):
    encoding=text_encoding(path)
    with path.open('r',encoding=encoding,errors='replace',newline=None) as stream:
        line_no=1
        blank_lines=0
        line_has_text=False
        while block:=stream.readline(MAX_TEXT):
            content=block.rstrip('\r\n')
            if content.strip():
                prefix='\n'*min(blank_lines,MAX_TEXT-len(content))
                yield Passage(f'{line_no}행',prefix+content)
                blank_lines=0
                line_has_text=True
            if block.endswith('\n'):
                if not line_has_text and line_no>1:
                    blank_lines+=1
                line_has_text=False
                line_no+=1

def cells(sheet, rows, *, repeat_row_context=True):
    header = []
    for row_no, row in enumerate(rows,1):
        values = [(i,str(value)) for i,value in enumerate(row) if value is not None and value!='']
        if not values: continue
        is_header=not header
        if is_header:
            header = [str(x) if x is not None else '' for x in row]
        context = ' · '.join((header[i]+' ' if i<len(header) else '')+v for i,v in values)[:MAX_TEXT//2]
        for i,value in values:
            key = header[i] if i<len(header) else ''
            focus=key+' '+value[:100]
            if repeat_row_context:
                text=f'{key} {value} | {context}'
            else:
                text=value if is_header or not key else f'{key} {value}'
                focus += ' | '+context
            yield Passage(f'{sheet}!{get_column_letter(i+1)}{row_no}',text[:MAX_TEXT],focus)

def xlsx(path):
    from openpyxl import load_workbook
    from itertools import zip_longest
    with path.open('rb') as file, path.open('rb') as other:
        book = load_workbook(file,read_only=True,data_only=False)
        cached = load_workbook(other,read_only=True,data_only=True)
        try:
            for sheet in book:
                # Limit pathological sparse worksheet dimensions.
                if sheet.max_row and sheet.max_column and sheet.max_row*sheet.max_column>5000000:
                    raise ValueError('spreadsheet dimension limit')
                def rendered():
                    for formulas,values in zip(sheet.iter_rows(),cached[sheet.title].values):
                        yield [f'{cell.value} (저장된 결과 {v if v is not None else "없음"})' if cell.data_type=='f' else cell.value
                               for cell,v in zip_longest(formulas,values) if cell is not None]
                yield from cells(sheet.title,rendered(),repeat_row_context=False)
        finally:
            book.close()
            cached.close()

def word(path):
    from docx import Document
    doc=Document(path)
    for i,p in enumerate(doc.paragraphs,1):
        if p.text.strip(): yield Passage(f'본문 · {i}단락',p.text[:MAX_TEXT])
    for i,t in enumerate(doc.tables,1):
        yield from cells(f'표 {i}',([cell.text for cell in r.cells] for r in t.rows))

def slides(path):
    from pptx import Presentation
    for i,s in enumerate(Presentation(path).slides,1):
        has_text=False
        for j,shape in enumerate(s.shapes,1):
            if shape.has_text_frame and shape.text.strip():
                has_text=True
                yield Passage(f'슬라이드 {i} · 블록 {j}',shape.text.replace('\v','\n')[:MAX_TEXT])
            if shape.has_table:
                for passage in cells(f'슬라이드 {i} 표 {j}',([c.text.replace('\v','\n') for c in row.cells] for row in shape.table.rows)):
                    has_text=True
                    yield passage
        if not has_text:yield Passage(f'슬라이드 {i} · 시각 자료','[원본 슬라이드가 보관되어 있습니다.]')

def hwpx_text(node,in_text=False):
    tag=node.tag.rsplit('}',1)[-1]
    if tag=='lineBreak':
        yield '\n'
        return
    in_text=in_text or tag=='t'
    if in_text and node.text:
        yield node.text
    for child in node:
        if child.tag.rsplit('}',1)[-1]!='p':
            yield from hwpx_text(child,in_text)
        if in_text and child.tail:
            yield child.tail

def hwpx(path):
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if re.fullmatch(r'Contents/section\d+\.xml',n)):
            tree=XML.fromstring(z.read(name))
            for i,p in enumerate(tree.findall('.//{*}p'),1):
                t=''.join(hwpx_text(p)).strip()
                if t: yield Passage(f'{Path(name).stem} · {i}단락',t[:MAX_TEXT])

# HWP 5 paragraph controls carry a 12-byte payload and a closing code.
HWP_LONG_CONTROLS = frozenset(range(1,10)) | {11,12,14,15,16,17,18,19,20,21,22,23}

def decode_hwp_paragraph(raw):
    if len(raw)%2:
        raise ValueError('damaged HWP paragraph')
    content=bytearray()
    offset=0
    while offset<len(raw):
        code=struct.unpack_from('<H',raw,offset)[0]
        if code in HWP_LONG_CONTROLS:
            if offset+16>len(raw) or struct.unpack_from('<H',raw,offset+14)[0]!=code:
                raise ValueError('damaged HWP control')
            if code==9:content.extend(b' \x00')
            offset+=16
            continue
        if code>=32:
            content.extend(raw[offset:offset+2])
        elif code==10:
            content.extend(b'\n\x00')
        elif code in (13,30,31):
            content.extend(b' \x00')
        elif code==24:
            content.extend(b'-\x00')
        offset+=2
    return content.decode('utf-16le','strict').strip()

def hwp(path):
    import olefile
    with olefile.OleFileIO(path) as doc:
        header=doc.openstream('FileHeader').read(40)
        if len(header)<40 or not header.startswith(b'HWP Document File'):
            raise ValueError('invalid HWP header')
        flags=int.from_bytes(header[36:40],'little')
        if flags & 6:
            raise DocumentReadError('암호로 보호되었거나 배포용으로 제한된 HWP입니다. 원본을 확인하고 읽을 수 있는 복사본을 다시 올려 주세요.')
        for key in sorted(k for k in doc.listdir() if k[0]=='BodyText' and k[-1].startswith('Section')):
            buf=doc.openstream(key).read()
            if flags & 1:
                inflater=zlib.decompressobj(-15)
                buf=inflater.decompress(buf,32*1024*1024)
                if not inflater.eof: raise ValueError('HWP section limit')
            off=0
            while off+4<=len(buf):
                pos=off
                item=struct.unpack_from('<I',buf,off)[0]; off+=4
                size=item>>20
                if size==4095:
                    size=struct.unpack_from('<I',buf,off)[0]; off+=4
                if off+size>len(buf): raise ValueError('damaged HWP')
                if item&1023==67:
                    text=decode_hwp_paragraph(buf[off:off+size])
                    if text: yield Passage(f'{key[-1]} · {pos}',text[:MAX_TEXT])
                off+=size

def hwp_with_images(path):
    from .embedded_images import image_refs
    try:
        yield from hwp(path)
        for i,_ in enumerate(image_refs(path,'hwp'),1):
            yield Passage(f'내부 그림 {i}',f'[원본 문서의 내부 그림 {i}입니다. 그림과 주변 내용을 함께 확인하세요.]')
    except (OSError,ValueError,struct.error,zlib.error) as error:
        raise DocumentReadError(
            'HWP 파일이 손상됐거나 형식이 맞지 않을 수 있습니다. 원본을 확인하고 정상 파일을 다시 올려 주세요.'
        ) from error


def ocr(path):
    if not shutil.which('tesseract'): return ''
    p=subprocess.run(['tesseract',str(path),'stdout','-l','kor+eng'],capture_output=True,timeout=40,check=False)
    return p.stdout.decode('utf-8','replace').strip() if p.returncode==0 else ''

def ocr_passages(tsv):
    lines={}
    for row in csv.DictReader(io.StringIO(tsv),delimiter='\t',quoting=csv.QUOTE_NONE):
        word=(row.get('text') or '').strip()
        if row.get('level')!='5' or not word:continue
        key=tuple(row[k] for k in ('page_num','block_num','par_num','line_num'))
        x,y,w,h=(int(row[k]) for k in ('left','top','width','height'))
        lines.setdefault(key,[]).append((word,x,y,x+w,y+h))
    items=[]
    for i,line in enumerate(lines.values(),1):
        x=min(t[1] for t in line);y=min(t[2] for t in line)
        w=max(t[3] for t in line)-x;h=max(t[4] for t in line)-y
        items.append(Passage(f'이미지 · {i}행 [{x},{y},{w},{h}]',' '.join(t[0] for t in line)[:MAX_TEXT]))
    return items

def pdf_extent(path):
    # Read the page tree even when text extraction is partial or the pages are blank.
    try:
        info=subprocess.run(['pdfinfo',str(path)],capture_output=True,timeout=20,check=True)
    except (OSError,subprocess.SubprocessError):
        return None
    match=re.search(rb'^Pages:\s*(\d+)\s*$',info.stdout,re.MULTILINE)
    return int(match[1]) if match else None

def garbled_pdf_text(text):
    if len(re.findall(r'(?<=[가-힣A-Za-z0-9])堺(?=[가-힣A-Za-z0-9])',text))>=3:
        return True
    if text.count('\ufffd')>=3:
        return True
    for run in re.findall(r'[^\x00-\x7f]+',text):
        # A word mixing unrelated scripts is stronger evidence than the
        # presence of a foreign language anywhere on the page.
        scripts=set()
        for char in run:
            if not unicodedata.category(char).startswith(('L','M')):
                scripts.clear()
                continue
            script=unicodedata.name(char,'').split(' ',1)[0]
            if script in {'','LATIN','HANGUL','CJK','HIRAGANA','KATAKANA','COMBINING','MODIFIER'}:
                scripts.clear()
                continue
            scripts.add(script)
            if len(scripts)>1:
                return True
    return False


def _hangul_count(text):
    return sum('가'<=char<='힣' for char in text)


def choose_pdf_text(original,alternative,*,suspect_font=False):
    if not suspect_font and not garbled_pdf_text(original):
        return original,False
    if (_hangul_count(alternative)>=2 and _hangul_count(alternative)>=_hangul_count(original)
            and (not suspect_font or _hangul_count(alternative)>_hangul_count(original))
            and not garbled_pdf_text(alternative)):
        return alternative,False
    return original,True


def _unmapped_korean_font(font):
    if not font or font.get('/Subtype')!='/Type0' or font.get('/ToUnicode'):
        return False
    if font.get('/Encoding') not in ('/Identity-H','/Identity-V'):
        return False
    descendants=font.get('/DescendantFonts') or []
    ordering=descendants[0].get_object().get('/CIDSystemInfo',{}).get('/Ordering') if descendants else None
    name=str(font.get('/BaseFont','')).casefold()
    return ordering=='Korea1' or 'applesdgothicneo' in name


def pdf(path,warnings):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader=PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(''):
            raise DocumentReadError(LOCKED_PDF)
        yield from pdf_pages(path,reader,warnings)
    except PdfReadError as error:
        raise DocumentReadError(DAMAGED_PDF) from error


def pdf_pages(path,reader,warnings):
    for i,page in enumerate(reader.pages,1):
        if i>300:
            warnings.append('앞 300쪽을 처리했습니다.');break
        try:
            suspect_font=False

            def inspect_font(fragment, _cm, _tm, font, _size):
                nonlocal suspect_font
                if not suspect_font and _unmapped_korean_font(font):
                    suspect_font=any(not char.isascii() and not '가'<=char<='힣'
                                     and (unicodedata.category(char).startswith(('L','M')) or unicodedata.category(char)=='Cn')
                                     for char in fragment)

            text=(page.extract_text(visitor_text=inspect_font) or '').strip()
            if '\x00' in text:
                try:
                    result=subprocess.run(['pdftotext','-f',str(i),'-l',str(i),'-enc','UTF-8',str(path),'-'],capture_output=True,timeout=45,check=True)
                    alternative=result.stdout.decode('utf-8','replace').strip()
                    if alternative and '\x00' not in alternative and '\ufffd' not in alternative:
                        text=alternative
                except (OSError,subprocess.SubprocessError):
                    pass
            if suspect_font or garbled_pdf_text(text):
                uncertain=True
                try:
                    result=subprocess.run(['pdftotext','-f',str(i),'-l',str(i),'-enc','UTF-8',str(path),'-'],capture_output=True,timeout=45,check=True)
                    text,uncertain=choose_pdf_text(text,result.stdout.decode('utf-8','replace').strip(),suspect_font=suspect_font)
                except (OSError,subprocess.SubprocessError):uncertain=True
                if uncertain:warnings.append(f'{i}쪽 글자 인식 확인 필요')
            if not text and shutil.which('pdftoppm'):
                with tempfile.TemporaryDirectory() as work:
                    base=str(Path(work)/'page')
                    subprocess.run(['pdftoppm','-f',str(i),'-l',str(i),'-scale-to','1800','-singlefile','-png',str(path),base],timeout=45,check=True,capture_output=True)
                    text=ocr(base+'.png')
            if not text:text='[원본 페이지가 보관되어 있습니다.]'
            for off in range(0,len(text),MAX_TEXT):
                yield Passage(f'{i}쪽',text[off:off+MAX_TEXT])
        except (subprocess.SubprocessError,ValueError):
            warnings.append(f'{i}쪽 분석 실패')

def extract(path,name):
    suffix=Path(name).suffix.lower()
    warnings=[]
    is_zip=zipfile.is_zipfile(path)
    if is_zip:
        with zipfile.ZipFile(path) as z:
            entries=z.infolist()
            if len(entries)>15000 or sum(x.file_size for x in entries)>200*1024*1024:
                return [],['압축 해제 한도 초과']
            files=set(z.namelist())
        for marker,ext in [('xl/workbook.xml','.xlsx'),('word/document.xml','.docx'),('ppt/presentation.xml','.pptx'),('Contents/section0.xml','.hwpx')]:
            if marker in files:
                suffix=ext;break
    with path.open('rb') as f: magic=f.read(16)
    if magic.startswith(b'%PDF-'): suffix='.pdf'
    handlers={'.xlsx':xlsx,'.docx':word,'.pptx':slides,'.hwpx':hwpx,'.hwp':hwp_with_images}
    if suffix in handlers:seq=handlers[suffix](path)
    elif suffix=='.pdf':seq=pdf(path,warnings)
    elif suffix in {'.png','.jpg','.jpeg','.webp','.tiff','.bmp'}:
        from PIL import Image
        with Image.open(path) as image:image.verify()
        seq=[Passage('이미지','[원본 이미지가 보관되어 있습니다.]')]
    elif suffix in {'.txt','.md','.csv','.tsv','.url','.srt','.vtt','.log','.json'} | SOURCE_EXTENSIONS:
        if suffix in SOURCE_EXTENSIONS:
            with path.open('rb') as stream: sample=stream.read(65536)
            if b'\x00' in sample and not sample.startswith((b'\xff\xfe',b'\xfe\xff')):
                return [],['텍스트가 아닌 파일입니다 · 원본 다운로드 가능']
        if suffix in {'.csv','.tsv'}:
            with path.open('rb') as f: raw=f.read(4000001)
            if len(raw)>4000000: warnings.append('앞 4 MB를 처리했습니다.')
            text=decode(raw[:4000000])
            seq=cells('표',csv.reader(io.StringIO(text),delimiter='\t' if suffix=='.tsv' else ','),repeat_row_context=False)
        else: seq=text_passages(path)
    else: return [],['내용 변환을 지원하지 않는 형식 · 원본 다운로드 가능']
    if suffix in {'.docx','.hwpx'}:
        from .embedded_images import image_refs
        from itertools import chain
        refs=image_refs(path,suffix)
        seq=chain(seq,(Passage(f'내부 그림 {i}',f'[원본 문서의 내부 그림 {i}입니다. 그림과 주변 내용을 함께 확인하세요.]') for i in range(1,len(refs)+1)))
    out=[]
    removed_nul=False
    for p in seq:
        if len(out)>=MAX_PARTS:
            warnings.append('검색 조각 수 한도에 도달했습니다.');break
        if any('\x00' in value for value in (p.locator,p.text,p.focus)):
            removed_nul=True
            p=Passage(p.locator.replace('\x00',''),p.text.replace('\x00',''),p.focus.replace('\x00',''))
        out.append(p)
    if removed_nul:warnings.append('본문의 지원되지 않는 문자를 제거했습니다. 원문을 확인하세요.')
    if not out and not warnings: warnings.append('검색 가능한 본문이 없습니다.')
    return out,warnings


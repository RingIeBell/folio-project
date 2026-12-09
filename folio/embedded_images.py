"""Read embedded raster assets without extracting untrusted paths to disk."""
import zlib
import zipfile
from pathlib import PurePath

MAX_IMAGE_BYTES=32*1024*1024
IMAGE_EXTENSIONS={'.png','.jpg','.jpeg','.gif','.bmp','.tif','.tiff','.webp','.svg','.emf','.wmf'}

def image_refs(path,kind):
    kind=kind.lower().lstrip('.')
    if kind in ('docx','hwpx'):
        prefix='word/media/' if kind=='docx' else 'bindata/'
        with zipfile.ZipFile(path) as archive:
            refs=[info.filename for info in archive.infolist() if not info.is_dir() and info.filename.lower().startswith(prefix) and PurePath(info.filename).suffix.lower() in IMAGE_EXTENSIONS]
            if len(refs)>2000:raise ValueError('문서 내부 그림이 너무 많습니다.')
            return sorted(refs,key=str.casefold)
    if kind=='hwp':
        import olefile
        with olefile.OleFileIO(path) as doc:
            refs=[tuple(x) for x in doc.listdir() if len(x)>1 and x[0].lower()=='bindata' and PurePath(x[-1]).suffix.lower() in IMAGE_EXTENSIONS]
            if len(refs)>2000:raise ValueError('문서 내부 그림이 너무 많습니다.')
            return sorted(refs,key=lambda x:'/'.join(x).casefold())
    return []

def read_image(path,kind,index):
    kind=kind.lower().lstrip('.')
    refs=image_refs(path,kind)
    if not isinstance(index,int) or index<0 or index>=len(refs):raise ValueError('원본 내부 그림 위치를 확인하세요.')
    if kind in ('docx','hwpx'):
        with zipfile.ZipFile(path) as archive:
            info=archive.getinfo(refs[index])
            if info.file_size>MAX_IMAGE_BYTES:raise ValueError('문서 내부 그림 크기 제한을 초과했습니다.')
            return archive.read(info)
    import olefile
    with olefile.OleFileIO(path) as doc:
        header=doc.openstream('FileHeader').read(40)
        if len(header)<40:raise ValueError('HWP 머리글이 손상됐습니다.')
        flags=int.from_bytes(header[36:40],'little')
        if flags & 6:raise ValueError('보호된 HWP는 분석할 수 없습니다.')
        raw=doc.openstream(refs[index]).read(MAX_IMAGE_BYTES+1)
    if len(raw)>MAX_IMAGE_BYTES:raise ValueError('문서 내부 그림 크기 제한을 초과했습니다.')
    if flags&1:
        try:
            dec=zlib.decompressobj(-15);data=dec.decompress(raw,MAX_IMAGE_BYTES+1)
            if len(data)>MAX_IMAGE_BYTES or not dec.eof:raise ValueError('문서 내부 그림 압축 크기 제한을 초과했습니다.')
            return data
        except zlib.error:pass
    return raw

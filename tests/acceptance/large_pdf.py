"""Run only in an isolated QA web container with its worker and PostgreSQL."""
import hashlib
import tempfile
import time
import httpx


def write_pdf(file, padding):
    file.write(b'%PDF-1.4\n')
    offsets=[0]
    def obj(number, body):
        offsets.append(file.tell())
        file.write(f'{number} 0 obj\n'.encode()+body+b'\nendobj\n')
    obj(1,b'<< /Type /Catalog /Pages 2 0 R >>')
    obj(2,b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>')
    obj(3,b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>')
    obj(4,b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    page=b'BT /F1 12 Tf 10 100 Td (synthetic large archive) Tj ET'
    obj(5,f'<< /Length {len(page)} >>\nstream\n'.encode()+page+b'\nendstream')
    offsets.append(file.tell())
    file.write(f'6 0 obj\n<< /Length {padding} >>\nstream\n'.encode())
    file.seek(padding-1,1)
    file.write(b'\0\nendstream\nendobj\n')
    start=file.tell()
    file.write(b'xref\n0 7\n0000000000 65535 f \n')
    for pos in offsets[1:]:
        file.write(f'{pos:010} 00000 n \n'.encode())
    file.write(f'trailer\n<< /Root 1 0 R /Size 7 >>\nstartxref\n{start}\n%%EOF\n'.encode())


def check():
    with tempfile.TemporaryFile() as f,httpx.Client(base_url='http://127.0.0.1:8765',timeout=150) as client:
        write_pdf(f,129*1024**2)
        length=f.tell()
        f.seek(0)
        digest=hashlib.file_digest(f,'sha256').hexdigest()
        f.seek(0)
        response=client.post('/api/documents',files={'file':('large-acceptance.pdf',f)},headers={'X-Folio':'1'})
        response.raise_for_status()
        row=response.json()
        assert row['id']==digest and row['size']==length
        actual=hashlib.sha256()
        with client.stream('GET','/api/documents/'+digest+'/original') as download:
            download.raise_for_status()
            for block in download.iter_bytes():actual.update(block)
        assert actual.hexdigest()==digest
        for _ in range(120):
            rows=client.get('/api/documents/'+digest+'/passages').json()
            if rows:break
            time.sleep(1)
        assert any('synthetic large archive' in r['text'] for r in rows)
        print('PASS large PDF',length,'bytes, checksum, local text extraction')


if __name__=='__main__':check()

"""Ingest a verified snapshot from the legacy exam application's PostgreSQL store."""
import base64
from contextlib import ExitStack
import hashlib
import json
import sys
import tempfile


def transfer(library, stream):
    header=json.loads(next(stream))
    if header.get("format")!=1:
        raise ValueError("시험 자료 이전 형식을 확인하세요.")
    if any(header[k] for k in ("guides","results","archives","candidates","notices","reviews")):
        raise ValueError("이 스냅샷에는 별도 이전이 필요한 정리 문서 또는 학습 기록이 있습니다.")
    with ExitStack() as stack:
        entries=[]
        identities=set()
        for line in stream:
            row=json.loads(line)
            raw=base64.b64decode(row.pop("raw"),validate=True)
            identity=(row["exam"],row["material"])
            if (len(raw)!=row["size"] or hashlib.sha256(raw).hexdigest()!=row["digest"]
                    or identity in identities):
                raise ValueError("중복 ID 또는 원본 해시 불일치")
            identities.add(identity)
            file=stack.enter_context(tempfile.TemporaryFile())
            file.write(raw)
            file.seek(0)
            entries.append((row,file))
        if len(entries)!=header["materials"]:
            raise ValueError("이전 자료 수가 일치하지 않습니다.")
        library.import_exam_materials(entries)
        for row,_ in entries:
            if library.catalog.exam_origin(row['exam'],row['material'])!=row:
                raise ValueError("시험 자료 대응 기록 불일치")
        return {"materials":len(entries),"originals":len({row["digest"] for row,_ in entries}),
                "guides":header["guides"],"verified":True}


if __name__=="__main__":
    from .bootstrap import assemble
    lib=assemble()
    try:
        print(json.dumps(transfer(lib,sys.stdin)))
    finally:
        lib.catalog.close()

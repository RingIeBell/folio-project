"""Read-only snapshot of active exam materials, with a disposable rehearsal before applying."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parent
EXPORT="""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT json_build_object('format',1,'materials',(SELECT count(*) FROM material JOIN material_exam e ON e.id=exam WHERE NOT e.deleted),
 'guides',(SELECT count(*) FROM guide_revision),'results',(SELECT count(*) FROM generation_job WHERE result IS NOT NULL),
 'archives',(SELECT count(*) FROM generation_archive),'candidates',(SELECT count(*) FROM generation_candidate),
 'notices',(SELECT count(*) FROM exam_notice),'reviews',(SELECT count(*) FROM review_state));
SELECT json_build_object('exam',e.id,'exam_name',e.name,'exam_date',e.exam_date,'material',m.id,'name',m.name,
 'size',m.size,'digest',encode(sha256(m.original),'hex'),'raw',replace(encode(m.original,'base64'),chr(10),''),
 'status',m.status,'problem',m.problem,'attempt',m.attempt,
 'old_results',coalesce((SELECT json_agg(json_build_object('attempt',r.attempt,'blocks',r.blocks,'problems',r.problems)
 ORDER BY r.attempt) FROM material_result r WHERE r.exam=m.exam AND r.id=m.id),'[]'::json))
 FROM material m JOIN material_exam e ON e.id=m.exam WHERE NOT e.deleted ORDER BY m.exam,m.seq;
COMMIT;
"""


def migrate(source_compose, apply):
    src=['docker','compose','-p','moeum','-f',str(source_compose.resolve()),'exec','-T','db',
         'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','moeum','-d','moeum','-c',EXPORT]
    target=['docker','compose','-p','folio-personal','-f','compose.yaml','-f','compose.personal.yaml']
    container=subprocess.check_output([*target,'ps','-q','web'],cwd=ROOT,text=True).strip()
    if not container:raise ValueError('개인용 웹 컨테이너를 먼저 시작하세요.')
    image=subprocess.check_output(['docker','inspect','--format','{{.Image}}',container],text=True).strip()
    with tempfile.TemporaryFile() as snapshot:
        subprocess.run(src,stdout=snapshot,check=True)
        snapshot.seek(0)
        cmd=['docker','run','--rm','-i','--network','none','--read-only','--tmpfs','/tmp',
             '-e','FOLIO_DATA=/tmp/rehearsal',image,'python','-m','folio.exam_import']
        verified=json.loads(subprocess.check_output(cmd,stdin=snapshot))
        print('검수용 복사본 대조',verified)
        if apply:
            snapshot.seek(0)
            result=json.loads(subprocess.check_output([*target,'exec','-T','web','python','-m','folio.exam_import'],
                                               cwd=ROOT,stdin=snapshot))
            if result!=verified:raise ValueError('검수용 복사본과 실제 이전 집계 불일치')
            print('개인용 자료실 대조',result)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-compose',required=True,type=Path)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    migrate(args.source_compose,args.apply)

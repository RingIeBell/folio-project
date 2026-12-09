"""Offline consistent Docker backup and non-destructive restore into a new Compose project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parent
PG=['exec','-T','db']
PSQL=PG+['psql','-U','folio','-d','folio','-Atc']
FILE_PATTERN=re.compile(r'originals/([0-9a-f]{2})/([0-9a-f]{64})')
PACK="""import os,re,sys,tarfile
from pathlib import Path
os.chdir('/data')
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as tar:
 for p in Path('originals').glob('*/*'):
  if p.is_file() and re.fullmatch('[a-f0-9]{64}',p.name):tar.add(p,recursive=False)
"""

def inspect_files(stream):
    ids=set()
    with tarfile.open(fileobj=stream,mode='r|') as archive:
        for m in archive:
            match=FILE_PATTERN.fullmatch(m.name)
            if not m.isfile() or not match or match[1]!=match[2][:2] or match[2] in ids:
                raise ValueError('잘못된 원본 경로')
            if hashlib.file_digest(archive.extractfile(m),'sha256').hexdigest()!=match[2]:
                raise ValueError('원본 해시 불일치')
            ids.add(match[2])
    return ids

class Stack:
    def __init__(self,project,port,personal=False):
        if not re.fullmatch('[a-z][a-z0-9-]{0,40}',project):raise ValueError('프로젝트 이름을 확인하세요.')
        self.project=project
        self.env=dict(os.environ,FOLIO_PORT=str(port))
        self.config=['-f','compose.yaml']
        if personal or project=='folio-personal':
            self.config+=['-f','compose.personal.yaml']
            self.env['FOLIO_PERSONAL_PORT']=str(port)
        docker=shutil.which('docker')
        if not docker and os.name=='nt':
            docker=str(Path.home()/'AppData/Local/Programs/DockerDesktop/resources/bin/docker.exe')
        self.docker=docker or 'docker'
        self.env['PATH']=str(Path(self.docker).parent)+os.pathsep+self.env['PATH']

    def run(self,args,**kwargs):
        return subprocess.run([self.docker,'compose','-p',self.project,*self.config,*args],cwd=ROOT,env=self.env,check=True,**kwargs)
    def ids(self):
        return set(self.run([*PSQL,'SELECT DISTINCT version FROM documents'],capture_output=True,text=True).stdout.splitlines())

def hash_file(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def create(stack,target):
    if target.exists():raise ValueError('새 백업 폴더 이름을 선택하세요.')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage=Path(tmp)/'archive';stage.mkdir()
        running=stack.run(['ps','--status','running','--services'],capture_output=True,text=True).stdout.splitlines()
        resume=[s for s in ('web','worker','report-worker') if s in running]
        if 'db' not in running:raise ValueError('데이터베이스를 시작한 후 백업하세요.')
        try:
            if resume:stack.run(['stop',*resume])
            ids=stack.ids()
            with (stage/'database.dump').open('wb') as f:stack.run([*PG,'pg_dump','-Fc','-U','folio','folio'],stdout=f)
            with (stage/'files.tar').open('wb') as f:stack.run(['run','--no-deps','--rm','-T','web','python','-c',PACK],stdout=f)
            with (stage/'files.tar').open('rb') as f:
                if not ids.issubset(inspect_files(f)):raise ValueError('DB가 가리키는 원본이 없습니다.')
            manifest={'format':1,'documents':len(ids),'versions':sorted(ids),'hashes':{name:hash_file(stage/name) for name in ('database.dump','files.tar')}}
            (stage/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
            stage.rename(target)
        finally:
            if resume: stack.run(['start',*resume])

def verify_archive(source):
    manifest=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    if manifest['format']!=1:raise ValueError('백업 버전을 확인하세요.')
    for name in ('database.dump','files.tar'):
        if hash_file(source/name)!=manifest['hashes'][name]:raise ValueError('백업 검사 실패')
    with (source/'files.tar').open('rb') as f:
        if not set(manifest['versions']).issubset(inspect_files(f)):raise ValueError('원본 누락')
    versions=manifest['versions']
    if len(set(versions))!=len(versions) or manifest.get('documents')!=len(versions):
        raise ValueError('원본 수와 버전 목록 불일치')
    return manifest

def restore(stack,source):
    manifest=verify_archive(source)
    # Refuse all existing project data, including detached volumes from a stopped stack.
    existing=subprocess.check_output([stack.docker,'volume','ls','-q','--filter','label=com.docker.compose.project='+stack.project],env=stack.env)
    if existing.strip() or stack.run(['ps','-aq'],capture_output=True).stdout.strip():raise ValueError('복구에는 새 프로젝트 이름이 필요합니다.')
    stack.run(['up','-d','--wait','db'])
    with (source/'database.dump').open('rb') as f:stack.run([*PG,'pg_restore','--exit-on-error','-1','-U','folio','-d','folio'],stdin=f)
    with (source/'files.tar').open('rb') as f:stack.run(['run','--no-deps','--rm','-T','web','tar','--no-same-owner','-xf','-','-C','/data'],stdin=f)
    if stack.ids()!=set(manifest['versions']):raise ValueError('복구된 버전 목록 불일치')
    # A separate pass through the restored volume verifies the live bytes before enabling writes.
    with tempfile.TemporaryFile() as f:
        stack.run(['run','--no-deps','--rm','-T','web','python','-c',PACK],stdout=f)
        f.seek(0)
        if not stack.ids().issubset(inspect_files(f)):raise ValueError('복구된 원본 해시 불일치')
    stack.run(['up','-d','--wait','web','worker','report-worker'])

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['create','restore','verify'])
    p.add_argument('directory',type=Path)
    p.add_argument('--project',default='folio')
    p.add_argument('--port',type=int)
    p.add_argument('--personal',action='store_true',help='개인용 웹과 worker 구성 사용')
    args=p.parse_args()
    if args.command=='verify':
        verified=verify_archive(args.directory.resolve())
        print('해시 검증 완료 · 원본',verified['documents'],'개')
        raise SystemExit(0)
    personal=args.personal or args.project=='folio-personal'
    stack=Stack(args.project,args.port or (18765 if personal else 8765),personal)
    (create if args.command=='create' else restore)(stack,args.directory.resolve())


import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from .file_lock import exclusive_file_lock
from .domain import Conflict, Passage, query_terms, labeled_months, material_preview

schema = sa.MetaData()
C = sa.Column
docs = sa.Table('documents', schema,
    C('id',sa.String(64),primary_key=True), C('version',sa.String(64),nullable=False),
    C('name',sa.Text,nullable=False), C('title',sa.Text), C('size',sa.BigInteger,nullable=False), C('created',sa.String(40)),C('modified_at',sa.Float),
    C('status',sa.String(20)), C('reason',sa.Text), C('rev',sa.Integer), C('note',sa.Text),
    C('summary',sa.Text), C('summary_state',sa.String(16)), C('summary_token',sa.String(32)), C('summary_until',sa.Float),
    C('summary_completed',sa.Integer), C('summary_total',sa.Integer),
    C('tags',sa.JSON), C('manual_tags',sa.Boolean), C('star',sa.Boolean),
    C('page_count',sa.Integer), C('deleted',sa.Boolean), C('local',sa.Boolean), C('history',sa.JSON), C('token',sa.String(40)),
    C('lease',sa.Float), C('attempts',sa.Integer), C('policy_revision',sa.Integer,nullable=False,server_default='0'))
parts = sa.Table('passages',schema,C('doc_id',sa.String(64),sa.ForeignKey('documents.id'),primary_key=True),
    C('seq',sa.Integer,primary_key=True),C('locator',sa.Text),C('text',sa.Text),C('focus',sa.Text),
    C('original_text',sa.Text))
corrections=sa.Table('passage_corrections',schema,
    C('doc_id',sa.ForeignKey('documents.id'),primary_key=True),C('locator',sa.Text,primary_key=True),
    C('ordinal',sa.Integer,primary_key=True),C('text',sa.Text,nullable=False))
extraction_versions=sa.Table('extraction_versions',schema,
    C('id',sa.String(32),primary_key=True),C('doc_id',sa.ForeignKey('documents.id'),nullable=False,index=True),
    C('created',sa.Float,nullable=False),C('passages',sa.JSON,nullable=False),C('status',sa.String(20)),C('reason',sa.Text))
visual_pages=sa.Table('visual_page_requests',schema,
    C('id',sa.String(36),primary_key=True),C('doc_id',sa.ForeignKey('documents.id'),nullable=False),
    C('page',sa.Integer,nullable=False),C('revision',sa.Integer,nullable=False),C('policy_revision',sa.Integer,nullable=False),
    C('state',sa.String(24),nullable=False),C('created',sa.Float,nullable=False),C('authorized_at',sa.Float),
    C('ocr',sa.Text,nullable=False,server_default=''),C('description',sa.Text,nullable=False,server_default=''))
sa.Index('work_queue',docs.c.status,docs.c.lease)
family=sa.Table('version_families',schema,C('id',sa.String(64),primary_key=True),C('family',sa.String(64),index=True))
aliases=sa.Table('source_names',schema,C('id',sa.String(64),primary_key=True),C('name',sa.String(240),primary_key=True))
discarded=sa.Table('discarded_blobs',schema,C('id',sa.String(64),primary_key=True))
settings=sa.Table('preferences',schema,C('name',sa.String(64),primary_key=True),C('enabled',sa.Boolean))
ai_queue=sa.Table('ai_queue',schema,C('id',sa.String(64),primary_key=True),C('status',sa.String(20)),C('reason',sa.Text),C('token',sa.String(40)),C('lease',sa.Float))
requests = sa.Table('report_requests', schema, C('id',sa.String(36),primary_key=True),
    C('input',sa.JSON,nullable=False), C('state',sa.String(32),nullable=False), C('created',sa.Float,nullable=False),
    C('run_binding',sa.String(64)), C('owner',sa.String(36)), C('owner_until',sa.Float),C('review_total',sa.Integer),
    C('failure_code',sa.String(48)),C('history_hidden',sa.Boolean,nullable=False,server_default=sa.false()))
inputs = sa.Table('report_inputs', schema,
    C('request_id',sa.ForeignKey('report_requests.id'),primary_key=True), C('ordinal',sa.Integer,primary_key=True),
    C('doc_id',sa.ForeignKey('documents.id'),nullable=False,index=True), C('metadata',sa.JSON,nullable=False))
frozen_parts = sa.Table('report_passages', schema,
    C('request_id',sa.ForeignKey('report_requests.id'),primary_key=True), C('doc_id',sa.String(64),primary_key=True),
    C('seq',sa.Integer,primary_key=True), C('locator',sa.Text,nullable=False), C('text',sa.Text,nullable=False))
reports = sa.Table('reports',schema,C('id',sa.String(36),primary_key=True),C('revision',sa.Integer,nullable=False),
    C('document',sa.JSON,nullable=False),C('latest_request',sa.String(36),nullable=False),C('created_at',sa.Float),C('modified_at',sa.Float))
dispatches = sa.Table('report_dispatches',schema,C('id',sa.ForeignKey('report_requests.id'),primary_key=True),
    C('expires',sa.Float,nullable=False), C('authorized_at',sa.Float), C('policy_versions',sa.JSON))
report_steps = sa.Table('report_steps',schema,
    C('request_id',sa.ForeignKey('report_requests.id'),primary_key=True),
    C('ordinal',sa.Integer,primary_key=True),C('state',sa.String(20),nullable=False),
    C('approved_at',sa.Float,nullable=False),C('result',sa.JSON),C('model',sa.Text),C('prompt_version',sa.String(64)))
report_retries = sa.Table('report_retries',schema,
    C('parent',sa.ForeignKey('report_requests.id'),primary_key=True),
    C('child',sa.ForeignKey('report_requests.id'),nullable=False,unique=True))
review_cache=sa.Table('report_review_cache',schema,
    C('doc_id',sa.ForeignKey('documents.id'),primary_key=True),C('material_key',sa.String(64),primary_key=True),
    C('chunk_key',sa.String(64),primary_key=True),C('conditions_key',sa.String(64),primary_key=True),
    C('purpose_key',sa.String(64),primary_key=True),C('version_key',sa.String(64),primary_key=True),
    C('purpose',sa.Text,nullable=False),C('result',sa.JSON,nullable=False),C('created',sa.Float,nullable=False))
exam_origins = sa.Table('exam_material_origins',schema,C('exam',sa.Text,primary_key=True),
    C('material',sa.Text,primary_key=True),C('doc_id',sa.ForeignKey('documents.id'),nullable=False),
    C('metadata',sa.JSON,nullable=False))
public = [x for x in docs.c if x.name not in {'token','lease','attempts','history','manual_tags','page_count','policy_revision','summary_token','summary_until'}]
public.append(sa.func.nullif(docs.c.page_count,0).label('page_count'))
public.append(sa.select(sa.func.count(parts.c.seq)).where(parts.c.doc_id==docs.c.id)
              .correlate(docs).scalar_subquery().label('passage_count'))

class BlobStore:
    def __init__(self, root, max_bytes=128*1024*1024):
        if max_bytes<0: raise ValueError('원본 크기 제한은 0 이상이어야 합니다.')
        self.max_bytes=max_bytes
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def writing(self):
        return exclusive_file_lock(self.root/'.write.lock')

    def path(self, digest):
        if len(digest)!=64 or any(ch not in '0123456789abcdef' for ch in digest):
            raise ValueError('invalid file key')
        return self.root / digest[:2] / digest

    def put(self, stream):
        h, size = hashlib.sha256(), 0
        with tempfile.NamedTemporaryFile(dir=self.root,delete=False) as out:
            tmp = Path(out.name)
            try:
                while data := stream.read(1<<20):
                    size += len(data)
                    if self.max_bytes and size > self.max_bytes:
                        raise ValueError(f'파일당 저장 한도는 {self.max_bytes:,}바이트입니다.')
                    out.write(data)
                    h.update(data)
                out.flush()
                os.fsync(out.fileno())
            except BaseException:
                out.close()
                tmp.unlink(missing_ok=True)
                raise
        target = self.path(h.hexdigest())
        try:
            target.parent.mkdir(exist_ok=True)
            if not target.exists():
                os.replace(tmp,target)
        finally:
            tmp.unlink(missing_ok=True)
        return h.hexdigest(),size

class Catalog:
    def __init__(self, url, all_materials_ai=False, original_summary=False):
        self.engine = sa.create_engine(url, pool_pre_ping=True,json_serializer=lambda v:json.dumps(v,ensure_ascii=False))
        self.postgres = self.engine.dialect.name=='postgresql'
        self.all_materials_ai = all_materials_ai
        self.original_summary = original_summary

    def initialize(self):
        with self.engine.begin() as c:
            if self.postgres:
                c.execute(sa.text('SELECT pg_advisory_xact_lock(8351142)'))
            schema.create_all(c)
            step_columns={column['name'] for column in sa.inspect(c).get_columns('report_steps')}
            for name,kind in [('model','TEXT'),('prompt_version','VARCHAR(64)')]:
                if name not in step_columns:
                    c.exec_driver_sql(f'ALTER TABLE report_steps ADD COLUMN {name} {kind}')
            request_columns={column['name'] for column in sa.inspect(c).get_columns('report_requests')}
            for name,kind in [('run_binding','VARCHAR(64)'),('owner','VARCHAR(36)'),('owner_until','DOUBLE PRECISION'),
                              ('review_total','INTEGER'),('failure_code','VARCHAR(48)'),('history_hidden','BOOLEAN NOT NULL DEFAULT FALSE')]:
                if name not in request_columns:
                    c.exec_driver_sql(f'ALTER TABLE report_requests ADD COLUMN {name} {kind}')
            passage_columns={column['name'] for column in sa.inspect(c).get_columns('passages')}
            if 'original_text' not in passage_columns:
                c.exec_driver_sql('ALTER TABLE passages ADD COLUMN original_text TEXT')
            columns={column['name'] for column in sa.inspect(c).get_columns('documents')}
            if 'modified_at' not in columns:
                c.exec_driver_sql('ALTER TABLE documents ADD COLUMN modified_at DOUBLE PRECISION')
            for name,kind in [('summary_state','VARCHAR(16)'),('summary_token','VARCHAR(32)'),('summary_until','DOUBLE PRECISION'),('summary_completed','INTEGER'),('summary_total','INTEGER')]:
                if name not in columns:
                    c.exec_driver_sql(f'ALTER TABLE documents ADD COLUMN {name} {kind}')
            report_columns={column['name'] for column in sa.inspect(c).get_columns('reports')}
            for name in ('created_at','modified_at'):
                if name not in report_columns:c.exec_driver_sql(f'ALTER TABLE reports ADD COLUMN {name} DOUBLE PRECISION')
            if 'policy_revision' not in columns:
                c.exec_driver_sql('ALTER TABLE documents ADD COLUMN policy_revision INTEGER NOT NULL DEFAULT 0')
            if self.all_materials_ai:
                c.execute(docs.update().where(docs.c.local.is_(True)).values(
                    local=False,rev=sa.func.coalesce(docs.c.rev,0)+1,
                    policy_revision=docs.c.policy_revision+1))
            approval_columns={column['name'] for column in sa.inspect(c).get_columns('report_dispatches')}
            for name,kind in [('authorized_at','DOUBLE PRECISION'),('policy_versions','JSON')]:
                if name not in approval_columns:
                    c.exec_driver_sql(f'ALTER TABLE report_dispatches ADD COLUMN {name} {kind}')
            if 'page_count' not in columns:
                c.exec_driver_sql('ALTER TABLE documents ADD COLUMN page_count INTEGER')
            if 'title' not in columns:
                c.exec_driver_sql('ALTER TABLE documents ADD COLUMN title TEXT')
            if self.postgres:
                c.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS vector')
                c.exec_driver_sql('CREATE TABLE IF NOT EXISTS embeddings (doc_id VARCHAR(64), seq INTEGER, embedding vector(384) NOT NULL, PRIMARY KEY(doc_id,seq), FOREIGN KEY(doc_id,seq) REFERENCES passages(doc_id,seq) ON DELETE CASCADE)')
                c.exec_driver_sql('CREATE INDEX IF NOT EXISTS passage_similarity ON embeddings USING hnsw (embedding vector_cosine_ops)')

    def close(self):
        self.engine.dispose()

    def register(self,digest,name,size,previous=None):
        with self.engine.begin() as c:
            self._register(c,digest,name,size,previous)
        return self.get(digest)

    def _register(self,c,digest,name,size,previous=None,local_only=False):
        row = dict(id=digest,version=digest,name=name,size=size,created=datetime.now(timezone.utc).isoformat(),modified_at=time.time(),
            status='queued',reason='',rev=0,note='',summary='',tags=[],manual_tags=False,star=False,
            deleted=False,local=True,history=[],lease=0,attempts=0)
        insert = pg_insert if self.postgres else sqlite_insert
        auto=not local_only and bool(c.scalar(sa.select(settings.c.enabled).where(settings.c.name=='auto')))
        row['local']=False if self.all_materials_ai else not auto
        if self.original_summary and not row['local']:
            row['summary_state']='pending'
        new=c.scalar(insert(docs).values(**row).on_conflict_do_nothing(index_elements=['id']).returning(docs.c.id))
        if auto and new:
            c.execute(ai_queue.insert().values(id=digest,status='queued',reason='',lease=0))
        c.execute(insert(aliases).values(id=digest,name=name).on_conflict_do_nothing())
        group=digest
        if previous:
            group=c.scalar(sa.select(family.c.family).where(family.c.id==previous)) or previous
            c.execute(insert(family).values(id=previous,family=group).on_conflict_do_nothing())
        existing=c.scalar(sa.select(family.c.family).where(family.c.id==digest))
        if previous and existing and existing!=group:
            if existing!=digest or c.scalar(sa.select(sa.func.count()).select_from(family).where(family.c.family==existing))>1:
                raise Conflict()
            c.execute(family.update().where(family.c.id==digest).values(family=group))
        c.execute(insert(family).values(id=digest,family=group).on_conflict_do_nothing())
        c.execute(discarded.delete().where(discarded.c.id==digest))

    def import_exam_rows(self,rows):
        with self.engine.begin() as c:
            for row in rows:
                key=sa.and_(exam_origins.c.exam==row['exam'],exam_origins.c.material==row['material'])
                existing=c.execute(sa.select(exam_origins).where(key).with_for_update()).mappings().first()
                if existing:
                    if existing['metadata']!=row:
                        raise Conflict('기존 이전 기록과 내용이 다릅니다.')
                    continue
                self._register(c,row['digest'],row['name'],row['size'],local_only=True)
                c.execute(exam_origins.insert().values(exam=row['exam'],material=row['material'],
                          doc_id=row['digest'],metadata=row))

    def exam_origin(self,exam,material):
        with self.engine.connect() as c:
            return c.scalar(sa.select(exam_origins.c.metadata).where(exam_origins.c.exam==exam,
                                                                     exam_origins.c.material==material))

    def versions(self,key):
        self.get(key)
        with self.engine.connect() as c:
            group=c.scalar(sa.select(family.c.family).where(family.c.id==key)) or key
            selection=sa.select(docs.c.id,docs.c.version,docs.c.name,docs.c.created).where(~docs.c.deleted,sa.or_(docs.c.id==key,docs.c.id.in_(sa.select(family.c.id).where(family.c.family==group)))).order_by(docs.c.created.desc())
            return [dict(r) for r in c.execute(selection).mappings()]

    def forget(self,key,rev):
        with self.engine.begin() as c:
            row=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not row: raise KeyError(key)
            if row['rev']!=rev or not row['deleted']: raise Conflict()
            if c.scalar(sa.select(inputs.c.request_id).where(inputs.c.doc_id==key).limit(1)):
                raise Conflict('정리 요청에서 참조하는 자료입니다.')
            for table,col in [(exam_origins,exam_origins.c.doc_id),(aliases,aliases.c.id),(family,family.c.id),
                              (review_cache,review_cache.c.doc_id),
                              (corrections,corrections.c.doc_id),(extraction_versions,extraction_versions.c.doc_id),
                              (visual_pages,visual_pages.c.doc_id),
                              (parts,parts.c.doc_id),(ai_queue,ai_queue.c.id)]:
                c.execute(table.delete().where(col==key))
            if not c.execute(docs.delete().where(docs.c.id==key,docs.c.rev==rev,docs.c.deleted)).rowcount: raise Conflict()
            c.execute(discarded.insert().values(id=key))

    def garbage(self):
        with self.engine.connect() as c: return list(c.scalars(sa.select(discarded.c.id)))

    def collected(self,key):
        with self.engine.begin() as c: c.execute(discarded.delete().where(discarded.c.id==key))

    def get(self,key):
        with self.engine.connect() as c:
            row = c.execute(sa.select(*public).where(docs.c.id==key)).mappings().first()
        if row is None:
            raise KeyError(key)
        return dict(row)

    def list(self):
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(sa.select(*public).order_by(docs.c.created.desc())).mappings()]

    def category_records(self):
        columns=(docs.c.id,docs.c.name,docs.c.title,docs.c.summary,docs.c.tags,docs.c.manual_tags,docs.c.rev,docs.c.version)
        with self.engine.connect() as c:
            available=~docs.c.deleted&docs.c.status.in_(('ready','partial','attention'))
            records=[dict(r) for r in c.execute(sa.select(*columns).where(available)).mappings()]
            if self.original_summary:
                samples={}
                query=sa.select(parts.c.doc_id,parts.c.locator,parts.c.text).join(docs,docs.c.id==parts.c.doc_id)
                for key,locator,text in c.execute(query.where(available,docs.c.summary=='',parts.c.seq<3)
                                                   .order_by(parts.c.seq)):
                    samples.setdefault(key,[]).append(Passage(locator,text))
                for record in records:
                    if record['id'] in samples:
                        record['summary']=material_preview(record['name'],samples[record['id']])
            return records

    def apply_auto_categories(self,records,proposals):
        # The revision and manual flag make a concurrent user edit win.
        with self.engine.begin() as c:
            for row in records:
                tags=proposals.get(row['id'])
                if tags is None or tags==list(row.get('tags') or []):continue
                c.execute(docs.update().where(docs.c.id==row['id'],docs.c.version==row['version'],
                    docs.c.rev==row['rev'],~docs.c.manual_tags,~docs.c.deleted).values(tags=tags))

    def resolve_citation(self,ref):
        from .citation_resolution import resolve_citation
        key=ref.get('id')
        with self.engine.connect() as c:
            doc=c.execute(sa.select(docs.c.version,docs.c.deleted,docs.c.rev).where(docs.c.id==key)).mappings().first()
            if not doc or doc['deleted'] or doc['version']!=ref.get('version'):
                return {'status':'unavailable'}
            columns=(parts.c.seq,parts.c.locator,parts.c.text,parts.c.original_text)
            direct=c.execute(sa.select(*columns).where(parts.c.doc_id==key,parts.c.seq==ref.get('seq'))).mappings().first()
            if direct and direct['locator']==ref.get('locator') and direct['text']==ref.get('quote') and direct['text']:
                return resolve_citation(ref,doc,[dict(direct)],[])
            rows=[dict(p) for p in c.execute(sa.select(*columns).where(parts.c.doc_id==key)).mappings()]
            current=resolve_citation(ref,doc,rows,[])
            if current['status']!='unavailable':return current
            history=c.execute(sa.select(extraction_versions.c.passages).where(extraction_versions.c.doc_id==key)).scalars()
            return resolve_citation(ref,doc,rows,history)

    def unmeasured_pdf(self):
        query=sa.select(docs.c.id,docs.c.version).where(~docs.c.deleted,docs.c.page_count.is_(None),
            docs.c.name.iendswith('.pdf'),docs.c.status.in_(('ready','partial','attention'))).limit(1)
        with self.engine.connect() as c:
            return c.execute(query).mappings().first()

    def save_pdf_extent(self,job,count):
        # Zero records a completed but inconclusive check; the public API returns null.
        with self.engine.begin() as c:
            c.execute(docs.update().where(docs.c.id==job['id'],docs.c.version==job['version'],
                docs.c.page_count.is_(None),~docs.c.deleted).values(page_count=count or 0))

    def claim(self,now=None):
        now = time.time() if now is None else now
        pending = sa.and_(~docs.c.deleted, sa.or_(docs.c.status=='queued',
            sa.and_(docs.c.status=='working',docs.c.lease<now)))
        with self.engine.begin() as c:
            select = sa.select(docs.c.id).where(pending).order_by(docs.c.created).limit(1)
            if self.postgres:
                select = select.with_for_update(skip_locked=True)
            key = c.scalar(select)
            if key is None:
                return None
            token = uuid.uuid4().hex
            row = c.execute(docs.update().where(docs.c.id==key,pending).values(status='working',token=token,
                lease=now+600,attempts=docs.c.attempts+1).returning(docs.c.id,docs.c.version,docs.c.name,docs.c.token)).mappings().first()
            return dict(row) if row else None

    def finish(self,job,chunks,status,reason,tags=None,vectors=(),page_count=None):
        with self.engine.begin() as c:
            accepted = c.execute(docs.update().where(docs.c.id==job['id'],docs.c.token==job['token'],
                ~docs.c.deleted).values(status=status,reason=reason,token=None,lease=0,
                **({'page_count':page_count} if page_count is not None else {}))).rowcount
            if not accepted:
                return False
            if chunks:
                previous=list(c.execute(sa.select(parts).where(parts.c.doc_id==job['id']).order_by(parts.c.seq)).mappings())
                if previous:
                    c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=job['id'],
                        created=time.time(),passages=[dict(p) for p in previous],status=status,reason=reason))
                saved={(r.locator,r.ordinal):r.text for r in c.execute(
                    sa.select(corrections).where(corrections.c.doc_id==job['id']))}
                occurrences={}
                rows=[]
                for i,p in enumerate(chunks):
                    ordinal=occurrences.get(p.locator,0)
                    occurrences[p.locator]=ordinal+1
                    rows.append(dict(doc_id=job['id'],seq=i,locator=p.locator,
                                     text=saved.get((p.locator,ordinal),p.text),original_text=p.text,focus=p.focus))
                applied=c.execute(sa.select(visual_pages).where(visual_pages.c.doc_id==job['id'],
                                  visual_pages.c.state=='applied').order_by(visual_pages.c.created,visual_pages.c.id)).mappings()
                for item in applied:
                    locator=f"{item['page']}쪽 · 이미지 해석"
                    ordinal=occurrences.get(locator,0)
                    occurrences[locator]=ordinal+1
                    rows.append(dict(doc_id=job['id'],seq=len(rows),locator=locator,
                        text=saved.get((locator,ordinal),item['description']),original_text=item['description'],focus=''))
                # AI transcriptions are derived evidence and must survive re-extraction.
                ai_by_location={}
                seen_ai={}
                for old in previous:
                    ordinal=seen_ai.get(old['locator'],0);seen_ai[old['locator']]=ordinal+1
                    if old['text'].startswith('[AI 이미지 판독'):
                        ai_by_location[(old['locator'],ordinal)]=old
                occurrences_ai={}
                for row in rows:
                    ordinal=occurrences_ai.get(row['locator'],0);occurrences_ai[row['locator']]=ordinal+1
                    old=ai_by_location.get((row['locator'],ordinal))
                    if old and ('[추출된 글자가 없어' in row['text'] or '[원본 문서의 내부 그림 ' in row['text'] or row['text'] in ('[원본 페이지가 보관되어 있습니다.]','[원본 슬라이드가 보관되어 있습니다.]','[원본 이미지가 보관되어 있습니다.]')):
                        row['text']=old['text'];row['original_text']=old['original_text']
                for old in previous:
                    if re.fullmatch(r'(?:슬라이드 \d+|\d+쪽) · 그림 .+ · AI 판독',old['locator'] or ''):
                        rows.append(dict(doc_id=job['id'],seq=len(rows),locator=old['locator'],text=old['text'],original_text=old['original_text'],focus=old['focus']))
                if any(row['text'].startswith('[AI 이미지 판독') or re.fullmatch(r'(?:슬라이드 \d+|\d+쪽) · 그림 .+ · AI 판독',row['locator'] or '') for row in rows):
                    ai_reason='이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.'
                    c.execute(docs.update().where(docs.c.id==job['id']).values(status='partial',reason=' · '.join(filter(None,[reason,ai_reason]))))
                if saved:
                    old_positions={}
                    occurrences={}
                    for p in previous:
                        ordinal=occurrences.get(p['locator'],0)
                        occurrences[p['locator']]=ordinal+1
                        old_positions[(p['locator'],ordinal)]=p['original_text'] if p['original_text'] is not None else p['text']
                    new_positions={}
                    occurrences={}
                    for p in rows:
                        ordinal=occurrences.get(p['locator'],0)
                        occurrences[p['locator']]=ordinal+1
                        new_positions[(p['locator'],ordinal)]=p['original_text']
                    if any(key not in new_positions or old_positions.get(key)!=new_positions[key] for key in saved):
                        c.execute(docs.update().where(docs.c.id==job['id']).values(status='partial',
                                  reason='재판독 결과가 달라 기존 교정 본문을 유지했습니다.'))
                        if [p['locator'] for p in previous] != [p['locator'] for p in rows]:return True
                        occurrences={}
                        for row in rows:
                            ordinal=occurrences.get(row['locator'],0)
                            occurrences[row['locator']]=ordinal+1
                            identity=(row['locator'],ordinal)
                            if identity in saved:
                                row['text']=saved[identity]
                                row['original_text']=old_positions[identity]
                c.execute(parts.delete().where(parts.c.doc_id==job['id']))
                c.execute(parts.insert(),rows)
                vector_rows=[dict(doc_id=job['id'],seq=i,embedding=json.dumps(vector))
                             for i,vector in enumerate(vectors) if rows[i]['text']==chunks[i].text]
                if vector_rows:
                    c.execute(sa.text('INSERT INTO embeddings VALUES (:doc_id,:seq,CAST(:embedding AS vector))'),
                              vector_rows)
                if not self.original_summary:
                    sample=material_preview(job['name'],chunks)
                    c.execute(docs.update().where(docs.c.id==job['id'],docs.c.rev==0,docs.c.summary=='').values(summary=sample))
            if tags is not None:
                c.execute(docs.update().where(docs.c.id==job['id'],~docs.c.manual_tags).values(tags=tags))
        return True

    def edit(self,key,revision,values):
        if self.all_materials_ai and values.get('local') is True:
            raise ValueError('모든 자료에서 AI 사용이 허용되어 있습니다.')
        with self.engine.begin() as c:
            row = c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if row is None:
                raise KeyError(key)
            if row['rev']!=revision: raise Conflict()
            patch = {k:v for k,v in values.items() if k in {'title','note','tags','summary','star','local','deleted'}}
            if any(k in patch and patch[k]!=row[k] for k in ('local','deleted')):
                patch['policy_revision']=row['policy_revision']+1
            if 'tags' in patch: patch['manual_tags']=True
            if any(k in patch for k in ('title','note','tags','summary')):
                patch['history']=(row['history']+[dict(title=row['title'],note=row['note'],summary=row['summary'],tags=row['tags'],manual_tags=row['manual_tags'])])[-30:]
                patch['modified_at']=time.time()
            if values.get('undo') and row['history']:
                patch.update(row['history'][-1],history=row['history'][:-1])
                patch['modified_at']=time.time()
            if 'summary' in patch:
                patch.update(summary_state='manual',summary_token=None,summary_until=None)
            elif values.get('local') is False and self.original_summary and row['summary_state'] is None and not row['summary']:
                patch['summary_state']='pending'
            if patch.get('deleted') and row['status']=='working':
                patch.update(status='queued',token=None,lease=0)
            if values.get('retry'): patch.update(status='queued',reason='',token=None,lease=0,attempts=0)
            changed = c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(**patch,rev=revision+1)).rowcount
            if not changed: raise Conflict()
            return dict(c.execute(sa.select(*public).where(docs.c.id==key)).mappings().one())

    def excerpts(self,key,start=0,limit=80):
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(sa.select(parts).where(parts.c.doc_id==key,parts.c.seq>=start).order_by(parts.c.seq).limit(limit)).mappings()]

    def seed_original_summaries(self):
        # Star and other non-content changes can increment the revision of a legacy excerpt.
        with self.engine.begin() as c:
            candidates=docs.c.summary_state.is_(None)&~docs.c.deleted&~docs.c.local
            rows=c.execute(sa.select(docs.c.id,docs.c.name,docs.c.summary,docs.c.rev,docs.c.history)
                           .where(candidates,docs.c.status.in_(('ready','partial')))).mappings().all()
            for row in rows:
                if row['history'] or (row['rev']!=0 and not row['summary']):
                    continue
                values=c.execute(sa.select(parts.c.locator,parts.c.text).where(parts.c.doc_id==row['id'])
                                 .order_by(parts.c.seq).limit(460))
                excerpts=[Passage(locator,text) for locator,text in values]
                current=material_preview(row['name'],excerpts)
                earlier=' '.join(p.text.strip() for p in excerpts[:3])[:460]
                if (row['summary'] or '') in ('',current,earlier):
                    c.execute(docs.update().where(docs.c.id==row['id'],docs.c.rev==row['rev'],candidates)
                              .values(summary_state='pending'))

    def claim_original_summary(self):
        now=time.time()
        with self.engine.begin() as c:
            c.execute(docs.update().where(docs.c.summary_state=='analyzing',docs.c.summary_until<=now)
                      .values(summary_state='stopped',summary_token=None,summary_until=None))
            eligible=(docs.c.summary_state=='pending')|((docs.c.summary_state=='working')&(docs.c.summary_until<=now))
            select=sa.select(docs.c.id,docs.c.rev).where(eligible,~docs.c.local,~docs.c.deleted,
                docs.c.status.in_(('ready','partial'))).order_by(docs.c.created,docs.c.id).limit(1)
            if self.postgres:
                select=select.with_for_update(skip_locked=True)
            row=c.execute(select).mappings().first()
            if not row:
                return None
            token=uuid.uuid4().hex
            changed=c.execute(docs.update().where(docs.c.id==row['id'],docs.c.rev==row['rev'],eligible)
                .values(summary_state='working',summary_token=token,summary_until=now+600,summary_completed=None,summary_total=None)).rowcount
            return dict(id=row['id'],rev=row['rev'],token=token) if changed else None

    def has_original_summary_work(self):
        with self.engine.connect() as c:
            return c.scalar(sa.select(sa.literal(True)).select_from(docs).where(
                docs.c.summary_state.in_(('pending','working')),~docs.c.local,~docs.c.deleted,
                docs.c.status.in_(('ready','partial'))).limit(1)) is True

    def _original_summary_owner(self,job,now):
        return (docs.c.id==job['id'])&(docs.c.rev==job['rev'])&(docs.c.summary_token==job['token'])&(
            docs.c.summary_until>now)&docs.c.summary_state.in_(('working','analyzing'))&~docs.c.local&~docs.c.deleted

    def authorize_original_summary(self,job):
        now=time.time()
        with self.engine.begin() as c:
            changed=c.execute(docs.update().where(self._original_summary_owner(job,now))
                .values(summary_state='analyzing',summary_until=now+600)).rowcount
            if not changed:
                raise Conflict()

    def progress_original_summary(self,job,completed,total):
        with self.engine.begin() as c:
            changed=c.execute(docs.update().where(self._original_summary_owner(job,time.time()))
                .values(summary_completed=completed,summary_total=total)).rowcount
            if not changed:raise Conflict()

    def finish_original_summary(self,job,summary):
        now=time.time()
        with self.engine.begin() as c:
            changed=c.execute(docs.update().where(self._original_summary_owner(job,now),docs.c.summary_state=='analyzing')
                .values(summary=summary,summary_state='done',summary_token=None,summary_until=None,
                        modified_at=now,rev=docs.c.rev+1)).rowcount
            if not changed:
                raise Conflict()

    def stop_original_summary(self,job,requeue_before_send=False):
        next_state=(sa.case((docs.c.summary_state=='working','pending'),else_='stopped')
                    if requeue_before_send else 'stopped')
        with self.engine.begin() as c:
            c.execute(docs.update().where(docs.c.id==job['id'],docs.c.summary_token==job['token'])
                .values(summary_state=next_state,summary_token=None,summary_until=None))

    def visual_pages(self,key):
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(sa.select(visual_pages).where(visual_pages.c.doc_id==key)
                    .order_by(visual_pages.c.created.desc())).mappings()]

    def uncertain_pdf_pages(self):
        with self.engine.connect() as c:
            rows=c.execute(sa.select(docs.c.id,docs.c.reason).where(
                ~docs.c.deleted,~docs.c.local,docs.c.status=='partial',docs.c.name.iendswith('.pdf'))).all()
            return [(row.id,int(page)) for row in rows
                    for page in re.findall(r'(\d+)쪽 글자 인식 확인 필요',row.reason or '')]

    def begin_auto_recovery(self,key,page):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted'] or doc['local']:raise PermissionError()
            warning=f'{page}쪽 글자 인식 확인 필요'
            if warning not in (doc['reason'] or '').split(' · '):raise Conflict()
            if c.scalar(sa.select(sa.func.count()).select_from(corrections).where(
                corrections.c.doc_id==key,corrections.c.locator==f'{page}쪽')):
                return None
            existing=c.execute(sa.select(visual_pages.c.state).where(
                visual_pages.c.doc_id==key,visual_pages.c.page==page,
                visual_pages.c.state.in_(['auto_preparing','auto_dispatched','auto_unknown','auto_applied']))
                ).first()
            if existing:return None
            request_id=str(uuid.uuid4())
            c.execute(visual_pages.insert().values(id=request_id,doc_id=key,page=page,revision=doc['rev'],
                policy_revision=doc['policy_revision'],state='auto_preparing',created=time.time(),ocr='',description=''))
            return dict(id=request_id,revision=doc['rev'],version=doc['version'])

    def authorize_auto_recovery(self,key,request_id):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id).with_for_update()).mappings().one()
            if doc['deleted'] or doc['local'] or doc['policy_revision']!=row['policy_revision']:raise PermissionError()
            if doc['rev']!=row['revision'] or row['state']!='auto_preparing':raise Conflict()
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id).values(state='auto_dispatched',authorized_at=time.time()))

    def finish_auto_recovery(self,key,request_id,text):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id).with_for_update()).mappings().one()
            if doc['deleted'] or doc['local'] or doc['policy_revision']!=row['policy_revision'] or doc['rev']!=row['revision'] or row['state']!='auto_dispatched':raise Conflict()
            locator=f"{row['page']}쪽"
            old=list(c.execute(sa.select(parts).where(parts.c.doc_id==key,parts.c.locator==locator).order_by(parts.c.seq)).mappings())
            if len(old)!=1 or len(text)>6000 or not text.strip():raise ValueError('자동 판독 결과를 확인할 수 없습니다.')
            if c.scalar(sa.select(sa.func.count()).select_from(corrections).where(corrections.c.doc_id==key,corrections.c.locator==locator)):raise Conflict()
            previous=[dict(p) for p in c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings()]
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),passages=previous,status=doc['status'],reason=doc['reason']))
            c.execute(parts.update().where(parts.c.doc_id==key,parts.c.seq==old[0]['seq']).values(text=text,original_text=text))
            if self.postgres:c.execute(sa.text('DELETE FROM embeddings WHERE doc_id=:id AND seq=:seq'),dict(id=key,seq=old[0]['seq']))
            remaining=[x for x in (doc['reason'] or '').split(' · ') if x and x!=f"{row['page']}쪽 글자 인식 확인 필요"]
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==doc['rev']).values(
                status='partial' if remaining else 'ready',reason=' · '.join(remaining),rev=doc['rev']+1,modified_at=time.time()))
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id).values(state='auto_applied',ocr=text))
            return dict(id=request_id,state='applied',rev=doc['rev']+1)

    def stop_auto_recovery(self,request_id):
        with self.engine.begin() as c:
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id,
                visual_pages.c.state.in_(['auto_preparing','auto_dispatched'])).values(
                state=sa.case((visual_pages.c.state=='auto_dispatched','auto_unknown'),else_='auto_failed')))

    def begin_visual_page(self,key,page,request_id):
        with self.engine.begin() as c:
            row=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not row or row['deleted']:raise KeyError(key)
            if row['local']:raise PermissionError()
            if not row['name'].lower().endswith('.pdf') or page<1 or not row['page_count'] or page>row['page_count']:
                raise ValueError('PDF 쪽을 확인하세요.')
            existing=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id)).mappings().first()
            if existing:
                if existing['doc_id']!=key or existing['page']!=page:raise Conflict()
                return dict(existing),False
            record=dict(id=request_id,doc_id=key,page=page,revision=row['rev'],
                        policy_revision=row['policy_revision'],state='preparing',created=time.time(),
                        ocr='',description='')
            c.execute(visual_pages.insert().values(**record))
            return record,True

    def authorize_visual_page(self,key,request_id):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id,
                          visual_pages.c.doc_id==key).with_for_update()).mappings().one()
            if row['state']!='preparing':raise Conflict()
            if doc['deleted'] or doc['local'] or doc['policy_revision']!=row['policy_revision']:raise PermissionError()
            if doc['rev']!=row['revision']:raise Conflict()
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id)
                      .values(state='dispatched',authorized_at=time.time()))

    def finish_visual_page(self,key,request_id,ocr,description):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id,
                          visual_pages.c.doc_id==key).with_for_update()).mappings().one()
            if row['state']!='dispatched':raise Conflict()
            state='proposed'
            if doc['deleted'] or doc['local'] or doc['policy_revision']!=row['policy_revision'] or doc['rev']!=row['revision']:
                state='discarded'
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id).values(
                state=state,ocr=ocr,description=description))
            return dict(row,state=state,ocr=ocr,description=description)

    def stop_visual_page(self,key,request_id):
        with self.engine.begin() as c:
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id,
                          visual_pages.c.doc_id==key).with_for_update()).mappings().one()
            state='unknown' if row['state']=='dispatched' else 'failed'
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id).values(state=state))
            return dict(row,state=state)

    def apply_visual_page(self,key,request_id,revision):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            row=c.execute(sa.select(visual_pages).where(visual_pages.c.id==request_id,
                          visual_pages.c.doc_id==key).with_for_update()).mappings().one()
            if (doc['deleted'] or doc['local'] or doc['rev']!=revision or
                doc['rev']!=row['revision'] or doc['policy_revision']!=row['policy_revision'] or row['state']!='proposed'):
                raise Conflict()
            seq=c.scalar(sa.select(sa.func.coalesce(sa.func.max(parts.c.seq),-1)+1).where(parts.c.doc_id==key))
            c.execute(parts.insert().values(doc_id=key,seq=seq,locator=f"{row['page']}쪽 · 이미지 해석",
                                            text=row['description'],original_text=row['description'],focus=''))
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(rev=revision+1,modified_at=time.time()))
            c.execute(visual_pages.update().where(visual_pages.c.id==request_id).values(state='applied'))
            return dict(id=request_id,state='applied',rev=revision+1)

    def correct_passage(self,key,revision,seq,text):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted']: raise KeyError(key)
            if doc['rev']!=revision or doc['status'] in ('queued','working'): raise Conflict()
            row=c.execute(sa.select(parts).where(parts.c.doc_id==key,parts.c.seq==seq)).mappings().first()
            if not row: raise KeyError(seq)
            original=row['original_text'] if row['original_text'] is not None else row['text']
            ordinal=c.scalar(sa.select(sa.func.count()).select_from(parts).where(
                parts.c.doc_id==key,parts.c.locator==row['locator'],parts.c.seq<seq))
            previous=list(c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings())
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),
                passages=[dict(p) for p in previous],status=doc['status'],reason=doc['reason']))
            values=dict(doc_id=key,locator=row['locator'],ordinal=ordinal,text=text)
            statement=(pg_insert if self.postgres else sqlite_insert)(corrections).values(**values)
            c.execute(statement.on_conflict_do_update(index_elements=['doc_id','locator','ordinal'],set_={'text':text}))
            c.execute(parts.update().where(parts.c.doc_id==key,parts.c.seq==seq).values(text=text,original_text=original))
            if self.postgres:
                c.execute(sa.text('DELETE FROM embeddings WHERE doc_id=:id AND seq=:seq'),dict(id=key,seq=seq))
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(rev=revision+1,modified_at=time.time()))
            return dict(seq=seq,locator=row['locator'],text=text,original_text=original,rev=revision+1)

    def correct_passages(self,key,revision,changes):
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted']:raise KeyError(key)
            if doc['rev']!=revision or doc['status'] in ('queued','working'):raise Conflict()
            previous=list(c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings())
            by_seq={row['seq']:row for row in previous}
            if any(x['seq'] not in by_seq for x in changes):raise KeyError(key)
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),
                passages=[dict(p) for p in previous],status=doc['status'],reason=doc['reason']))
            seen={};ordinals={}
            for row in previous:
                ordinals[row['seq']]=seen.get(row['locator'],0)
                seen[row['locator']]=ordinals[row['seq']]+1
            for change in changes:
                seq,text=change['seq'],change['text'];row=by_seq[seq]
                original=row['original_text'] if row['original_text'] is not None else row['text']
                values=dict(doc_id=key,locator=row['locator'],ordinal=ordinals[seq],text=text)
                stmt=(pg_insert if self.postgres else sqlite_insert)(corrections).values(**values)
                c.execute(stmt.on_conflict_do_update(index_elements=['doc_id','locator','ordinal'],set_={'text':text}))
                c.execute(parts.update().where(parts.c.doc_id==key,parts.c.seq==seq).values(text=text,original_text=original))
                if self.postgres:c.execute(sa.text('DELETE FROM embeddings WHERE doc_id=:id AND seq=:seq'),dict(id=key,seq=seq))
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(rev=revision+1,modified_at=time.time()))
            return dict(rev=revision+1,updated=len(changes))

    def recovery_snapshot(self,key):
        with self.engine.connect() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key)).mappings().first()
            if not doc or doc['deleted']:raise KeyError(key)
            rows=[dict(r) for r in c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings()]
            saved={(r.locator,r.ordinal) for r in c.execute(sa.select(corrections.c.locator,corrections.c.ordinal).where(corrections.c.doc_id==key))}
            return dict(rev=doc['rev'],version=doc['version'],status=doc['status'],reason=doc['reason'],passages=rows,corrections=saved)

    def apply_extraction_recovery(self,key,revision,changes,clear_partial=False,partial_reason=None):
        if not changes:return dict(updated=0,rev=revision)
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted']:raise KeyError(key)
            if doc['rev']!=revision or doc['status'] in ('queued','working'):raise Conflict()
            previous=[dict(r) for r in c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings()]
            by_seq={r['seq']:r for r in previous}
            if len({x['seq'] for x in changes})!=len(changes):raise Conflict()
            for change in changes:
                row=by_seq.get(change['seq'])
                if not row or row['locator']!=change['locator'] or row['text']!=change['expected_text'] or row['original_text']!=change['expected_original']:raise Conflict()
                existing=c.execute(sa.select(corrections.c.text).where(corrections.c.doc_id==key,corrections.c.locator==change['locator'],corrections.c.ordinal==change['ordinal'])).scalar_one_or_none()
                if change['noop_correction']:
                    original=row['original_text'] if row['original_text'] is not None else row['text']
                    if existing!=row['text'] or row['text']!=original:raise Conflict()
                elif existing is not None:raise Conflict()
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),passages=previous,status=doc['status'],reason=doc['reason']))
            for change in changes:
                c.execute(parts.update().where(parts.c.doc_id==key,parts.c.seq==change['seq']).values(text=change['text'],original_text=change['text']))
                if change['noop_correction']:
                    c.execute(corrections.update().where(corrections.c.doc_id==key,corrections.c.locator==change['locator'],corrections.c.ordinal==change['ordinal']).values(text=change['text']))
                if self.postgres:c.execute(sa.text('DELETE FROM embeddings WHERE doc_id=:id AND seq=:seq'),dict(id=key,seq=change['seq']))
            old_sample=' '.join(r['text'].strip() for r in previous[:3])[:460]
            replacement={r['seq']:r['text'] for r in changes}
            new_sample=' '.join(replacement.get(r['seq'],r['text']).strip() for r in previous[:3])[:460]
            patch=dict(rev=revision+1,modified_at=time.time())
            if doc['summary']==old_sample:patch['summary']=new_sample
            if clear_partial and doc['status']=='partial' and doc['reason']=='재판독 결과가 달라 기존 교정 본문을 유지했습니다.':patch.update(status='ready',reason='')
            if partial_reason:
                reasons=[r for r in (doc['reason'],partial_reason) if r]
                patch.update(status='partial',reason=' · '.join(dict.fromkeys(reasons)))
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(**patch))
            return dict(updated=len(changes),rev=revision+1)

    def append_image_transcriptions(self,key,revision,entries):
        if any(not x.get('locator') or not x.get('text') or len(x['text'])>6000 for x in entries):raise ValueError('이미지 판독 결과를 확인하세요.')
        if len({x['locator'] for x in entries})!=len(entries):raise ValueError('중복된 이미지 위치입니다.')
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted']:raise KeyError(key)
            if doc['rev']!=revision or doc['status'] in ('queued','working'):raise Conflict()
            previous=[dict(r) for r in c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings()]
            existing={r['locator'] for r in previous}
            additions=[x for x in entries if x['locator'] not in existing]
            if not additions:return dict(updated=0,rev=revision)
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),passages=previous,status=doc['status'],reason=doc['reason']))
            start=max((p['seq'] for p in previous),default=-1)+1
            c.execute(parts.insert(),[dict(doc_id=key,seq=start+i,locator=x['locator'],text=x['text'],original_text=x['text'],focus='') for i,x in enumerate(additions)])
            reason='이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.'
            reasons=[r for r in (doc['reason'],reason) if r]
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(rev=revision+1,modified_at=time.time(),status='partial',reason=' · '.join(dict.fromkeys(reasons))))
            return dict(updated=len(additions),rev=revision+1)

    def remove_capture_transcriptions(self,key,revision):
        """Remove generated capture OCR, retaining edits, cited passages and snapshots."""
        with self.engine.begin() as c:
            doc=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().first()
            if not doc or doc['deleted']:raise KeyError(key)
            if doc['rev']!=revision or doc['status'] in ('queued','working'):raise Conflict()
            active=c.scalar(sa.select(sa.func.count()).select_from(inputs.join(requests,inputs.c.request_id==requests.c.id)).where(inputs.c.doc_id==key,requests.c.state.not_in(('completed','cancelled','cancelled_after_dispatch','failed','discarded'))))
            if active:raise Conflict('자료를 사용하는 정리 요청이 있습니다.')
            previous=[dict(r) for r in c.execute(sa.select(parts).where(parts.c.doc_id==key).order_by(parts.c.seq)).mappings()]
            corrected={(r.locator,r.ordinal) for r in c.execute(sa.select(corrections.c.locator,corrections.c.ordinal).where(corrections.c.doc_id==key))}
            cited=set()
            def collect(obj):
                if isinstance(obj,dict):
                    if obj.get('id')==key and type(obj.get('seq')) is int:cited.add(obj['seq'])
                    for value in obj.values():collect(value)
                elif isinstance(obj,list):
                    for value in obj:collect(value)
            for report in c.execute(sa.select(reports.c.document)).scalars():collect(report)
            ordinals={};seen={};groups={}
            for row in previous:
                loc=row['locator'];ordinal=seen.get(loc,0);seen[loc]=ordinal+1;ordinals[row['seq']]=ordinal
                groups.setdefault(loc,[]).append(row)
            remove=[];replace={}
            for locator,group in groups.items():
                if any((locator,ordinals[p['seq']]) in corrected or p['seq'] in cited for p in group):continue
                first=group[0]['text'] or ''
                generated=first.startswith(('[이미지에서 인식한 글자 · 원문 확인 필요]','[AI 이미지 판독','[OCR 이미지 판독'))
                if not generated:continue
                if re.fullmatch(r'(?:슬라이드 \d+|\d+쪽) · 그림 .+ · (?:이미지 글자|AI 판독)',locator or '') or re.fullmatch(r'이미지 글자 · 내부 그림 \d+',locator or ''):
                    remove.extend(p['seq'] for p in group)
                elif re.fullmatch(r'슬라이드 \d+ · 시각 자료',locator or ''):
                    replace[group[0]['seq']]='[원본 슬라이드가 보관되어 있습니다.]'
                elif re.fullmatch(r'내부 그림 \d+',locator or ''):
                    number=locator.split()[-1];replace[group[0]['seq']]=f'[원본 문서의 내부 그림 {number}입니다. 그림과 주변 내용을 함께 확인하세요.]'
            if not remove and not replace:return dict(removed=0,rev=revision)
            c.execute(extraction_versions.insert().values(id=uuid.uuid4().hex,doc_id=key,created=time.time(),passages=previous,status=doc['status'],reason=doc['reason']))
            changed=remove+list(replace)
            if remove:c.execute(parts.delete().where(parts.c.doc_id==key,parts.c.seq.in_(remove)))
            for seq,text in replace.items():c.execute(parts.update().where(parts.c.doc_id==key,parts.c.seq==seq).values(text=text,original_text=text))
            if self.postgres:
                for seq in changed:c.execute(sa.text('DELETE FROM embeddings WHERE doc_id=:id AND seq=:seq'),dict(id=key,seq=seq))
            old_sample=' '.join(p['text'].strip() for p in previous[:3])[:460]
            remaining=[dict(p,text=replace.get(p['seq'],p['text'])) for p in previous if p['seq'] not in remove]
            new_sample=' '.join(p['text'].strip() for p in remaining[:3])[:460]
            patch=dict(rev=revision+1,modified_at=time.time())
            if doc['summary']==old_sample:patch['summary']=new_sample
            if doc['status']=='partial' and doc['reason']=='이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.' and not any(p['text'].startswith(('[AI 이미지 판독','[OCR 이미지 판독','[이미지에서 인식한 글자')) for p in remaining):patch.update(status='ready',reason='')
            c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(**patch))
            return dict(removed=len(changed),rev=revision+1)

    def configure_auto(self,enabled):
        insert=pg_insert if self.postgres else sqlite_insert
        with self.engine.begin() as c:
            c.execute(insert(settings).values(name='auto',enabled=enabled).on_conflict_do_update(index_elements=['name'],set_={'enabled':enabled}))

    def auto_status(self):
        with self.engine.connect() as c:
            enabled=bool(c.scalar(sa.select(settings.c.enabled).where(settings.c.name=='auto')))
            counts=dict(c.execute(sa.select(ai_queue.c.status,sa.func.count()).select_from(ai_queue.join(docs,docs.c.id==ai_queue.c.id)).where(~docs.c.deleted,~docs.c.local).group_by(ai_queue.c.status)).all())
            return {'enabled':enabled,'jobs':counts}

    def resume_ai(self):
        with self.engine.begin() as c:
            c.execute(ai_queue.update().where(ai_queue.c.status=='held').values(status='queued',reason='',lease=0))

    def next_ai(self):
        now=time.time()
        with self.engine.begin() as c:
            if not c.scalar(sa.select(settings.c.enabled).where(settings.c.name=='auto')):return None
            eligible=sa.or_(ai_queue.c.status=='queued',sa.and_(ai_queue.c.status=='working',ai_queue.c.lease<now))
            select=sa.select(ai_queue.c.id).join(docs,docs.c.id==ai_queue.c.id).where(eligible,docs.c.status.in_(['ready','partial']),~docs.c.local,~docs.c.deleted).limit(1)
            if self.postgres:select=select.with_for_update(skip_locked=True,of=ai_queue)
            key=c.scalar(select)
            if not key:return None
            token=uuid.uuid4().hex
            changed=c.execute(ai_queue.update().where(ai_queue.c.id==key,eligible).values(status='working',lease=now+600,token=token)).rowcount
            return dict(id=key,token=token) if changed else None

    def close_ai(self,job,status,reason):
        with self.engine.begin() as c:
            c.execute(ai_queue.update().where(ai_queue.c.id==job['id'],ai_queue.c.token==job['token']).values(status=status,reason=reason,token=None,lease=0))

    def apply_analysis(self,key,revision,summary,tags,job=None):
        with self.engine.begin() as c:
            row=c.execute(sa.select(docs).where(docs.c.id==key).with_for_update()).mappings().one()
            if row['local'] or row['deleted'] or row['rev']!=revision:
                raise Conflict()
            if job:
                if row['rev'] or not c.scalar(sa.select(settings.c.enabled).where(settings.c.name=='auto')):raise Conflict()
                closed=c.execute(ai_queue.update().where(ai_queue.c.id==key,ai_queue.c.token==job['token']).values(status='done',reason='',token=None,lease=0)).rowcount
                if not closed:raise Conflict()
            old={k:row[k] for k in ('note','summary','tags','manual_tags')}
            values=dict(summary=summary,rev=revision+1,history=(row['history']+[old])[-30:],modified_at=time.time())
            if not row['manual_tags']: values['tags']=tags
            count=c.execute(docs.update().where(docs.c.id==key,docs.c.rev==revision).values(**values)).rowcount
            if not count: raise Conflict()
        return self.get(key)

    def by_month(self, month):
        with self.engine.connect() as c:
            if month.field in ('저장','수집'):
                query = sa.select(docs.c.id, docs.c.version, docs.c.created, docs.c.name).where(~docs.c.deleted).order_by(docs.c.created.desc())
                hits = []
                for row in c.execute(query).mappings():
                    saved = datetime.fromisoformat(row['created']).astimezone(timezone(timedelta(hours=9)))
                    if month.matches(saved.year, saved.month):
                        hits.append(dict(doc_id=row['id'], version=row['version'], seq=None, locator='저장일', text=saved.date().isoformat()+' · '+row['name'], score=0))
                return hits
            labels = ('발행','발간') if month.field in ('발행','발간') else (month.field,)
            query = sa.select(parts, docs.c.version).join(docs).where(~docs.c.deleted, sa.or_(*(parts.c.text.contains(label) for label in labels))).order_by(docs.c.created.desc(), parts.c.seq)
            found = {}
            for row in c.execute(query).mappings():
                if any(month.matches(y,m) for y,m in labeled_months(row['text'],month.field)):
                    found.setdefault(row['doc_id'],dict(row,score=0))
            return list(found.values())

    def search(self,query,limit=100,scope=None):
        visible = ~docs.c.deleted if scope is None else sa.and_(~docs.c.deleted,docs.c.id.in_(scope))
        terms=query_terms(query)
        if not terms: return []
        def matches(col):
            return [col.icontains(t,autoescape=True) for t in terms]
        score = sum(sa.case((cond,1),else_=0) for cond in matches(parts.c.text))+sum(sa.case((cond,3),else_=0) for cond in matches(parts.c.focus))
        if any(word in query for word in ('얼마','금액','가격','비용')):
            money_column = sa.or_(*(parts.c.focus.startswith(h) for h in ('인쇄비 ','금액 ','가격 ','공급가액 ','합계 ','단가 ')))
            score = score + sa.case((sa.and_(score>0,money_column),2),else_=0)
        with self.engine.connect() as c:
            best=sa.func.row_number().over(partition_by=parts.c.doc_id,order_by=(score.desc(),parts.c.seq)).label('rank')
            candidates=sa.select(parts,docs.c.version,docs.c.created,score.label('score'),best).join(docs).where(visible,score>0).subquery()
            hits=c.execute(sa.select(candidates).where(candidates.c.rank==1).order_by(candidates.c.score.desc(),candidates.c.created.desc()).limit(limit)).mappings()
            found={}
            for r in hits:
                found.setdefault(r['doc_id'],dict(r))
            meta=sa.or_(*matches(docs.c.title),*matches(docs.c.name),*matches(docs.c.note),*matches(docs.c.summary),*matches(sa.cast(docs.c.tags,sa.Text)))
            meta=sa.or_(meta,docs.c.id.in_(sa.select(aliases.c.id).where(sa.or_(*matches(aliases.c.name)))))
            for r in c.execute(sa.select(docs.c.id,docs.c.name,docs.c.version).where(visible,meta).order_by(docs.c.created.desc()).limit(limit)).mappings():
                found.setdefault(r['id'],dict(doc_id=r['id'],version=r['version'],seq=None,locator='문서 정보',text=r['name'],score=0))
        return list(found.values())[:limit]

    def search_literal(self,query):
        query=query.strip()
        if not query or '\x00' in query:return []
        display_title=sa.func.coalesce(sa.func.nullif(docs.c.title,''),docs.c.name)
        with self.engine.connect() as c:
            order=dict(partition_by=parts.c.doc_id,order_by=parts.c.seq)
            ordered=sa.select(parts.c.doc_id,parts.c.seq,parts.c.locator,parts.c.text,docs.c.version,docs.c.created,
                sa.func.lead(parts.c.text).over(**order).label('next_text'),
                sa.func.lead(parts.c.locator).over(**order).label('next_locator')).join(docs).where(~docs.c.deleted).subquery()
            synthetic=sa.or_(ordered.c.text.startswith('[원본 문서의 내부 그림 '),
                ordered.c.text.startswith('[추출된 글자가 없어 원본 페이지 이미지를 확인해야 합니다.]'),
                ordered.c.text.startswith('[추출된 글자가 없어 원본 이미지를 확인해야 합니다.]'),
                ordered.c.text.startswith('[추출된 글자가 없어 원본 슬라이드 이미지를 확인해야 합니다.]'),
                ordered.c.text.in_(['[원본 페이지가 보관되어 있습니다.]','[원본 슬라이드가 보관되어 있습니다.]','[원본 이미지가 보관되어 있습니다.]']))
            text_match=sa.or_(ordered.c.text.icontains(query,autoescape=True),
                sa.and_(ordered.c.locator==ordered.c.next_locator,
                        (ordered.c.text+sa.func.coalesce(ordered.c.next_text,'')).icontains(query,autoescape=True)))
            rank=sa.func.row_number().over(partition_by=ordered.c.doc_id,order_by=ordered.c.seq).label('rank')
            candidates=sa.select(ordered.c.doc_id,ordered.c.seq,ordered.c.locator,ordered.c.text,ordered.c.version,ordered.c.created,rank).where(text_match,~synthetic).subquery()
            hits=c.execute(sa.select(candidates).where(candidates.c.rank==1).order_by(candidates.c.created.desc())).mappings()
            found={r['doc_id']:dict(r) for r in hits}
            titles=c.execute(sa.select(docs.c.id,docs.c.version,display_title.label('title')).where(~docs.c.deleted,display_title.icontains(query,autoescape=True)).order_by(docs.c.created.desc())).mappings()
            for row in titles:found.setdefault(row['id'],dict(doc_id=row['id'],version=row['version'],seq=None,locator='제목',text=row['title'],score=0))
            return list(found.values())

    def nearest(self,vector,scope=None):
        sql=sa.text('''SELECT p.doc_id,p.seq,p.locator,p.text,d.version,
                       1-(e.embedding <=> CAST(:v AS vector)) AS score
                       FROM embeddings e JOIN passages p USING(doc_id,seq)
                       JOIN documents d ON d.id=p.doc_id WHERE NOT d.deleted
                       ORDER BY e.embedding <=> CAST(:v AS vector) LIMIT 120''')
        parameters={'v':json.dumps(vector)}
        if scope is not None:
            sql=sa.text(sql.text.replace('WHERE NOT d.deleted','WHERE NOT d.deleted AND d.id = ANY(:scope)'))
            parameters['scope']=scope
        with self.engine.connect() as c:
            found={}
            for row in c.execute(sql,parameters).mappings():
                if row['score']>=0.49:
                    found.setdefault(row['doc_id'],dict(row))
        return list(found.values())


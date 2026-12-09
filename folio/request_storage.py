import time
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .adapters import docs, parts, requests, inputs, frozen_parts, reports, dispatches, report_steps, report_retries, review_cache
from .domain import Conflict
from . import report_variants


class RequestStore:
    lease_seconds = 90

    @staticmethod
    def base_variant_id(key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL,'folio:report-variant:'+key))

    def __init__(self, engine):
        self.engine = engine
        self.insert = pg_insert if engine.dialect.name == 'postgresql' else sqlite_insert

    @staticmethod
    def receipt(row):
        return dict(request_id=row['id'], status=row['state'],failure_code=row['failure_code'],
                    **{'instruction_text':'',**{k:v for k,v in row['input'].items() if k!='format_context'}})

    def capture(self, request_id, data):
        keys = data['sources'] + data['instructions']
        with self.engine.begin() as c:
            inserted = c.scalar(self.insert(requests).values(id=request_id, input=data, created=time.time(),
                state='awaiting_subscription').on_conflict_do_nothing().returning(requests.c.id))
            row = c.execute(sa.select(requests).where(requests.c.id == request_id).with_for_update()).mappings().one()
            if not inserted:
                stored={k:v for k,v in row['input'].items() if k!='format_context'}
                if dict({'target':None,'base':None,'instruction_text':''},**stored) != data or row['state'] in ('cancelled','cancelled_after_dispatch'):
                    raise Conflict()
                return self.receipt(row)
            # Same lock order for overlapping requests, edits, worker completion and purge.
            locked = c.execute(sa.select(docs).where(docs.c.id.in_(keys)).order_by(docs.c.id)
                               .with_for_update()).mappings()
            by_id = {doc['id']:doc for doc in locked}
            if data.get('target'):
                target=self._report(c,data['target'],data['base'])
                if target['document']['trash']:
                    raise Conflict()
                if data.get('report_format'):
                    data=dict(data,format_context=target['document']['text'])
                    c.execute(requests.update().where(requests.c.id==request_id).values(input=data))
                c.execute(reports.update().where(reports.c.id==target['id']).values(latest_request=request_id))
            for index, key in enumerate(keys):
                doc = by_id[key]
                ai_review_only=(doc['status']=='partial' and doc['reason']=='이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.')
                if doc['deleted'] or (doc['status']!='ready' and not ai_review_only):
                    raise ValueError('자료실에서 판독 상태와 휴지통을 확인하세요.')
                if doc['local']:
                    raise PermissionError()
                info = {field:doc[field] for field in ('version','rev','name','title','summary','note')}
                info['role'] = 'source' if index < len(data['sources']) else 'instruction'
                c.execute(inputs.insert().values(request_id=request_id, ordinal=index, doc_id=key, metadata=info))
                source = sa.select(sa.literal(request_id),parts.c.doc_id,parts.c.seq,parts.c.locator,
                                   parts.c.text).where(parts.c.doc_id == key)
                result = c.execute(frozen_parts.insert().from_select(['request_id','doc_id','seq','locator','text'],source))
                if result.rowcount == 0:
                    raise ValueError('추출한 본문이 없습니다.')
            return self.receipt(row)

    def list(self):
        with self.engine.connect() as c:
            completed=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed').scalar_subquery()
            reviewed=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.ordinal<requests.c.review_total).scalar_subquery()
            reused=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.prompt_version=='cached-review').scalar_subquery()
            saved_size=sa.select(sa.func.coalesce(sa.func.sum(sa.func.length(sa.cast(report_steps.c.result,sa.Text))),0)).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.ordinal<requests.c.review_total).scalar_subquery()
            reduced_size=sa.select(sa.func.coalesce(sa.func.sum(sa.func.length(sa.cast(report_steps.c.result,sa.Text))),0)).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.ordinal>=requests.c.review_total).scalar_subquery()
            reduction_count=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.ordinal>=requests.c.review_total).scalar_subquery()
            retried=sa.exists(sa.select(report_retries.c.parent).where(report_retries.c.parent==requests.c.id))
            rows = c.execute(sa.select(requests,completed.label('completed_steps'),reviewed.label('reviewed_steps'),reused.label('reused_reviews'),retried.label('retried'),saved_size.label('saved_size'),reduced_size.label('reduced_size'),reduction_count.label('reduction_count')).where(requests.c.state!='cancelled',requests.c.history_hidden.is_(False))
                             .order_by(requests.c.created.desc())).mappings()
            return [dict(self.receipt(row),completed_steps=row['completed_steps'],reused_reviews=row['reused_reviews'],progress=self.progress(row),
                         can_retry_final=bool(row['state']=='held' and row['review_total'] and row['reviewed_steps']==row['review_total'] and not row['retried'] and (row['saved_size']<=80000 or (row['reduction_count']>0 and row['reduced_size']<=105000)))) for row in rows]

    @staticmethod
    def progress(row):
        total=row['review_total']
        if row['state']=='completed':return {'phase':'completed'}
        if row['state'] not in ('queued','preparing','dispatched'):
            return {'phase':'stopped','completed':row['reviewed_steps'],'total':total} if total is not None else {'phase':'stopped'}
        if row['state']=='queued' or total is None:return {'phase':'preparing'}
        completed=row['reviewed_steps']
        if total and completed<total:return {'phase':'review','completed':completed,'total':total}
        return {'phase':'finalizing'}

    def plan_review(self,key,owner,total):
        if type(total) is not int or total<0:raise ValueError('검토 단계 수를 확인하세요.')
        with self.engine.begin() as c:
            self._eligible(c,key,'preparing',owner)
            if c.execute(requests.update().where(requests.c.id==key,requests.c.owner==owner,
                         requests.c.state=='preparing').values(review_total=total)).rowcount!=1:
                raise Conflict()

    def retry_final(self,parent,child,binding):
        import json
        with self.engine.begin() as c:
            row=c.execute(sa.select(requests).where(requests.c.id==parent).with_for_update()).mappings().one_or_none()
            if not row: raise KeyError(parent)
            if row['history_hidden']:raise Conflict()
            existing=c.scalar(sa.select(report_retries.c.child).where(report_retries.c.parent==parent))
            if existing:
                if existing!=child:raise Conflict()
                return self.receipt(c.execute(sa.select(requests).where(requests.c.id==child)).mappings().one())
            if row['state']!='held' or not row['review_total']:raise Conflict()
            self._eligible(c,parent,'held')
            approval=c.execute(sa.select(dispatches).where(dispatches.c.id==parent)).mappings().one_or_none()
            if not approval:raise Conflict()
            saved=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==parent,
                report_steps.c.ordinal<row['review_total']).order_by(report_steps.c.ordinal)).mappings())
            if len(saved)!=row['review_total'] or any(s['ordinal']!=i or s['state']!='completed' or s['result'] is None for i,s in enumerate(saved)):
                raise Conflict()
            reductions=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==parent,
                report_steps.c.ordinal>=row['review_total'],report_steps.c.state=='completed').order_by(report_steps.c.ordinal)).mappings())
            if any(step['ordinal']!=row['review_total']+i or step['result'] is None for i,step in enumerate(reductions)):raise Conflict()
            source_inputs=list(c.execute(sa.select(inputs).where(inputs.c.request_id==parent).order_by(inputs.c.ordinal)).mappings())
            if len(source_inputs)!=len(row['input']['sources'])+len(row['input']['instructions']):raise Conflict()
            current={d['id']:d for d in c.execute(sa.select(docs).where(docs.c.id.in_([i['doc_id'] for i in source_inputs]))
                        .order_by(docs.c.id).with_for_update()).mappings()}
            for item in source_inputs:
                doc=current.get(item['doc_id']); info=item['metadata']
                if not doc or doc['deleted'] or doc['local'] or doc['version']!=info['version'] or doc['rev']!=info['rev'] or approval['policy_versions'].get(item['doc_id'])!=doc['policy_revision']:
                    raise Conflict()
            # Reconstruct and verify every saved review/reduction without any AI call.
            # If the saved results do not reach the final stage, no child is created.
            from .subscription_report import compose_report
            snapshot=self._snapshot_inputs(c,parent,row['input'])
            def preflight_send(instructions,payload,authorize):
                if json.loads(payload).get('phase') is not None:raise ValueError('통합 결과가 부족합니다.')
                return {'title':'','text':'','citations':[]}
            try:
                compose_report(self.receipt(row),snapshot,preflight_send,lambda:None,
                    cached_reviews=[step['result'] for step in saved],cached_reductions=[step['result'] for step in reductions])
            except (ValueError,TypeError,KeyError,IndexError):
                raise Conflict('저장된 검토 결과를 다시 확인해야 합니다.')
            data=dict(row['input'],resume_reviews=row['review_total'],resume_reductions=len(reductions),resume_policy_versions=approval['policy_versions'])
            c.execute(requests.insert().values(id=child,input=data,state='queued',created=time.time(),run_binding=binding,
                                             review_total=row['review_total']))
            c.execute(report_retries.insert().values(parent=parent,child=child))
            for item in source_inputs:
                c.execute(inputs.insert().values(request_id=child,ordinal=item['ordinal'],doc_id=item['doc_id'],metadata=item['metadata']))
            source=sa.select(sa.literal(child),frozen_parts.c.doc_id,frozen_parts.c.seq,frozen_parts.c.locator,frozen_parts.c.text).where(frozen_parts.c.request_id==parent)
            c.execute(frozen_parts.insert().from_select(['request_id','doc_id','seq','locator','text'],source))
            for item in [*saved,*reductions]:
                c.execute(report_steps.insert().values(request_id=child,ordinal=item['ordinal'],state='completed',approved_at=item['approved_at'],result=item['result'],model=item['model'],prompt_version=item['prompt_version']))
            if data.get('target'):
                c.execute(reports.update().where(reports.c.id==data['target']).values(latest_request=child))
            return self.receipt(c.execute(sa.select(requests).where(requests.c.id==child)).mappings().one())

    def saved_reviews(self,key,total):
        with self.engine.connect() as c:
            rows=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==key,
                report_steps.c.ordinal<total).order_by(report_steps.c.ordinal)).mappings())
            if len(rows)!=total or any(r['ordinal']!=i or r['state']!='completed' or r['result'] is None for i,r in enumerate(rows)):raise Conflict()
            return [r['result'] for r in rows]

    def saved_reductions(self,key,start,count):
        with self.engine.connect() as c:
            rows=list(c.execute(sa.select(report_steps).where(report_steps.c.request_id==key,
                report_steps.c.ordinal>=start,report_steps.c.ordinal<start+count).order_by(report_steps.c.ordinal)).mappings())
            if len(rows)!=count or any(r['ordinal']!=start+i or r['state']!='completed' or r['result'] is None for i,r in enumerate(rows)):raise Conflict()
            return [r['result'] for r in rows]

    def saved_final(self,key):
        with self.engine.connect() as c:
            row=c.execute(sa.select(requests).where(requests.c.id==key)).mappings().one_or_none()
            if not row:raise KeyError(key)
            if row['history_hidden'] or row['state']!='held':raise Conflict()
            steps=c.execute(sa.select(report_steps.c.result).where(report_steps.c.request_id==key)
                            .order_by(report_steps.c.ordinal.desc())).scalars()
            raw=next((r['final_response'] for r in steps if isinstance(r,dict) and 'final_response' in r),None)
            if not isinstance(raw,str):raise Conflict()
            return self.receipt(row),raw

    def get(self,key):
        with self.engine.connect() as c:
            reviewed=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.ordinal<requests.c.review_total).scalar_subquery()
            reused=sa.select(sa.func.count()).select_from(report_steps).where(
                report_steps.c.request_id==requests.c.id,report_steps.c.state=='completed',
                report_steps.c.prompt_version=='cached-review').scalar_subquery()
            row=c.execute(sa.select(requests,reviewed.label('reviewed_steps'),reused.label('reused_reviews'),dispatches.c.id.label('approval_id'),dispatches.c.authorized_at,
                          dispatches.c.policy_versions).select_from(requests.outerjoin(dispatches))
                          .where(requests.c.id==key)).mappings().one_or_none()
            if not row: raise KeyError(key)
            approval=(dict(authorized_at=row['authorized_at'],policy_versions=row['policy_versions'])
                      if row['approval_id'] else None)
            return dict(self.receipt(row),dispatch=approval,progress=self.progress(row),reused_reviews=row['reused_reviews'])

    def enqueue(self,key,binding):
        with self.engine.begin() as c:
            row=c.execute(sa.select(requests).where(requests.c.id==key).with_for_update()).mappings().one_or_none()
            if not row: raise KeyError(key)
            if row['history_hidden']:raise Conflict()
            if row['state'] in ('queued','preparing','dispatched','completed'):
                return self.receipt(row)
            if row['state'] not in ('awaiting_subscription','blocked','interrupted','failed'):
                raise Conflict()
            if c.scalar(sa.select(dispatches.c.id).where(dispatches.c.id==key)):
                raise Conflict()
            self._eligible(c,key,row['state'])
            prior=list(c.execute(sa.select(report_steps.c.state,report_steps.c.prompt_version).where(report_steps.c.request_id==key)).mappings())
            if any(step['state']!='completed' or step['prompt_version']!='cached-review' for step in prior):raise Conflict()
            if prior:c.execute(report_steps.delete().where(report_steps.c.request_id==key))
            row=c.execute(requests.update().where(requests.c.id==key,requests.c.state==row['state'])
                          .values(state='queued',run_binding=binding,owner=None,owner_until=None,failure_code=None)
                          .returning(*requests.c)).mappings().one()
            return self.receipt(row)

    def claim(self):
        with self.engine.begin() as c:
            now=self._now(c)
            expired=requests.c.owner_until<=now
            approval=sa.exists(sa.select(dispatches.c.id).where(dispatches.c.id==requests.c.id))
            legacy_active=sa.exists(sa.select(dispatches.c.id).where(dispatches.c.id==requests.c.id,
                                                                       dispatches.c.expires>now))
            c.execute(requests.update().where(requests.c.state=='dispatched',
                      expired | (requests.c.owner.is_(None) & ~legacy_active)).values(state='held'))
            c.execute(requests.update().where(requests.c.state=='preparing',expired).values(
                      state=sa.case((approval,'held'),else_='interrupted')))
            key=c.scalar(sa.select(requests.c.id).where(requests.c.state=='queued')
                         .order_by(requests.c.created,requests.c.id).limit(1).with_for_update(skip_locked=True))
            if key is None: return None
            owner=str(uuid.uuid4())
            row=c.execute(requests.update().where(requests.c.id==key,requests.c.state=='queued')
                          .values(state='preparing',owner=owner,owner_until=now+self.lease_seconds)
                          .returning(*requests.c)).mappings().one_or_none()
            if row:
                return self.receipt(row),owner,row['run_binding']

    def renew(self,key,owner):
        with self.engine.begin() as c:
            row=c.execute(sa.select(requests.c.owner_until).where(requests.c.id==key,requests.c.owner==owner,
                          requests.c.state.in_(('preparing','dispatched'))).with_for_update()).first()
            now=self._now(c)
            if row is None or row.owner_until<=now:
                return False
            deadline=now+self.lease_seconds
            changed=c.execute(requests.update().where(requests.c.id==key,requests.c.owner==owner,
                              requests.c.state.in_(('preparing','dispatched')),requests.c.owner_until>now)
                              .values(owner_until=deadline))
            return changed.rowcount==1

    def stop_execution(self,key,owner,before_send,failure_code=None):
        # Never advertise a retry if dispatch was already authorized.
        with self.engine.begin() as c:
            c.execute(requests.update().where(requests.c.id==key,requests.c.owner==owner,
                      requests.c.state.in_(('preparing','dispatched'))).values(
                      state=sa.case((requests.c.state=='preparing',before_send),
                                    else_='discarded' if before_send=='blocked' else 'held'),
                      failure_code=failure_code))

    def cancel(self, key):
        with self.engine.begin() as c:
            state = c.scalar(sa.select(requests.c.state).where(requests.c.id == key).with_for_update())
            if state is None:
                raise KeyError(key)
            if state in ('cancelled','cancelled_after_dispatch'):
                return dict(cancelled=True,dispatch_authorized=state=='cancelled_after_dispatch')
            if state not in ('awaiting_subscription','queued','preparing','blocked','failed','interrupted',
                             'dispatched','held','discarded'):
                raise Conflict()
            approved=(state in ('dispatched','held','discarded') or
                      c.scalar(sa.select(dispatches.c.id).where(dispatches.c.id==key)) is not None)
            c.execute(requests.update().where(requests.c.id == key).values(
                      state='cancelled_after_dispatch' if approved else 'cancelled'))
            for table in (frozen_parts,inputs):
                c.execute(table.delete().where(table.c.request_id == key))
            return dict(cancelled=True,dispatch_authorized=approved)

    def remove_history(self,key):
        with self.engine.begin() as c:
            row=c.execute(sa.select(requests.c.state,requests.c.history_hidden).where(requests.c.id==key).with_for_update()).mappings().one_or_none()
            if row is None:raise KeyError(key)
            if row['history_hidden']:return {'removed':True}
            if row['state'] not in ('awaiting_subscription','completed','blocked','failed','interrupted','held','discarded','cancelled','cancelled_after_dispatch'):
                raise Conflict('진행 중인 요청은 기록을 제거할 수 없습니다.')
            c.execute(requests.update().where(requests.c.id==key).values(history_hidden=True))
            return {'removed':True}

    @staticmethod
    def _snapshot_inputs(c,key,request_input):
        rows=c.execute(sa.select(inputs).where(inputs.c.request_id==key).order_by(inputs.c.ordinal)).mappings()
        result=[]
        for item in rows:
            passages=c.execute(sa.select(frozen_parts.c.seq,frozen_parts.c.locator,frozen_parts.c.text)
                .where(frozen_parts.c.request_id==key,frozen_parts.c.doc_id==item['doc_id'])
                .order_by(frozen_parts.c.seq)).mappings()
            result.append(dict(id=item['doc_id'],**item['metadata'],passages=[dict(p) for p in passages]))
        context=request_input.get('format_context')
        if context is not None:
            result.append(dict(id='format-context:'+key,role='instruction',name='기존 정리 문서',title='기존 정리 문서',note='',summary='',
                passages=[dict(seq=0,locator='기존 정리 문서',text=context)]))
        return result

    def read_inputs(self,key):
        with self.engine.begin() as c:
            row=c.execute(sa.select(requests.c.state,requests.c.input).where(requests.c.id==key).with_for_update()).first()
            if row is None or row.state in ('cancelled','cancelled_after_dispatch'):raise KeyError(key)
            return self._snapshot_inputs(c,key,row.input)

    @staticmethod
    def _report(c,key,revision):
        row=c.execute(sa.select(reports).where(reports.c.id==key).with_for_update()).mappings().first()
        if not row: raise KeyError(key)
        if revision is not None and row['revision']!=revision: raise Conflict()
        return row

    def prepare(self,key):
        with self.engine.connect() as c:
            row=c.execute(sa.select(requests).where(requests.c.id==key)).mappings().one_or_none()
            if not row: raise KeyError(key)
            if row['state']!='awaiting_subscription': raise Conflict()
            receipt=self.receipt(row)
        return receipt,self.read_inputs(key)

    @staticmethod
    def _eligible(c,key,state,owner=None):
        row=c.execute(sa.select(requests).where(requests.c.id==key).with_for_update()).mappings().one()
        if row['state']!=state: raise Conflict()
        if state in ('preparing','dispatched') and (row['owner']!=owner or
                owner is not None and row['owner_until']<=RequestStore._now(c)):
            raise Conflict()
        keys=row['input']['sources']+row['input']['instructions']
        documents=list(c.execute(sa.select(docs.c.id,docs.c.local,docs.c.deleted,docs.c.policy_revision,docs.c.version,docs.c.rev)
                        .where(docs.c.id.in_(keys)).order_by(docs.c.id).with_for_update()).mappings())
        if len(documents)!=len(keys) or any(d['local'] or d['deleted'] for d in documents):
            raise PermissionError()
        if row['input'].get('resume_reviews'):
            snapshot={i['doc_id']:i['metadata'] for i in c.execute(sa.select(inputs).where(inputs.c.request_id==key)).mappings()}
            policies=row['input'].get('resume_policy_versions',{})
            if len(snapshot)!=len(keys) or any(d['id'] not in snapshot or d['version']!=snapshot[d['id']]['version'] or
                    d['rev']!=snapshot[d['id']]['rev'] or d['policy_revision']!=policies.get(d['id']) for d in documents):
                raise Conflict()
        target=row['input'].get('target')
        if target:
            current=RequestStore._report(c,target,None)
            if current['document']['trash'] or current['latest_request']!=key:raise Conflict()
        if owner is not None and row['owner_until']<=RequestStore._now(c):
            raise Conflict()
        return row['input'],{doc['id']:doc['policy_revision'] for doc in documents}

    @staticmethod
    def _now(c):
        if c.dialect.name=='postgresql':
            return float(c.scalar(sa.text('select extract(epoch from clock_timestamp())')))
        return float(c.scalar(sa.text("select strftime('%s','now')")))

    def authorize(self,key,owner=None,step=None,model=None,prompt_version=None):
        with self.engine.begin() as c:
            _,versions=self._eligible(c,key,'preparing' if owner else 'awaiting_subscription',owner)
            now=self._now(c)
            c.execute(dispatches.insert().values(id=key,expires=now+600,authorized_at=now,policy_versions=versions))
            c.execute(requests.update().where(requests.c.id==key).values(state='dispatched'))
            if step is not None:
                c.execute(report_steps.insert().values(request_id=key,ordinal=step,state='authorized',approved_at=now,
                                                       model=model,prompt_version=prompt_version))

    def _approved(self,c,key,owner=None,state='dispatched'):
        data,versions=self._eligible(c,key,state,owner)
        approval=c.execute(sa.select(dispatches).where(dispatches.c.id==key)).mappings().one_or_none()
        if not approval or (state!='held' and owner is None and approval['expires']<=self._now(c)):
            raise Conflict()
        if approval['policy_versions']!=versions:
            raise PermissionError()
        return data

    def check_dispatch(self,key,owner=None,step=None,model=None,prompt_version=None):
        with self.engine.begin() as c:
            self._approved(c,key,owner)
            if step is not None:
                c.execute(report_steps.insert().values(request_id=key,ordinal=step,
                          state='authorized',approved_at=self._now(c),model=model,prompt_version=prompt_version))

    def complete_step(self,key,owner,step,result):
        with self.engine.begin() as c:
            self._approved(c,key,owner)
            changed=c.execute(report_steps.update().where(report_steps.c.request_id==key,
                      report_steps.c.ordinal==step,report_steps.c.state=='authorized')
                      .values(state='completed',result=result))
            if changed.rowcount!=1:raise Conflict()

    def find_review(self,material,chunk,conditions,purpose,version,exclude=None,model=None):
        with self.engine.connect() as c:
            rows=list(c.execute(sa.select(review_cache).where(review_cache.c.doc_id==material[0],
                review_cache.c.material_key==material[1],review_cache.c.chunk_key==chunk,
                review_cache.c.conditions_key==conditions,review_cache.c.version_key==version)
                .order_by(review_cache.c.created.desc())).mappings())
            row=next((r for r in rows if r['purpose_key']==purpose),rows[0] if rows else None)
            if row:return (material,chunk,conditions,row['purpose_key'],version,row['result'],row['purpose'])
            if not model:return None
            legacy=list(c.execute(sa.select(requests).join(inputs,inputs.c.request_id==requests.c.id).where(
                inputs.c.doc_id==material[0],requests.c.id!=exclude,requests.c.review_total>0,
                requests.c.state.in_(('completed','held'))).order_by(requests.c.created.desc()).limit(100)).mappings())
        # Older checkpoints lack a prompt hash. Treat them as unverified and ask AI to assess them.
        from .subscription_report import plan_chunks,review_conditions,_digest
        for old in legacy:
            old_receipt=self.receipt(old)
            try:old_inputs=self.read_inputs(old['id'])
            except KeyError:continue
            item=next((x for x in old_inputs if x['id']==material[0]),None)
            if not item or _digest(item)!=material[1] or review_conditions(old_receipt,old_inputs)!=conditions:continue
            for ordinal,piece in enumerate(plan_chunks(old_inputs)):
                if ordinal>=old['review_total'] or piece['id']!=material[0] or _digest(piece)!=chunk:continue
                with self.engine.connect() as c:
                    step=c.execute(sa.select(report_steps).where(report_steps.c.request_id==old['id'],
                        report_steps.c.ordinal==ordinal,report_steps.c.state=='completed',
                        report_steps.c.model==model,report_steps.c.prompt_version=='folio-review-v1')).mappings().first()
                if step and isinstance(step['result'],dict):
                    return (material,chunk,conditions,'legacy-unverified',version,step['result'],old_receipt['purpose'])
        return None

    def store_review(self,key,owner,material,chunk,conditions,purpose,version,result,purpose_text):
        with self.engine.begin() as c:
            self._approved(c,key,owner)
            c.execute(self.insert(review_cache).values(doc_id=material[0],material_key=material[1],chunk_key=chunk,
                conditions_key=conditions,purpose_key=purpose,version_key=version,result=result,purpose=purpose_text,created=self._now(c))
                .on_conflict_do_nothing())

    def reuse_review(self,key,owner,ordinal,result):
        with self.engine.begin() as c:
            state=c.scalar(sa.select(requests.c.state).where(requests.c.id==key).with_for_update())
            if state=='preparing':self._eligible(c,key,state,owner)
            elif state=='dispatched':self._approved(c,key,owner)
            else:raise Conflict()
            c.execute(report_steps.insert().values(request_id=key,ordinal=ordinal,state='completed',
                approved_at=self._now(c),result=result,model=None,prompt_version='cached-review'))

    def save_final_response(self,key,owner,step,response):
        with self.engine.begin() as c:
            self._approved(c,key,owner)
            changed=c.execute(report_steps.update().where(report_steps.c.request_id==key,
                report_steps.c.ordinal==step,report_steps.c.state=='authorized')
                .values(result={'final_response':response}))
            if changed.rowcount!=1:raise Conflict()

    def hold(self,key):
        with self.engine.begin() as c:
            c.execute(requests.update().where(requests.c.id==key,requests.c.state=='dispatched').values(state='held'))

    def publish(self,key,title,text,citations,owner=None,recover=False,figures=None):
        with self.engine.begin() as c:
            data=self._approved(c,key,owner,'held' if recover else 'dispatched')
            if recover:
                snapshot={i['doc_id']:i['metadata'] for i in c.execute(sa.select(inputs).where(inputs.c.request_id==key)).mappings()}
                documents=list(c.execute(sa.select(docs.c.id,docs.c.version,docs.c.rev).where(docs.c.id.in_(snapshot))).mappings())
                if len(documents)!=len(data['sources'])+len(data['instructions']) or any(d['version']!=snapshot[d['id']]['version'] or d['rev']!=snapshot[d['id']]['rev'] for d in documents):raise Conflict()
            content=dict(title=title,text=text,ids=data['sources'],instructionIds=data['instructions'],
                         purpose=data['purpose'],instruction_text=data.get('instruction_text',''),citations=citations,request_id=key)
            content['figures']=figures or []
            if data.get('report_format'):content['report_format']=data['report_format']
            target=data.get('target')
            if target:
                row=self._report(c,target,None)
                if row['document']['trash'] or row['latest_request']!=key: raise Conflict()
                updated=report_variants.ensure(row['document'],lambda:self.base_variant_id(target))
                updated=report_variants.save_active(updated)
                updated['variants'].append(dict(id=key,format=data.get('report_format') or 'original',
                                                reviewed=False,content=dict(content,edited=False)))
                updated['candidate']=dict(base=data['base'],variant_id=key,**content)
                c.execute(reports.update().where(reports.c.id==target).values(document=updated))
            else:
                updated=dict(id=key,edited=False,trash=False,date=time.strftime('%Y-%m-%d'),**content)
                now=time.time()
                c.execute(reports.insert().values(id=key,revision=0,document=updated,latest_request=key,created_at=now,modified_at=now))
            finish=requests.update().where(requests.c.id==key,requests.c.state==('held' if recover else 'dispatched'))
            if owner is not None:
                finish=finish.where(requests.c.owner==owner,requests.c.owner_until>self._now(c))
            if c.execute(finish.values(state='completed')).rowcount!=1:
                raise Conflict()
            c.execute(report_steps.update().where(report_steps.c.request_id==key,
                      report_steps.c.state=='authorized').values(state='completed'))
            return target or key

    def reports(self):
        with self.engine.connect() as c:
            return [dict(report_variants.ensure(r.document,lambda:self.base_variant_id(r.id)),revision=r.revision,created_at=r.created_at,modified_at=r.modified_at) for r in c.execute(sa.select(reports))]

    def save_exam_questions(self,key,revision,questions):
        with self.engine.begin() as c:
            row=self._report(c,key,revision)
            doc=dict(row['document'])
            if doc.get('trash'):raise Conflict()
            doc['exam_questions']=questions
            changed=c.execute(reports.update().where(reports.c.id==key,reports.c.revision==revision)
                              .values(document=doc,revision=revision+1)).rowcount
            if not changed:raise Conflict()
            return dict(doc,revision=revision+1,created_at=row['created_at'],modified_at=row['modified_at'])

    def edit(self,key,revision,changes):
        with self.engine.begin() as c:
            row=self._report(c,key,revision)
            doc=report_variants.ensure(row['document'],lambda:self.base_variant_id(key))
            if 'text' in changes:
                if doc['trash']: raise Conflict()
                doc.update(text=changes['text'],edited=True)
            if 'highlights' in changes:
                if doc['trash']:raise Conflict()
                doc['highlights']=changes['highlights']
            if ('text' in changes or 'highlights' in changes) and doc.get('active_variant'):doc=report_variants.save_active(doc)
            if 'trash' in changes:doc['trash']=changes['trash']
            modified=time.time() if 'text' in changes or 'highlights' in changes else row['modified_at']
            c.execute(reports.update().where(reports.c.id==key,reports.c.revision==revision)
                      .values(document=doc,revision=revision+1,modified_at=modified))
            return dict(doc,revision=revision+1,created_at=row['created_at'],modified_at=modified)

    def apply(self,key,revision,expected):
        with self.engine.begin() as c:
            row=self._report(c,key,revision)
            doc=dict(row['document'])
            candidate=doc.pop('candidate',None)
            if (not candidate or candidate['base']!=revision or doc['trash'] or
                expected and candidate['request_id']!=expected):raise Conflict()
            candidate=dict(candidate)
            variant_id=candidate.pop('variant_id',None)
            candidate.pop('base')
            if variant_id and doc.get('active_variant'):
                doc=report_variants.select(doc,variant_id)
            else:
                doc=report_variants.ensure(doc,lambda:self.base_variant_id(key))
                doc=report_variants.save_active(doc)
                new_id=candidate.get('request_id') or str(uuid.uuid4())
                doc['variants'].append(dict(id=new_id,format=candidate.get('report_format') or 'original',reviewed=True,content=dict(candidate,edited=False)))
                doc=report_variants.select(doc,new_id)
            modified=time.time()
            c.execute(reports.update().where(reports.c.id==key).values(document=doc,revision=revision+1,modified_at=modified))
            return dict(doc,revision=revision+1,created_at=row['created_at'],modified_at=modified)

    def select_variant(self,key,revision,variant_id):
        with self.engine.begin() as c:
            row=self._report(c,key,revision)
            if row['document']['trash']:raise Conflict()
            doc=report_variants.ensure(row['document'],lambda:self.base_variant_id(key))
            doc=report_variants.select(doc,variant_id)
            if doc.get('candidate',{}).get('variant_id')==variant_id:doc.pop('candidate',None)
            c.execute(reports.update().where(reports.c.id==key,reports.c.revision==revision)
                      .values(document=doc,revision=revision+1))
            return dict(doc,revision=revision+1,created_at=row['created_at'],modified_at=row['modified_at'])

    def purge(self,key,revision):
        with self.engine.begin() as c:
            row=self._report(c,key,revision)
            if not row['document']['trash']:raise Conflict()
            related=list(c.execute(sa.select(requests.c.id,requests.c.input,requests.c.state)
                .where(sa.or_(requests.c.id==key,requests.c.input['target'].as_string()==key))).mappings())
            if any(r['state'] not in ('completed','cancelled','cancelled_after_dispatch') for r in related):raise Conflict()
            ids=[r['id'] for r in related]
            for table,column in ((frozen_parts,frozen_parts.c.request_id),(inputs,inputs.c.request_id),
                                 (report_steps,report_steps.c.request_id),(dispatches,dispatches.c.id)):
                c.execute(table.delete().where(column.in_(ids)))
            c.execute(reports.delete().where(reports.c.id==key))
            c.execute(requests.update().where(requests.c.id.in_(ids)).values(state='cancelled'))

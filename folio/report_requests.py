"""Application rules for accepting an explicit, reproducible report request."""

import re
import logging
import json
from types import SimpleNamespace
from .domain import ReviewError
from .report_figures import candidates, validate

def citation_numbers(text):
    """Find citation markers outside Markdown code spans and fenced blocks."""
    text=re.sub(r'(?ms)^ {0,3}(~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$', '', text)
    runs=list(re.finditer(r'`+',text))
    parts=[]
    cursor=0
    i=0
    while i<len(runs):
        opening=runs[i]
        closing=next((j for j in range(i+1,len(runs)) if len(runs[j].group())==len(opening.group())),None)
        if closing is None:
            i+=1
            continue
        parts.append(text[cursor:opening.start()])
        cursor=runs[closing].end()
        i=closing+1
    parts.append(text[cursor:])
    return {int(value) for value in re.findall(r'\[([0-9]+)\]',''.join(parts))}

class ReportRequests:
    def __init__(self, store, maintain_lease):
        self.store = store
        self.maintain_lease = maintain_lease

    def submit(self, request_id, title, purpose, sources, instructions, target=None, base=None, instruction_text='',report_format=None):
        purpose = purpose.strip()
        if not purpose or len(purpose) > 4000:
            raise ValueError('정리 목적을 1~4,000자로 입력하세요.')
        if len(instruction_text)>10000:
            raise ValueError('정리 조건은 10,000자 이내로 입력하세요.')
        minimum = 1 if target is not None else 2
        if not minimum <= len(sources) <= 100 or len(instructions) > 100:
            raise ValueError(f'원문은 {minimum}~100개, 기준 문서는 최대 100개까지 선택하세요.')
        keys = sources + instructions
        if len(keys) != len(set(keys)):
            raise ValueError('같은 자료를 원문과 기준 문서에 중복으로 넣을 수 없습니다.')
        if (target is None) != (base is None):
            raise ValueError('현재 정리 문서의 편집 버전을 확인하세요.')
        if report_format is not None and (target is None or report_format not in ('concept','steps','comparison','questions')):
            raise ValueError('정리 형태를 확인하세요.')
        data=dict(title=title.strip(), purpose=purpose,
                                                   sources=sources, instructions=instructions, target=target, base=base,
                                                   instruction_text=instruction_text)
        if report_format:data['report_format']=report_format
        return self.store.capture(request_id,data)

    def run(self, key, generate, included_only):
        if not included_only():
            raise PermissionError('구독 포함량 확인 필요')
        receipt, inputs = self.store.prepare(key)
        if not included_only():
            raise PermissionError('구독 포함량 확인 필요')
        self.store.authorize(key)
        try:
            result = generate(receipt, inputs)
            if not included_only():
                raise PermissionError('구독 포함량 확인 필요')
            return self._publish(key,receipt,inputs,result)
        except Exception:
            self.store.hold(key)
            raise

    def _publish(self,key,receipt,inputs,result,owner=None,recover=False):
        sources = {item['id']:item for item in inputs if item['role'] == 'source'}
        by_locator = {(item['id'],p['seq']):p for item in sources.values() for p in item['passages']}
        if not isinstance(result,dict) or not isinstance(result.get('text'),str) or not result['text'].strip():
            raise ReviewError('final_missing_text')
        if not isinstance(result.get('citations'),list) or not isinstance(result.get('title'),str):
            raise ReviewError('final_format')
        numbers = citation_numbers(result['text'])
        if numbers != set(range(1,len(result['citations'])+1)):
            raise ReviewError('final_citation_numbers')
        citations = []
        for ref in result['citations']:
            if not isinstance(ref,dict) or not isinstance(ref.get('id'),str) or type(ref.get('seq')) is not int:
                raise ReviewError('final_citation_format')
            passage = by_locator.get((ref['id'],ref['seq']))
            if passage is None:
                raise ReviewError('final_wrong_citations')
            citations.append(dict(id=ref['id'],seq=ref['seq'],version=sources[ref['id']]['version'],
                                  source_order=receipt['sources'].index(ref['id'])+1,
                                  source_name=sources[ref['id']].get('name') or sources[ref['id']].get('title') or '',
                                  locator=passage['locator'],quote=passage['text']))
        if {ref['id'] for ref in citations} != set(sources):
            raise ReviewError('final_missing_citations')
        figures=validate(result.get('figures',[]),citations,candidates(inputs))
        if recover:return self.store.publish(key,receipt['title'] or result['title'],result['text'],citations,owner,recover=True,figures=figures)
        return self.store.publish(key,receipt['title'] or result['title'],result['text'],citations,owner,figures=figures)

    def send(self,key,gateway,included_only):
        def authorize():
            if not included_only():
                raise PermissionError('구독 포함량 확인 필요')
            self.store.check_dispatch(key)
        def generate(receipt,items):
            return gateway.synthesize(receipt,items,authorize)
        return self.run(key,generate,included_only)

    def enqueue(self,key,access):
        binding=access.ready_binding()
        if not binding:
            raise PermissionError('구독 포함량 확인 필요')
        return self.store.enqueue(key,binding)

    def retry_final(self,parent,child,access):
        binding=access.ready_binding()
        if not binding:raise PermissionError('구독 포함량 확인 필요')
        return self.store.retry_final(parent,child,binding)

    def restore_final(self,key):
        receipt,raw=self.store.saved_final(key)
        response=json.loads(raw.strip().removeprefix('```json').removesuffix('```').strip())
        return self._publish(key,receipt,self.store.read_inputs(key),response,recover=True)

    def status(self,key):
        return self.store.get(key)

    def figure_reference(self,key,index):
        report=next((r for r in self.store.reports() if r['id']==key and not r.get('trash')),None)
        if report is None or index<0 or index>=len(report.get('figures',[])):raise KeyError(key)
        figure=report['figures'][index]
        n=figure.get('citation',0)
        if figure.get('kind')!='source' or type(n) is not int or not 1<=n<=len(report.get('citations',[])):raise KeyError(key)
        return report['citations'][n-1]

    def work_once(self,gateway,access):
        claimed=self.store.claim()
        if claimed is None:
            return False
        receipt,owner,binding=claimed
        key=receipt['request_id']
        resumed=receipt.get('resume_reviews',0)
        reduced=receipt.get('resume_reductions',0)
        step=resumed+reduced
        first_send=True

        def check_subscription():
            if access.status()['state']=='check_required' and hasattr(gateway,'probe_subscription'):
                gateway.probe_subscription()
            if not binding or access.ready_binding()!=binding:
                raise PermissionError('구독 포함량 확인 필요')

        def authorize():
            nonlocal step,first_send
            check_subscription()
            if first_send:
                self.store.authorize(key,owner,step,getattr(authorize,'model',None),
                                     getattr(authorize,'prompt_version',None))
                first_send=False
            else:
                self.store.check_dispatch(key,owner,step,getattr(authorize,'model',None),
                                          getattr(authorize,'prompt_version',None))
            step+=1

        def checkpoint(ordinal,result):
            check_subscription()
            if ordinal!=step-1:raise ValueError('자료 검토 단계가 일치하지 않습니다.')
            self.store.complete_step(key,owner,ordinal,result)
        def cached_lookup(*args):
            check_subscription()
            return self.store.find_review(*args,exclude=key,model=getattr(authorize,'model',None))
        def cached_store(*args):
            check_subscription()
            self.store.store_review(key,owner,*args)
        def cached_reuse(result):
            nonlocal step
            check_subscription()
            self.store.reuse_review(key,owner,step,result)
            step+=1
        authorize.checkpoint=checkpoint
        authorize.plan=lambda total:self.store.plan_review(key,owner,total)
        authorize.save_final=lambda response:self.store.save_final_response(key,owner,step-1,response)
        authorize.review_cache=SimpleNamespace(find=cached_lookup,store=cached_store,reuse=cached_reuse)

        try:
            with self.maintain_lease(lambda:self.store.renew(key,owner)):
                check_subscription()
                inputs=self.store.read_inputs(key)
                if resumed:
                    authorize.cached_reviews=self.store.saved_reviews(key,resumed)
                    authorize.cached_reductions=self.store.saved_reductions(key,resumed,reduced)
                result=gateway.synthesize(receipt,inputs,authorize)
                check_subscription()
                self._publish(key,receipt,inputs,result,owner)
        except PermissionError:
            self.store.stop_execution(key,owner,'blocked','permission_changed')
        except Exception as error:
            logging.getLogger(__name__).warning('정리 작업 실패: 단계 %s, 오류 유형 %s',step,type(error).__name__)
            if isinstance(error,ReviewError):
                code=error.code
            elif isinstance(error,json.JSONDecodeError):
                code='response_invalid_json'
            elif getattr(error,'code',None) in {'subscription_limit','subscription_unavailable','ai_request_failed','ai_response_incomplete'}:
                code=error.code
            else:
                code='unknown'
            self.store.stop_execution(key,owner,'failed',code)
        return True

    def reports(self):
        return self.store.reports()

    def edit(self,key,revision,changes):
        if 'highlights' in changes:
            rows=changes['highlights']
            if not isinstance(rows,list) or len(rows)>500 or any(not isinstance(item,dict) for item in rows):raise ValueError('형광펜 표시를 확인하세요.')
            previous=-1;ids=set()
            for item in sorted(rows,key=lambda x:x.get('start',-1)):
                start,end,quote=item.get('start'),item.get('end'),item.get('quote')
                if (type(start) is not int or type(end) is not int or start<0 or end<=start or end>10000000 or
                    not isinstance(quote,str) or not quote or len(quote)>2000 or
                    len(quote.encode('utf-16-le'))//2!=end-start or start<previous or item.get('id') in ids):
                    raise ValueError('형광펜 표시 범위를 확인하세요.')
                previous=end;ids.add(item.get('id'))
        return self.store.edit(key,revision,changes)

    def apply(self,key,revision,candidate=None):
        return self.store.apply(key,revision,candidate)

    def select_variant(self,key,revision,variant_id):
        return self.store.select_variant(key,revision,variant_id)

    def purge(self,key,revision):
        return self.store.purge(key,revision)

    def list(self):
        return self.store.list()

    def cancel(self, request_id):
        return self.store.cancel(request_id)

    def remove_history(self,request_id):
        return self.store.remove_history(request_id)

    def read_inputs(self, request_id):
        return self.store.read_inputs(request_id)

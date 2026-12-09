from uuid import UUID
import secrets
import io
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
import os
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, File, UploadFile, Request, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .bootstrap import assemble, assemble_subscription
from .chatgpt import PlanError
from .domain import Conflict
from .bookmarks import snapshot

class Bookmark(BaseModel):
    url:str=Field(min_length=1,max_length=4096)

class ReportInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    sources:list[str]=Field(min_length=1,max_length=100)
    instructions:list[str]=Field(default_factory=list,max_length=100)
    title:str=Field('',max_length=120)
    purpose:str=Field(min_length=1,max_length=4000)
    instruction_text:str=Field('',max_length=10000)
    target:UUID|None=None
    base:int|None=Field(None,ge=0)
    report_format:Literal['concept','steps','comparison','questions']|None=None

class Highlight(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:UUID
    start:int=Field(ge=0,le=10000000)
    end:int=Field(ge=1,le=10000000)
    quote:str=Field(min_length=1,max_length=2000)
    prefix:str=Field('',max_length=32)
    suffix:str=Field('',max_length=32)

class ReportEdit(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rev:int=Field(ge=0)
    text:str|None=Field(None,max_length=1000000)
    trash:bool|None=None
    highlights:list[Highlight]|None=Field(None,max_length=500)

class ReportRetry(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID

class Change(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rev:int
    title:str|None=Field(None,max_length=240)
    note:str|None=Field(None,max_length=50000)
    summary:str|None=Field(None,max_length=12000)
    tags:list[str]|None=Field(None,max_length=30)
    local:bool|None=None
    star:bool|None=None
    deleted:bool|None=None
    retry:bool=False
    undo:bool=False

class PassageCorrection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rev:int=Field(ge=0)
    text:str=Field(max_length=100000)

class PassageChange(BaseModel):
    model_config=ConfigDict(extra='forbid')
    seq:int=Field(ge=0)
    text:str=Field(max_length=100000)

class PassagesCorrection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rev:int=Field(ge=0)
    changes:list[PassageChange]=Field(min_length=1,max_length=5000)

class VisualPageRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    page:int=Field(ge=1)

class VisualPageApply(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rev:int=Field(ge=0)

class AutoSetting(BaseModel):
    enabled:bool

class CostConfirmation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    credits_disabled:Literal[True]
    reload_disabled:Literal[True]

def build(library=None,auth_path=None,gateway=None):
    from functools import partial
    from .visual_source import visual_reader
    lib=library or assemble()
    cat=lib.catalog
    plan,access=assemble_subscription(auth_path or os.environ.get('FOLIO_AUTH','.folio/auth'),
                                      os.environ.get('FOLIO_PUBLIC_PORT','8765'),gateway,
                                      visual_factory=partial(visual_reader,lib.blobs.root.parent))
    automation_disabled = os.environ.get('FOLIO_AUTOMATION_DISABLED') == '1'
    drafts={}
    @asynccontextmanager
    async def lifespan(_):
        async def automatic_recovery():
            from .scan_pdf import render_pdf_page
            while True:
                try:
                    pages=await asyncio.to_thread(cat.uncertain_pdf_pages)
                    if pages:
                        allowed=access.for_request()
                        if not allowed() and access.status()['state']=='check_required':
                            await asyncio.to_thread(plan.probe_subscription)
                            allowed=access.for_request()
                        if allowed():
                            for key,page in pages:
                                try:
                                    await asyncio.to_thread(lib.recover_uncertain_page,key,page,allowed,render_pdf_page,plan.transcribe_page)
                                except (Conflict,PermissionError,ValueError):
                                    continue
                except Exception:
                    pass
                await asyncio.sleep(10)
        async def automatic_analysis():
            seeded=False
            next_probe=0
            while True:
                try:
                    if cat.original_summary:
                        if not seeded:
                            await asyncio.to_thread(cat.seed_original_summaries)
                            seeded=True
                        allowed=access.for_request()
                        if not allowed() and time.monotonic()>=next_probe and access.status()['state'] in ('check_required','unavailable'):
                            next_probe=time.monotonic()+60
                            if await asyncio.to_thread(cat.has_original_summary_work):
                                await asyncio.to_thread(plan.probe_subscription)
                                allowed=access.for_request()
                        if await asyncio.to_thread(lib.original_summary_once,plan.summarize_material,allowed):continue
                    elif await asyncio.to_thread(lib.ai_once,plan):continue
                except Exception:
                    pass  # A temporary database outage is retried at the next poll.
                await asyncio.sleep(3)
        if automation_disabled and not cat.original_summary:
            yield
            return
        tasks=[asyncio.create_task(automatic_analysis()) for _ in range(2 if cat.original_summary else 1)]
        if cat.original_summary:tasks.append(asyncio.create_task(automatic_recovery()))
        try:yield
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    api=FastAPI(title='Folio',lifespan=lifespan)
    api.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','[::1]'])

    @api.middleware('http')
    async def local_only(request,call_next):
        if request.method not in {'GET','HEAD','OPTIONS'}:
            origin=request.headers.get('origin')
            if request.headers.get('x-folio')!='1' or (origin and urlsplit(origin).netloc!=request.headers.get('host')):
                return JSONResponse({'detail':'로컬 화면에서만 변경할 수 있습니다.'},status_code=403)
        result=await call_next(request)
        result.headers['X-Content-Type-Options']='nosniff'
        result.headers['Referrer-Policy']='no-referrer'
        result.headers['X-Frame-Options']='SAMEORIGIN'
        if request.url.path.startswith(('/api/','/auth/')): result.headers['Cache-Control']='no-store'
        return result

    @api.exception_handler(KeyError)
    async def missing(_,exc): return JSONResponse({'detail':'자료가 없습니다.'},404)

    @api.exception_handler(Conflict)
    async def stale(_,exc): return JSONResponse({'detail':str(exc) or '현재 자료가 바뀌었습니다. 다시 열어 확인하세요.'},409)

    @api.exception_handler(PermissionError)
    async def blocked(_,exc):return JSONResponse({'detail':'이 자료는 외부 전송할 수 없습니다.'},403)

    @api.exception_handler(PlanError)
    async def plan_error(_,exc): return JSONResponse({'detail':str(exc)},409)

    @api.get('/api/health')
    def health(): return {'status':'ok','database':cat.engine.dialect.name}

    @api.post('/api/report-requests',status_code=202)
    def submit_report(item:ReportInput):
        try:
            return lib.requests.submit(str(item.request_id),item.title,item.purpose,item.sources,item.instructions,
                                       str(item.target) if item.target else None,item.base,item.instruction_text,item.report_format)
        except ValueError as error:
            raise HTTPException(422,str(error)) from error

    @api.get('/api/report-requests')
    def report_requests(): return lib.requests.list()

    @api.get('/api/report-requests/{key}')
    def report_status(key:UUID):
        return lib.requests.status(str(key))

    @api.post('/api/report-requests/{key}/run',status_code=202)
    def run_report(key:UUID):
        try:
            return lib.requests.enqueue(str(key),access)
        except PermissionError as error:
            raise HTTPException(403,'자료 전송 권한과 구독 포함량을 확인하세요.') from error

    @api.post('/api/report-requests/{key}/retry-final',status_code=202)
    def retry_final_report(key:UUID,item:ReportRetry):
        try:
            return lib.requests.retry_final(str(key),str(item.request_id),access)
        except PermissionError as error:
            raise HTTPException(403,'자료 전송 권한과 구독 포함량을 확인하세요.') from error

    @api.post('/api/report-requests/{key}/restore-final')
    def restore_final_report(key:UUID):
        try:return {'report_id':lib.requests.restore_final(str(key))}
        except ValueError as error:raise HTTPException(409,'보존된 응답의 형식이나 출처를 확인하세요.') from error

    @api.delete('/api/report-requests/{key}')
    def cancel_report(key:UUID):
        return lib.requests.cancel(str(key))

    @api.delete('/api/report-requests/{key}/history')
    def remove_report_history(key:UUID):
        return lib.requests.remove_history(str(key))

    @api.get('/api/reports')
    def report_documents(): return lib.reports_with_current_citations()

    @api.post('/api/reports/{key}/exam-questions')
    def exam_questions(key:UUID):
        allowed=access.for_request()
        if not allowed():raise HTTPException(403,'AI 연결에서 구독 권한을 확인해 주세요.')
        try:return lib.generate_exam_questions(str(key),plan.exam_questions,allowed)
        except ValueError as error:raise HTTPException(422,str(error)) from error

    @api.get('/api/reports/{key}/citations/{index}/current')
    def current_citation(key:UUID,index:int):
        return lib.current_citation(str(key),index)

    @api.get('/api/reports/{key}/figures/{index}')
    def report_figure(key:UUID,index:int):
        from .scan_pdf import render_pdf_page
        from .visual_source import render_embedded_png
        try:kind,content,mime=lib.report_figure(str(key),index,render_pdf_page,render_embedded_png)
        except (ValueError,OSError):raise HTTPException(422,'원본 그림을 표시할 수 없습니다.')
        headers={'Content-Security-Policy':'sandbox','Cache-Control':'no-store'}
        return Response(content,media_type=mime,headers=headers) if kind=='bytes' else FileResponse(content,media_type=mime,headers=headers)

    @api.patch('/api/reports/{key}')
    def edit_report(key:UUID,item:ReportEdit):
        changes=item.model_dump(mode='json',exclude_none=True,exclude={'rev'})
        if not changes: raise HTTPException(422,'변경 내용을 입력하세요.')
        try:return lib.report_with_current_citations(lib.requests.edit(str(key),item.rev,changes))
        except ValueError as error:raise HTTPException(422,str(error)) from error

    @api.post('/api/reports/{key}/apply/{candidate}')
    def apply_report(key:UUID,candidate:UUID,rev:int=Query(ge=0)):
        return lib.report_with_current_citations(lib.requests.apply(str(key),rev,str(candidate)))

    @api.post('/api/reports/{key}/variants/{variant_id}')
    def select_report_variant(key:UUID,variant_id:UUID,rev:int=Query(ge=0)):
        return lib.report_with_current_citations(lib.requests.select_variant(str(key),rev,str(variant_id)))

    @api.delete('/api/reports/{key}')
    def purge_report(key:UUID,rev:int=Query(ge=0)):
        lib.requests.purge(str(key),rev)
        return {'removed':True}

    @api.get('/api/documents')
    def documents(): return lib.list_materials()

    @api.post('/api/bookmarks',status_code=202)
    def bookmark(item:Bookmark):
        try:
            name,raw=snapshot(item.url)
        except (ValueError,OSError,LookupError):
            raise HTTPException(422,'본문을 가져올 수 없습니다. 주소만 보관하거나 본문을 붙여넣으세요.')
        return lib.ingest(name,io.BytesIO(raw))

    @api.post('/api/documents',status_code=202)
    def upload(file:UploadFile=File(...),previous:str|None=None):
        try: return lib.ingest(file.filename or '자료',file.file,previous)
        except ValueError as e: raise HTTPException(413,str(e))
        except OSError: raise HTTPException(507,'원본 저장에 실패했습니다. 디스크 공간과 권한을 확인하세요.')

    @api.get('/api/documents/{key}/original')
    def original(key):
        path=lib.original(key)
        return FileResponse(path,filename=cat.get(key)['name'],media_type='application/octet-stream')

    @api.get('/api/documents/{key}/versions')
    def versions(key): return cat.versions(key)

    @api.delete('/api/documents/{key}')
    def purge(key,rev:int):
        lib.purge(key,rev)
        return {'removed':True}

    @api.get('/api/documents/{key}/preview')
    def preview(key):
        path=lib.original(key)
        with path.open('rb') as f: header=f.read(12)
        if header.startswith(b'%PDF-'): mime='application/pdf'
        elif header.startswith(b'\x89PNG\r\n\x1a\n'): mime='image/png'
        elif header.startswith(b'\xff\xd8\xff'): mime='image/jpeg'
        elif header.startswith((b'GIF87a',b'GIF89a')): mime='image/gif'
        elif header.startswith(b'RIFF') and header[8:12]==b'WEBP': mime='image/webp'
        else: raise HTTPException(415,'추출 뷰 또는 다운로드를 사용하세요.')
        return FileResponse(path,media_type=mime,headers={'Content-Security-Policy':"sandbox"})

    @api.get('/api/documents/{key}/passages')
    def passages(key,start:int=Query(0,ge=0),limit:int=Query(80,ge=1,le=200)):
        if cat.get(key)['deleted']: raise HTTPException(410,'휴지통에 있는 자료입니다.')
        return cat.excerpts(key,start,limit)

    @api.patch('/api/documents/{key}/passages')
    def correct_passages(key,change:PassagesCorrection):
        try:return lib.correct_passages(key,change.rev,[item.model_dump() for item in change.changes])
        except ValueError as error:raise HTTPException(422,str(error)) from error

    @api.patch('/api/documents/{key}/passages/{seq}')
    def correct_passage(key,seq:int,change:PassageCorrection):
        if seq<0: raise HTTPException(422,'본문 위치를 확인하세요.')
        return lib.correct_passage(key,change.rev,seq,change.text)

    @api.get('/api/search')
    def search(q:str=Query('',max_length=400)): return lib.search_literal(q)

    @api.patch('/api/documents/{key}')
    def edit(key,change:Change):
        values=change.model_dump(exclude_none=True,exclude={'rev'})
        if 'tags' in values: values['tags']=list(dict.fromkeys(t.strip()[:60] for t in values['tags'] if t.strip()))
        try: return lib.update_material(key,change.rev,values)
        except ValueError as error: raise HTTPException(422,str(error)) from error

    @api.post('/api/documents/{key}/analyze')
    def analyze(key):
        if automation_disabled: raise HTTPException(403,'구독 포함량만 사용하는지 확인이 필요합니다.')
        try:draft=lib.propose(key,plan)
        except (PlanError,Conflict,KeyError,PermissionError):raise
        except ValueError:raise HTTPException(409,'본문 또는 AI 응답을 확인하세요.')
        except Exception:raise HTTPException(502,'AI 연결이나 응답 검증에 실패했습니다.')
        if len(drafts)>=100:drafts.pop(next(iter(drafts)),None)
        handle=secrets.token_urlsafe(20)
        drafts[handle]=(key,draft)
        return dict(handle=handle,**draft)

    @api.post('/api/documents/{key}/scan')
    def scan_proposal(key):
        if automation_disabled: raise HTTPException(403,'구독 포함량만 사용하는지 확인이 필요합니다.')
        from .scan_pdf import render_pdf_pages, recognize_page
        try:
            draft=lib.propose_scan(key,render_pdf_pages,recognize_page,plan.describe_image)
        except (PlanError,Conflict,KeyError,PermissionError): raise
        except ValueError: raise HTTPException(409,'PDF와 추출 결과를 확인하세요.')
        except Exception: raise HTTPException(502,'스캔 분석을 완료하지 못했습니다. 원본과 분석 설정을 확인하세요.')
        if len(drafts)>=100: drafts.pop(next(iter(drafts)),None)
        handle=secrets.token_urlsafe(20)
        drafts[handle]=(key,draft)
        return dict(handle=handle,**draft)

    @api.get('/api/documents/{key}/visual-pages')
    def visual_pages(key):return lib.visual_pages(key)

    @api.post('/api/documents/{key}/visual-pages')
    def analyze_visual_page(key,item:VisualPageRequest):
        from .scan_pdf import render_pdf_page,recognize_page
        allowed=access.for_request()
        def subscription_error():
            return HTTPException(403,'AI 연결에서 ChatGPT 구독 권한과 크레딧·자동 충전 설정을 다시 확인해 주세요.')
        if not allowed():raise subscription_error()
        try:
            return lib.analyze_visual_page(key,item.page,str(item.request_id),allowed,
                                           render_pdf_page,recognize_page,plan.describe_image)
        except PermissionError:
            if not allowed():raise subscription_error()
            raise
        except ValueError as error:
            raise HTTPException(422,str(error)) from error

    @api.post('/api/documents/{key}/visual-pages/{request_id}/apply')
    def apply_visual_page(key,request_id:UUID,item:VisualPageApply):
        return lib.apply_visual_page(key,str(request_id),item.rev)

    @api.post('/api/documents/{key}/apply/{handle}')
    def apply(key,handle):
        entry=drafts.pop(handle,None)
        if not entry or entry[0]!=key:raise HTTPException(409,'요약 제안을 다시 요청하세요.')
        return lib.accept(key,entry[1])

    @api.get('/api/automation')
    def automatic():return cat.auto_status()

    @api.post('/api/automation')
    def configure(setting:AutoSetting):
        if setting.enabled and automation_disabled:
            raise HTTPException(403,'개인용 배포에서는 자동 AI 전송을 사용하지 않습니다.')
        if setting.enabled and not plan.load().get('access'):raise PlanError('ChatGPT 계정을 먼저 연결하세요.')
        cat.configure_auto(setting.enabled)
        return cat.auto_status()

    @api.post('/api/automation/resume')
    def resume():cat.resume_ai();return cat.auto_status()

    @api.get('/api/account')
    def account(): return access.status()

    @api.post('/api/account/check')
    def check_account():
        plan.probe_subscription()
        return access.status()

    @api.post('/api/account/confirm-settings')
    def confirm_settings(item:CostConfirmation):
        plan.confirm_cost_settings()
        return access.status()

    @api.post('/api/account/connect')
    def connect():
        url,state=plan.begin()
        response=JSONResponse({'url':url})
        response.set_cookie('folio_auth',state,httponly=True,samesite='lax',max_age=600,path='/auth/callback')
        return response

    @api.get('/auth/callback')
    def callback(request:Request,state:str='',code:str='',client_id:str=''):
        if not state or not secrets.compare_digest(request.cookies.get('folio_auth',''),state): raise HTTPException(400,'로그인 세션 불일치')
        try: plan.callback(state,code,client_id)
        except Exception: raise HTTPException(400,'인증을 완료하지 못했습니다. 설정에서 다시 시작하세요.')
        response=RedirectResponse('/#settings',303)
        response.delete_cookie('folio_auth',path='/auth/callback')
        return response

    @api.post('/api/account/disconnect')
    def disconnect():
        cat.configure_auto(False)
        plan.disconnect()
        return {'linked':False}

    api.mount('/',StaticFiles(directory=Path(__file__).resolve().parent.parent/'static',html=True),name='ui')
    return api


from pathlib import PurePath
import logging
import re
from .domain import Conflict, DocumentReadError, UNREADABLE_DOCUMENT, split_date_query
from .classification import plan_categories

class Library:
    def __init__(self, blobs, catalog, extractor, embedder=None, requests=None, pdf_extent=None):
        self.blobs = blobs
        self.catalog = catalog
        self.extractor = extractor
        self.embedder = embedder
        self.requests = requests
        self.pdf_extent = pdf_extent
        self._category_vectors = {}

    def list_materials(self):
        return self.catalog.list()

    def generate_exam_questions(self,key,generator,allowed):
        from .exam_questions import is_exam_purpose,validate_questions
        report=next((r for r in self.requests.reports() if r['id']==key and not r.get('trash')),None)
        if not report:raise KeyError(key)
        if not is_exam_purpose(report.get('purpose','')+' '+report.get('title','')):
            raise ValueError('시험 준비 목적의 정리 문서에서 사용할 수 있습니다.')
        request_id=report.get('request_id') or key
        inputs=self.requests.read_inputs(request_id)
        def authorize():
            if not allowed():raise PermissionError()
            current=next((r for r in self.requests.reports() if r['id']==key and not r.get('trash')),None)
            if not current or current['revision']!=report['revision']:raise Conflict()
            for item in inputs:
                if item['id'].startswith('format-context:'):continue
                doc=self.catalog.get(item['id'])
                if doc['deleted'] or doc['local'] or doc['version']!=item.get('version'):raise Conflict()
        authorize()
        sources=[item for item in inputs if item.get('role')=='source']
        data={'title':report['title'],'purpose':report['purpose'],'instruction_text':report.get('instruction_text',''),
              'summary':report.get('text',''),'sources':[{'number':i+1,'title':x.get('title') or x.get('name'),
              'text':'\n'.join(p['text'] for p in x['passages'])} for i,x in enumerate(sources)],
              'instructions':[{'title':x.get('name'),'text':'\n'.join(p['text'] for p in x['passages'])}
                              for x in inputs if x.get('role')=='instruction']}
        questions=validate_questions(generator(data,authorize),len(sources))
        authorize()
        return self.requests.store.save_exam_questions(key,report['revision'],questions)

    def report_with_current_citations(self,report,cache=None):
        cache={} if cache is None else cache
        resolved=[]
        for ref in report.get('citations',[]):
            identity=(ref.get('id'),ref.get('version'),ref.get('seq'),ref.get('locator'),ref.get('quote'))
            if identity not in cache:cache[identity]=self.catalog.resolve_citation(ref)
            resolved.append(dict(ref,current=cache[identity]))
        return dict(report,citations=resolved)

    def reports_with_current_citations(self):
        cache={}
        return [self.report_with_current_citations(report,cache) for report in self.requests.reports()]

    def current_citation(self,key,index):
        report=next((r for r in self.requests.reports() if r['id']==key),None)
        if not report or index<0 or index>=len(report.get('citations',[])):raise KeyError(key)
        ref=report['citations'][index]
        return dict(ref,current=self.catalog.resolve_citation(ref))

    def remove_capture_transcriptions(self,key,revision):
        return self.catalog.remove_capture_transcriptions(key,revision)

    def correct_passage(self,key,revision,seq,text):
        if len(text)>100000:
            raise ValueError('교정 내용은 10만 자까지 입력할 수 있습니다.')
        return self.catalog.correct_passage(key,revision,seq,text)

    def correct_passages(self,key,revision,changes):
        if len({x['seq'] for x in changes})!=len(changes) or sum(len(x['text']) for x in changes)>5000000 or any('\x00' in x['text'] for x in changes):
            raise ValueError('교정할 본문을 확인하세요.')
        return self.catalog.correct_passages(key,revision,changes)

    def visual_pages(self,key):
        self.catalog.get(key)
        return self.catalog.visual_pages(key)

    def recover_uncertain_page(self,key,page,allowed,renderer,transcribe):
        if not allowed():raise PermissionError()
        job=self.catalog.begin_auto_recovery(key,page)
        if not job:return {'state':'skipped'}
        try:
            image=renderer(self.blobs.path(job['version']),page)
            passages=self.catalog.excerpts(key,limit=30000)
            original='\n'.join(p['text'] for p in passages if p['locator']==f'{page}쪽')
            def authorize():
                if not allowed():raise PermissionError()
                self.catalog.authorize_auto_recovery(key,job['id'])
            text=transcribe(image,original,authorize)
            if not allowed():raise PermissionError()
            return self.catalog.finish_auto_recovery(key,job['id'],text)
        except Exception:
            self.catalog.stop_auto_recovery(job['id'])
            raise

    def analyze_visual_page(self,key,page,request_id,allowed,renderer,ocr,vision):
        if not allowed():raise PermissionError()
        receipt,created=self.catalog.begin_visual_page(key,page,request_id)
        if not created:return receipt
        try:
            doc=self.catalog.get(key)
            image=renderer(self.blobs.path(doc['version']),page)
            try:text=ocr(image).strip()
            except Exception:text=''
            def authorize():
                if not allowed():raise PermissionError()
                self.catalog.authorize_visual_page(key,request_id)
            description=vision(image,text,authorize).strip()
            if not description:raise ValueError('이미지 설명이 없습니다.')
            if not allowed():raise PermissionError()
            return self.catalog.finish_visual_page(key,request_id,text,description)
        except (PermissionError,Conflict):
            self.catalog.stop_visual_page(key,request_id)
            raise
        except Exception as error:
            logging.getLogger(__name__).warning('그림 분석 실패 · 단계 결과 확인 필요 · 오류 유형 %s',type(error).__name__)
            return self.catalog.stop_visual_page(key,request_id)

    def apply_visual_page(self,key,request_id,revision):
        return self.catalog.apply_visual_page(key,request_id,revision)

    def update_material(self, key, revision, changes):
        values = dict(changes)
        if 'title' in values:
            values['title'] = values['title'].strip()
            if not values['title'] or len(values['title']) > 240:
                raise ValueError('자료 제목은 1~240자로 입력하세요.')
        return self.catalog.edit(key, revision, values)

    def search(self, query):
        query, month = split_date_query(query)
        scope = None
        if month:
            dated = self.catalog.by_month(month)
            if not dated or not query:
                return dated[:100]
            scope = [hit['doc_id'] for hit in dated]
        exact = self.catalog.search(query, scope=scope) if scope else self.catalog.search(query)
        if not self.embedder or not query.strip():
            return exact
        vector = self.embedder.encode([query])[0]
        nearby = self.catalog.nearest(vector, scope=scope) if scope else self.catalog.nearest(vector)
        ranked={}
        for weight,results in [(1.5,exact),(1.,nearby)]:
            for rank,hit in enumerate(results):
                key=hit['doc_id']
                score,source=ranked.get(key,(0,hit))
                ranked[key]=(score+weight/(20+rank),source)
        return [hit for _,hit in sorted(ranked.values(),key=lambda v:-v[0])][:100]

    def search_literal(self,query):
        return self.catalog.search_literal(query)

    def ingest(self, name, stream, previous=None):
        name = PurePath(name.replace('\\', '/')).name.strip()[:240] or '자료'
        with self.blobs.writing():
            if previous and self.catalog.get(previous)['deleted']: raise Conflict()
            digest, size = self.blobs.put(stream)
            return self.catalog.register(digest, name, size, previous)

    def import_exam_materials(self, entries):
        import hashlib
        with self.blobs.writing():
            for row,stream in entries:
                digest,size=self.blobs.put(stream)
                if (digest,size)!=(row['digest'],row['size']):
                    raise ValueError('이전 원본 크기 또는 해시 불일치')
                with self.blobs.path(digest).open('rb') as saved:
                    if hashlib.file_digest(saved,'sha256').hexdigest()!=digest:
                        raise ValueError('보관한 원본 해시 불일치')
            self.catalog.import_exam_rows([row for row,_ in entries])

    def purge(self,key,revision):
        with self.blobs.writing():
            self.catalog.forget(key,revision)
            self.blobs.path(key).unlink(missing_ok=True)
            self.catalog.collected(key)

    def original(self, doc_id):
        doc = self.catalog.get(doc_id)
        if doc['deleted']:
            raise KeyError(doc_id)
        return self.blobs.path(doc['version'])

    def report_figure(self,key,index,render_page,render_embedded=None):
        ref=self.requests.figure_reference(key,index)
        doc=self.catalog.get(ref['id'])
        if doc['deleted'] or doc['version']!=ref['version']:raise Conflict('원본이 변경되어 그림을 표시할 수 없습니다.')
        path=self.original(ref['id'])
        embedded=re.fullmatch(r'내부 그림 ([1-9]\d*)',ref.get('locator',''))
        suffix=PurePath(doc.get('name','')).suffix.lower()
        if embedded and suffix in {'.hwp','.hwpx','.docx'}:
            if render_embedded is None:raise ValueError('원본 그림을 표시할 수 없습니다.')
            return 'bytes',render_embedded(path,suffix,int(embedded.group(1))-1),'image/png'
        with path.open('rb') as f:header=f.read(12)
        if header.startswith(b'%PDF-'):
            page=re.search(r'(\d+)쪽',ref.get('locator',''))
            if not page:raise KeyError(key)
            return 'bytes',render_page(path,int(page.group(1))),'image/png'
        if header.startswith(b'\x89PNG\r\n\x1a\n'):mime='image/png'
        elif header.startswith(b'\xff\xd8\xff'):mime='image/jpeg'
        elif header.startswith((b'GIF87a',b'GIF89a')):mime='image/gif'
        elif header.startswith(b'RIFF') and header[8:12]==b'WEBP':mime='image/webp'
        else:raise ValueError('원본 그림을 표시할 수 없습니다.')
        return 'file',path,mime

    def propose_material_summary(self,key,summarize,allowed,before_send=None,progress=None):
        doc=self.catalog.get(key)

        def authorize():
            current=self.catalog.get(key)
            if not allowed() or current['local'] or current['deleted']:
                raise PermissionError()
            if (current['rev'],current['version'],current['status'])!=(doc['rev'],doc['version'],doc['status']):
                raise Conflict()

        def read_original():
            try:
                parts,_=self.extractor(self.blobs.path(doc['version']),doc['name'])
            except Exception as error:
                raise ValueError('대조할 원본 파일 내용을 다시 읽지 못했습니다.') from error
            return parts

        def authorize_send():
            authorize()
            if before_send:
                before_send()
        authorize_send.progress=progress

        authorize()
        if doc['status'] not in ('ready','partial'):
            raise ValueError('본문 판독을 마친 자료를 선택해 주세요.')
        passages=self.catalog.excerpts(key,limit=30000)
        if not passages:
            raise ValueError('먼저 본문을 추출하세요.')
        summary=summarize(doc,passages,read_original,authorize_send)
        authorize()
        return {'rev':doc['rev'],'summary':summary}

    def original_summary_once(self,summarize,allowed):
        if not allowed():
            return False
        job=self.catalog.claim_original_summary()
        if not job:
            return False
        try:
            draft=self.propose_material_summary(job['id'],summarize,allowed,
                lambda:self.catalog.authorize_original_summary(job),
                lambda done,total:self.catalog.progress_original_summary(job,done,total))
            self.catalog.finish_original_summary(job,draft['summary'])
        except (Conflict,PermissionError):
            self.catalog.stop_original_summary(job,requeue_before_send=True)
        except Exception as error:
            code=getattr(error,'code','')
            reason=code if isinstance(code,str) and re.fullmatch('[a-z_]{1,48}',code) else type(error).__name__
            logging.getLogger(__name__).warning('자료 요약이 중단됐습니다 · 오류 코드 %s',reason)
            self.catalog.stop_original_summary(job)
        return True

    def propose(self,key,gateway,automatic=False):
        doc=self.catalog.get(key)
        def authorize():
            current=self.catalog.get(key)
            if current['local'] or current['deleted']: raise PermissionError()
            if automatic and not self.catalog.auto_status()['enabled']: raise PermissionError()
            if current['rev']!=doc['rev']: raise Conflict()
        authorize()
        snippets=self.catalog.excerpts(key,0,60)
        if not snippets: raise ValueError('먼저 본문을 추출하세요.')
        summary,tags,refs=gateway.analyze(doc['name'],snippets,authorize)
        authorize()
        by_seq={p['seq']:p for p in snippets}
        sources=[{'id':key,'version':doc['version'],'seq':n,'locator':by_seq[n]['locator']} for n in refs]
        return dict(rev=doc['rev'],summary=summary,tags=tags,sources=sources)

    def propose_scan(self, key, renderer, ocr, vision):
        from .scan_analysis import analyze_pages
        doc=self.catalog.get(key)
        def authorize():
            current=self.catalog.get(key)
            if current['local'] or current['deleted']: raise PermissionError()
            if current['rev']!=doc['rev'] or current['version']!=doc['version']: raise Conflict()
        authorize()
        result=analyze_pages(renderer(self.blobs.path(doc['version'])),ocr,vision,authorize)
        authorize()
        sections=[]
        sources=[]
        for page in result.pages:
            if not page.ocr and not page.description: continue
            lines=[f'{page.page}쪽']
            if page.ocr: lines.append('글자 인식: '+page.ocr)
            if page.description: lines.append('이미지 해석: '+page.description)
            sections.append('\n'.join(lines))
            sources.append({'id':key,'version':doc['version'],'locator':f'{page.page}쪽'})
        if not sources: raise ValueError('분석 결과가 없습니다.')
        return {'rev':doc['rev'],'summary':'\n\n'.join(sections),'tags':doc.get('tags') or [],
                'sources':sources,'warnings':result.warnings,
                'pages':[{'page':page.page,'ocr':page.ocr,'description':page.description}
                         for page in result.pages]}

    def accept(self,key,draft,job=None):
        citation=' · '.join(s['locator'] for s in draft['sources'])
        return self.catalog.apply_analysis(key,draft['rev'],draft['summary']+'\n근거: '+citation,draft['tags'],job)

    def ai_once(self,gateway):
        job=self.catalog.next_ai()
        if not job:return False
        try:
            draft=self.propose(job['id'],gateway,automatic=True)
            self.accept(job['id'],draft,job)
        except (Conflict,PermissionError,KeyError):
            self.catalog.close_ai(job,'held','자료 정책이나 편집 내용이 바뀌었습니다.')
        except Exception:
            self.catalog.close_ai(job,'held','연결·사용 한도·분석 근거를 확인하고 재개하세요.')
        return True

    def recategorize(self):
        records=self.catalog.category_records()
        vectors={}
        if self.embedder and records:
            keys={r['id']:(r['version'],r['rev'],r.get('title') or r['name'],r.get('summary') or '') for r in records}
            pending=[r for r in records if self._category_vectors.get(r['id'],(None,None))[0]!=keys[r['id']]]
            try:
                encoded=self.embedder.encode([(r.get('title') or r['name'])+'\n'+(r.get('summary') or '')[:460] for r in pending]) if pending else []
                for row,vector in zip(pending,encoded):self._category_vectors[row['id']]=(keys[row['id']],vector)
                self._category_vectors={key:value for key,value in self._category_vectors.items() if key in keys}
                vectors={key:value[1] for key,value in self._category_vectors.items() if value[0]==keys[key]}
            except Exception:
                logging.getLogger(__name__).warning('자동 분류 의미 비교를 사용할 수 없어 파일명 기준으로 분류합니다.')
        self.catalog.apply_auto_categories(records,plan_categories(records,vectors))

    def safe_recategorize(self):
        try:self.recategorize()
        except Exception as error:
            logging.getLogger(__name__).warning('자동 분류를 완료하지 못했습니다 · 오류 유형 %s',type(error).__name__)

    def work_once(self):
        job = self.catalog.claim()
        if job is None:
            if self.pdf_extent:
                prior=self.catalog.unmeasured_pdf()
                if prior:
                    count=self.pdf_extent(self.blobs.path(prior['version']))
                    self.catalog.save_pdf_extent(prior,count)
                    return True
            if self.catalog.garbage():
                with self.blobs.writing():
                    for digest in self.catalog.garbage():
                        self.blobs.path(digest).unlink(missing_ok=True)
                        self.catalog.collected(digest)
            return False
        try:
            parts, warnings = self.extractor(self.blobs.path(job['version']), job['name'])
            status = 'partial' if warnings and parts else 'ready' if parts else 'attention'
            reason = ' · '.join(warnings)[:700]
        except Exception as error:
            # Record the exception class only. Parser messages can contain source data.
            cause=error.__cause__ or error
            logging.getLogger(__name__).warning('Material extraction failed: %s',type(cause).__name__)
            reason=str(error) if isinstance(error,DocumentReadError) else UNREADABLE_DOCUMENT
            parts,status=[], 'attention'
        vectors=[]
        if self.embedder and parts:
            try:
                vectors=self.embedder.encode([p.text for p in parts])
            except Exception:
                status,reason='partial','의미 색인 실패 · 본문 검색 가능'
        count=None
        if self.pdf_extent and job['name'].lower().endswith('.pdf'):
            count=self.pdf_extent(self.blobs.path(job['version'])) or 0
        if self.catalog.finish(job, parts, status, reason, None,vectors,page_count=count):
            self.safe_recategorize()
        return True


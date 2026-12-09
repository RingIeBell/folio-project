const FolioPersonal = (() => {
  function material(row) {
    const type = row.name.match(/\.([a-z0-9]{1,12})$/i)?.[1].toUpperCase() || '파일';
    const reason=type==='HWP'&&/^분석 실패 \([A-Za-z_][A-Za-z_0-9]*\)$/.test(row.reason||'')
      ? 'HWP 파일이 손상됐거나 형식이 맞지 않을 수 있습니다. 원본을 확인하고 정상 파일을 다시 올려 주세요.'
      : row.reason;
    const createdAt=typeof row.created==='number'?row.created*1000:Date.parse(row.created);
    return {id:row.id, version:row.version, rev:row.rev, title:row.title || row.name, originalTitle:row.name,createdAt:Number.isFinite(createdAt)?createdAt:null,modifiedAt:Number.isFinite(row.modified_at)?row.modified_at*1000:null,sizeBytes:Number.isFinite(row.size)?row.size:null,
      type, pages:row.page_count>0 ? row.page_count+'쪽' : '분량 미확인',
      topic:row.tags?.[0] || '미분류', date:new Date(row.created).toLocaleDateString('ko-KR'),
      status:row.status, reason, local:row.local, trash:row.deleted, body:'',
      note:row.note || '', summary:row.summary || '',summaryState:row.summary_state,
      summaryCompleted:row.summary_completed,summaryTotal:row.summary_total, sub:reason || row.summary || '',
      originalStored:true, color:'sage note', loc:'보관한 원본'};
  }

  function searchLocation(hit,doc){
    if(hit?.doc_id!==doc.id || hit.version!==doc.version || !Number.isInteger(hit.seq) || hit.seq<0)
      return {start:0,page:null};
    const page=doc.type==='PDF' && /^(\d+)쪽$/.exec(hit.locator);
    return {start:hit.seq,page:page?Number(page[1]):null};
  }
  function pdfPreviewUrl(url,page){
    return url+'#toolbar=0&'+(Number.isInteger(page)&&page>0?'page='+page+'&':'')+'view=Fit';
  }

  // Internal locators remain untouched for resolving citations and edits.
  function displayPage(locator){
    if(typeof locator!=='string')return null;
    const m=/^(?:(\d+)\s*(?:쪽|페이지)|슬라이드\s*(\d+))(?=\s|[·,:/]|$)/u.exec(locator.trim());
    const n=m&&Number(m[1]||m[2]);
    return Number.isSafeInteger(n)&&n>0?n+'쪽':null;
  }
  function citationLabel(ref,report,docs){
    const doc=docs.find(d=>d.id===ref.id);
    const name=ref.source_name||doc?.originalTitle||doc?.title||'이름 확인 불가';
    return name;
  }
  function citationSegments(text,count){
    const parts=[],pattern=/(`+)([\s\S]*?)\1|\[([0-9]+)\]/g;let last=0,match;
    while((match=pattern.exec(text))){
      if(match.index>last)parts.push({text:text.slice(last,match.index)});
      const number=Number(match[3]);
      if(match[3]&&number>=1&&number<=count)parts.push({citation:number-1});else parts.push({text:match[0]});
      last=pattern.lastIndex;
    }
    if(last<text.length)parts.push({text:text.slice(last)});
    return parts;
  }

  function createLibraryClient(fetcher) {
    async function request(url, method='GET', body) {
      const headers = {'X-Folio':'1'};
      if (body && !(body instanceof FormData)) {
        headers['Content-Type']='application/json';
        body=JSON.stringify(body);
      }
      let response;
      try {
        response=await fetcher(url,{method,headers,body,cache:'no-store'});
      } catch (error) {
        if (!(error instanceof TypeError)) throw error;
        throw new Error(method==='PATCH'
          ? '서버에 연결하지 못했어요. 연결을 확인한 뒤 다시 저장해 주세요.'
          : '서버에 연결하지 못했어요. 연결을 확인한 뒤 다시 시도해 주세요.', {cause:error});
      }
      if (!response.ok) {
        const data=await response.json().catch(()=>({}));
        const error=new Error(typeof data.detail==='string'?data.detail:'요청을 처리할 수 없습니다.');
        error.status=response.status;
        throw error;
      }
      return response.json();
    }
    const path=id=>'/api/documents/'+encodeURIComponent(id);
    return {
      list:async ()=>(await request('/api/documents')).map(material),
      upload:async file=>{
        const data=new FormData();
        data.append('file',file,file.name);
        return material(await request('/api/documents','POST',data));
      },
      edit:async (id,rev,changes)=>material(await request(path(id),'PATCH',{...changes,rev})),
      purge:(id,rev)=>request(path(id)+'?rev='+rev,'DELETE'),
      search:q=>request('/api/search?q='+encodeURIComponent(q)),
      passages:(id,start=0,limit=24)=>request(path(id)+'/passages?start='+start+'&limit='+limit),
      correctPassages:(id,rev,changes)=>request(path(id)+'/passages','PATCH',{rev,changes}),
      correctPassage:(id,seq,rev,text)=>request(path(id)+'/passages/'+seq,'PATCH',{rev,text}),
      visualPages:id=>request(path(id)+'/visual-pages'),
      analyzeVisualPage:(id,page,request_id)=>request(path(id)+'/visual-pages','POST',{page,request_id}),
      applyVisualPage:(id,requestId,rev)=>request(path(id)+'/visual-pages/'+encodeURIComponent(requestId)+'/apply','POST',{rev}),
      original:id=>path(id)+'/original',
      preview:id=>path(id)+'/preview',
      account:()=>request('/api/account'),
      checkAccount:()=>request('/api/account/check','POST'),
      confirmSettings:()=>request('/api/account/confirm-settings','POST',{credits_disabled:true,reload_disabled:true}),
      connect:()=>request('/api/account/connect','POST'),
      disconnect:()=>request('/api/account/disconnect','POST'),
      reports:()=>request('/api/reports'),
      examQuestions:id=>request('/api/reports/'+encodeURIComponent(id)+'/exam-questions','POST'),
      currentCitation:(id,index)=>request('/api/reports/'+encodeURIComponent(id)+'/citations/'+index+'/current'),
      editReport:(id,rev,changes)=>request('/api/reports/'+encodeURIComponent(id),'PATCH',{...changes,rev}),
      apply:(id,rev,candidate)=>request('/api/reports/'+encodeURIComponent(id)+'/apply/'+encodeURIComponent(candidate)+'?rev='+rev,'POST'),
      selectVariant:(id,rev,variant)=>request('/api/reports/'+encodeURIComponent(id)+'/variants/'+encodeURIComponent(variant)+'?rev='+rev,'POST'),
      purgeReport:(id,rev)=>request('/api/reports/'+encodeURIComponent(id)+'?rev='+rev,'DELETE'),
      submit:input=>request('/api/report-requests','POST',input),
      requests:()=>request('/api/report-requests'),
      run:id=>request('/api/report-requests/'+encodeURIComponent(id)+'/run','POST'),
      retryFinal:(id,request_id)=>request('/api/report-requests/'+encodeURIComponent(id)+'/retry-final','POST',{request_id}),
      removeRequestHistory:id=>request('/api/report-requests/'+encodeURIComponent(id)+'/history','DELETE'),
      cancel:id=>request('/api/report-requests/'+encodeURIComponent(id),'DELETE')
    };
  }
  function uploadDestination(results){
    return results.some(result=>result.active)?'library':'inbox';
  }
  function reportInProgress(status){
    return ['queued','preparing','dispatched'].includes(status);
  }
  function canRemoveRequestHistory(status){
    return ['awaiting_subscription','completed','blocked','failed','interrupted','held','discarded','cancelled_after_dispatch'].includes(status);
  }
  function reportFailureDescription(code){
    return ({review_missing_text:'AI 응답에 검토 내용이 없어요.',review_format:'AI 응답의 검토 내용이나 출처 형식이 올바르지 않아요.',
      review_citation_format:'AI 응답의 출처 형식이 올바르지 않아요.',review_wrong_citations:'AI 응답에 자료에서 확인할 수 없는 출처가 있어요.',
      reduce_too_long:'검토 내용을 합치는 AI 응답이 너무 길어요.',reduce_citation_format:'검토 내용을 합치는 AI 응답의 출처 형식이 올바르지 않아요.',
      review_missing_citations:'AI 응답에 필요한 출처가 빠져 있어요.',response_invalid_json:'AI 응답 형식을 읽을 수 없어요.',
      review_assessment_format:'이전 검토가 새 목적에 맞는지 확인하는 응답을 읽을 수 없어요.',
      final_missing_text:'완성된 문서에 본문이 없어요.',final_format:'완성된 문서의 응답 형식이 올바르지 않아요.',
      final_citation_numbers:'완성된 문서의 인용 번호와 출처 목록이 일치하지 않아요.',
      final_citation_format:'완성된 문서의 출처 형식이 올바르지 않아요.',final_wrong_citations:'완성된 문서에 확인할 수 없는 출처가 있어요.',
      final_missing_citations:'완성된 문서에 선택한 자료의 출처가 빠져 있어요.',
      subscription_limit:'ChatGPT 구독 사용 한도에 도달했어요.',subscription_unavailable:'ChatGPT 로그인이나 구독 권한을 확인해 주세요.',
      ai_request_failed:'ChatGPT가 요청을 처리하지 못했어요. 연결 상태를 확인해 주세요.',ai_response_incomplete:'ChatGPT 응답이 완료되지 않았어요.',
      permission_changed:'자료 전송 권한이나 구독 상태가 바뀌었어요.'})[code] || '상세 원인이 기록되지 않았어요.';
  }
  function reportProgress(request){
    if(request.status==='completed')return {phase:'completed'};
    if(!reportInProgress(request.status))return null;
    const progress=request.progress;
    if(progress?.phase==='review' && Number.isInteger(progress.total) && progress.total>0 &&
       Number.isInteger(progress.completed) && progress.completed>=0 && progress.completed<=progress.total)
      return {phase:'review',completed:progress.completed,total:progress.total};
    if(progress?.phase==='finalizing')return {phase:'finalizing'};
    return {phase:'preparing'};
  }
  function requestStartLabel(state,includedOnly){
    if(!includedOnly)return '';
    return ({interrupted:'이어서 실행',failed:'다시 시도',awaiting_subscription:'정리 시작',blocked:'정리 시작'})[state]||'';
  }
  function aiConnectionLabel(account){
    if(['reconnect','permission_required'].includes(account.state))return 'AI 다시 연결';
    return account.linked?'AI 연결됨':'AI 연결';
  }
  return {material,createLibraryClient,searchLocation,pdfPreviewUrl,displayPage,citationLabel,citationSegments,uploadDestination,reportInProgress,canRemoveRequestHistory,reportProgress,reportFailureDescription,requestStartLabel,aiConnectionLabel};
})();
if(typeof module!=='undefined') module.exports=FolioPersonal;

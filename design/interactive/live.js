// Included inside the app closure so the standalone and Docker views share navigation.
const api = document.documentElement.dataset.folio==='personal'
  ? FolioPersonal.createLibraryClient(window.fetch.bind(window)) : null;
let subscription={linked:false,included_only:false,state:'loading'};
let liveQuery='', foundIds=[], foundHits=new Map(), searchSerial=0, searchTimer, loadSerial=0, pollTimer;
let pendingEdit=null, writing=null, editTimer, requestList=[];
let selectedRequestHistory=[], pendingRequestHistory=[], removingRequestHistory=false;
let bodyNext=0, bodySerial=0, queryMessage='', reportChange=null, reportWriting=null, reportTimer;
let correctionDraft=null;
let formatRequest=null;
let readingTimer=null;
let highlightSelection=null;
let examBusy=false;

function examPanel(r){
  const questions=r.exam_questions||[];
  return '<article class="document"><div class="document-header"><h2>예상 문제</h2></div>'+
    '<p class="hint">정리 목적과 제공한 자료를 바탕으로 만든 연습 문제입니다.</p>'+
    '<button class="btn primary" data-action="generate-exam" '+(examBusy?'disabled':'')+'>'+(examBusy?'문제를 만들고 있어요…':questions.length?'새 문제 만들기':'예상 문제 만들기')+'</button>'+
    questions.map((q,i)=>'<section class="exam-question"><h3>'+(i+1)+'. '+esc(q.question)+'</h3><details><summary>정답 보기</summary><p>'+esc(q.answer)+'</p><p class="hint">참고 자료 '+q.sources.map(n=>'['+n+']').join(' ')+'</p></details></section>').join('')+'</article>';
}

document.addEventListener('pointerdown',event=>{
  if(!event.target.closest('[data-action="highlight-add"]'))return;
  const target=$('#report-reading'),current=report();
  highlightSelection=target&&current?{reportId:current.id,range:FolioHighlights.selection(target,window.getSelection())}:null;
  if(highlightSelection?.range)event.preventDefault();
});
document.addEventListener('keydown',event=>{
  if((event.key==='Enter'||event.key===' ')&&event.target.matches('.study-highlight')){event.preventDefault();event.target.click();}
});

function showFormatPicker(){
  formatRequest=null;
  const r=report(),variants=r?.variants||[];
  const label=v=>v.format==='original'?'기본 정리':M.reportFormats.find(f=>f.id===v.format)?.title||'정리 문서';
  const saved=variants.length?'<div class="saved-formats"><h4>저장된 정리 형태</h4>'+variants.map(v=>{const current=v.id===r.active_variant,action=current?'closemodal':v.reviewed?'switch-variant':'preview-variant';return '<button class="saved-format" data-action="'+action+'" data-id="'+esc(v.id)+'"><span>'+esc(label(v))+' <small>'+(v.reviewed?'저장됨':'후보')+'</small></span><span>'+(current?'현재 보기':v.reviewed?'바로 전환':'내용 확인 · 전환')+'</span></button>';}).join('')+'</div>':'<p class="hint">새 형태가 완성되면 기본 정리와 함께 이곳에 보관됩니다.</p>';
  const options=M.reportFormats.map((f,i)=>`<label class="format-option"><input type="radio" name="report-format" value="${esc(f.id)}" ${i===0?'checked':''}><span><b>${esc(f.title)}</b><small>${esc(f.description)}</small></span></label>`).join('');
  openModal(modalHead('정리 형태 선택')+saved+'<h4>새 형태 만들기</h4><p class="desc">AI가 현재 문서와 원본 자료를 바탕으로 새 후보를 만듭니다. 적용하기 전까지 현재 문서는 유지됩니다.</p><fieldset class="format-options"><legend class="sr-only">새로 만들 정리 형태</legend>'+options+'</fieldset><p class="hint">새 형태를 만들 때 구독 사용량을 사용할 수 있습니다. 저장된 형태로 전환할 때는 AI를 호출하지 않습니다.</p><div class="modalfoot"><button class="btn" data-action="closemodal">닫기</button><button class="btn primary" data-action="submit-format">선택한 형태로 다시 정리</button></div>',true);
}

function previewVariant(id){
  const r=report(),v=r?.variants?.find(x=>x.id===id);
  if(!v){toast('저장된 형태를 찾을 수 없어요.');return;}
  if(id===r.active_variant){closeModal();return;}
  const label=v.format==='original'?'기본 정리':M.reportFormats.find(f=>f.id===v.format)?.title||'정리 문서';
  openModal(modalHead(label+' · 저장된 형태')+'<p class="desc">전환해도 현재 문서의 편집 내용과 출처는 별도로 보관됩니다.</p><div class="compare"><div><b>현재 내용</b><pre>'+esc(r.text||'(빈 문서)')+'</pre></div><div><b>선택한 내용</b><pre>'+esc(v.content?.text||'(빈 문서)')+'</pre></div></div><div class="modalfoot"><button class="btn" data-action="choose-format">목록으로</button><button class="btn primary" data-action="switch-variant" data-id="'+esc(id)+'">이 형태로 전환</button></div>',true);
}

function reportReading(r){
  const refs=api?(r.citations||[]):r.ids.map(id=>({id,locator:find(id)?.loc}));
  const shown=new Set();
  return FolioMarkdown.render(marked,r.text||'',refs.length,index=>{
    let figures='';
    if(!shown.has(index)){shown.add(index);figures=(r.figures||[]).map((f,i)=>f.citation===index+1?FolioFigures.render(f,i,r.id):'').join('');}
    return '<button class="inline-citation" data-action="'+(api?'citation':'source')+'" data-id="'+(api?index:esc(refs[index].id))+'" title="'+esc(FolioPersonal.citationLabel(refs[index],r,s.docs))+'">['+(index+1)+'] '+esc(FolioPersonal.citationLabel(refs[index],r,s.docs))+'</button>'+figures;
  });
}
function paintReportHighlights(){
  const r=report(),target=$('#report-reading');if(!r||!target)return;
  target.innerHTML=reportReading(r);
  const rows=r.highlights||[],resolved=FolioHighlights.apply(target,rows),status=$('#highlight-status'),clear=$('[data-action="highlight-clear"]');
  if(status)status.textContent=rows.length!==resolved.length?'본문이 바뀌어 위치를 확인할 수 없는 표시가 '+(rows.length-resolved.length)+'개 있습니다.':(rows.length?'형광펜 '+rows.length+'개 · 표시를 누르면 해제됩니다.':'텍스트를 선택한 뒤 형광펜을 누르세요.');
  if(clear)clear.disabled=rows.length===0;
}
async function setHighlights(rows){
  const r=report();if(!r)return;
  if(api)Object.assign(r,await api.editReport(r.id,r.revision,{highlights:rows}));
  else{r.highlights=rows;r.revision++;save();}
  paintReportHighlights();
}
async function handleHighlightAction(action,id){
  const r=report(),target=$('#report-reading');if(!r||!target)return;
  const rows=r.highlights||[];
  if(action==='highlight-clear'){
    openModal(modalHead('형광펜을 모두 지울까요?')+'<p class="desc">현재 정리 형태의 형광펜 표시만 지워집니다.</p><div class="modalfoot"><button class="btn" data-action="closemodal">취소</button><button class="btn danger" data-action="highlight-clear-confirm">모두 지우기</button></div>');return;
  }
  if(action==='highlight-clear-confirm'){await setHighlights([]);closeModal();toast('형광펜 표시를 지웠어요.');return;}
  if(action==='highlight-remove'){await setHighlights(rows.filter(x=>x.id!==id));toast('형광펜 표시를 해제했어요.');return;}
  const chosen=highlightSelection?.reportId===r.id?highlightSelection.range:FolioHighlights.selection(target,window.getSelection());
  highlightSelection=null;
  if(!chosen){toast('정리 내용에서 표시할 글자를 먼저 선택해 주세요.');return;}
  const full=FolioHighlights.text(target),resolved=FolioHighlights.resolve(full,rows);
  if(full.slice(chosen.start,chosen.end)!==chosen.quote){toast('내용이 바뀌었어요. 다시 선택해 주세요.');return;}
  if(resolved.length!==rows.length){toast('위치를 확인할 수 없는 기존 표시를 먼저 지워 주세요.');return;}
  if(resolved.some(x=>chosen.start<x.end&&chosen.end>x.start)){toast('이미 표시된 부분과 겹칩니다.');return;}
  if(rows.length>=500){toast('한 정리 형태에 형광펜은 500개까지 표시할 수 있어요.');return;}
  await setHighlights([...resolved,{id:crypto.randomUUID(),...chosen}]);window.getSelection()?.removeAllRanges();toast('형광펜을 표시했어요.');
}
function updateReadingPreview(text){
  clearTimeout(readingTimer);
  const current=report(),target=$('#report-reading');
  if(!current||!target)return;
  readingTimer=setTimeout(()=>{if(report()?.id===current.id&&target===$('#report-reading')){target.innerHTML=reportReading({...report(),text});const rows=report().highlights||[],resolved=FolioHighlights.apply(target,rows),status=$('#highlight-status');if(status)status.textContent=rows.length!==resolved.length?'본문이 바뀌어 위치를 확인할 수 없는 표시가 '+(rows.length-resolved.length)+'개 있습니다.':(rows.length?'형광펜 '+rows.length+'개 · 표시를 누르면 해제됩니다.':'텍스트를 선택한 뒤 형광펜을 누르세요.');}},250);
}

function message(error){return error.message || '서버에 연결할 수 없어요.';}
function storeRow(doc){
  const index=s.docs.findIndex(item=>item.id===doc.id);
  if(index<0)s.docs.unshift(doc);
  else s.docs[index]=doc;
}
function documentStatus(d){
  return ({queued:'판독 대기',working:'판독 중',attention:'확인 필요',partial:'일부 판독'})[d.status]
    || '검색 준비';
}
function summaryBadge(d){
  if(!api||d.trash)return '';
  const labels={pending:subscription.included_only?'AI 요약 대기':'AI 연결 대기',
    working:'AI 요약 중',analyzing:'AI 요약 중',stopped:'요약 정지됨'};
  const label=labels[d.summaryState];
  return label?'<span class="tag '+(d.summaryState==='stopped'?'warn':'analysis-progress')+'">'+label+'</span>':'';
}
function materialProgress(d){
  if(!api||d.trash)return '';
  if(d.summaryState==='stopped')return '<div class="material-progress stopped" role="status">요약 정지됨</div>';
  if(d.summaryState==='pending')return '<div class="material-progress" role="status"><span>'+(subscription.included_only?'AI 요약 대기 중':'AI 연결 대기 중')+'</span><progress aria-label="AI 요약 대기 중" value="0" max="100"></progress></div>';
  if(['working','analyzing'].includes(d.summaryState)){
    const valid=Number.isInteger(d.summaryTotal)&&d.summaryTotal>0&&Number.isInteger(d.summaryCompleted);
    if(valid){
      const percent=Math.min(95,Math.max(0,Math.round(d.summaryCompleted/d.summaryTotal*95)));
      return '<div class="material-progress" role="status"><span>AI 요약 중 · 약 '+percent+'%</span><progress aria-label="AI 요약 진행률" value="'+percent+'" max="100"></progress></div>';
    }
    return '<div class="material-progress" role="status"><span>AI 요약 준비 중</span><progress aria-label="AI 요약 준비 중"></progress></div>';
  }
  if(d.status==='working')return '<div class="material-progress" role="status"><span>본문 판독 중</span><progress aria-label="본문 판독 중"></progress></div>';
  if(d.status==='queued')return '<div class="material-progress" role="status"><span>본문 판독 대기 중</span><progress aria-label="본문 판독 대기 중" value="0" max="100"></progress></div>';
  if(d.summaryState==='done'&&['partial','attention'].includes(d.status))
    return '<div class="material-progress" role="status"><span>AI 요약 완료 · 판독 내용 확인 필요</span><progress aria-label="AI 요약 완료" value="100" max="100"></progress></div>';
  return '';
}
function summaryStatus(doc){
  if(!doc||doc.trash||['attention','queued','working'].includes(doc.status))return '';
  if(doc.summaryState==='pending')return subscription.included_only?'자동 요약 대기 중':'ChatGPT 구독 권한 확인 후 자동으로 요약합니다.';
  if(['working','analyzing'].includes(doc.summaryState))return '원본과 판독 본문을 검토하고 있어요.';
  if(doc.summaryState==='stopped')return '자동 요약을 완료하지 못했어요.';
  return '';
}
function redrawSearch(){
  if(route!=='library'||!$('#cards'))return;
  const docs=filtered();
  $('#cards').innerHTML=searchResults(docs);
  $('#resultcount').textContent=queryMessage?'':searchCount(docs);
  updateSelectVisible(docs);
}
function searchServer(){
  const q=query.trim(), ticket=++searchSerial;
  clearTimeout(searchTimer);
  liveQuery=q; foundIds=[];foundHits.clear();queryMessage=q?'검색 중…':'';
  redrawSearch();
  if(!q)return;
  searchTimer=setTimeout(async ()=>{
    try{
      const hits=await api.search(q);
      if(ticket!==searchSerial)return;
      foundIds=hits.map(h=>h.doc_id);foundHits=new Map(hits.map(h=>[h.doc_id,h]));
      queryMessage='';
    }catch(error){if(ticket!==searchSerial)return;queryMessage=message(error);}
    redrawSearch();
  },180);
}
async function refreshLive(){
  const ticket=++loadSerial;
  clearTimeout(pollTimer);
  try{
    const [rows,requests,account]=await Promise.all([api.list(),api.requests(),api.account()]);
    const reports=await api.reports();
    if(ticket!==loadSerial)return;
    requestList=requests;
    subscription=account;
    s.reports=reports.map(r=>reportChange?.id===r.id?s.reports.find(old=>old.id===r.id)||r:r);
    // Don't replace the revision beneath an open editor or disrupt an active search input.
    let pendingVisibleSummary=false;
    s.docs=rows.map(d=>{
      const open=drawerId===d.id&&find(d.id);
      if(!open)return d;
      const status=$('#source-summary-status');
      if(status)status.textContent=summaryStatus(d);
      const summary=$('#source-summary');
      if(summary&&d.summaryState==='done'&&d.rev>open.rev&&d.title===open.title&&d.note===open.note){
        if(pendingEdit||writing||document.activeElement===summary){
          pendingVisibleSummary=true;
        }else{
          summary.value=d.summary;
          return d;
        }
      }
      return open;
    });
    s.selected=s.selected.filter(id=>find(id)&&!find(id).trash);
    if(!drawerId && !['search','editorarea','quick-note'].includes(document.activeElement?.id))render();
    else {
      redrawSearch();
      const panel=$('#request-panel');
      if(panel)panel.outerHTML=requestPanel();
    }
    if(draft && $('#purposeinput'))refreshInstructions();
    if(route==='library' && query.trim())searchServer();
    if(pendingVisibleSummary || rows.some(d=>['queued','working'].includes(d.status) ||
       ['working','analyzing'].includes(d.summaryState) ||
       (d.summaryState==='pending'&&['ready','partial'].includes(d.status)&&subscription.included_only&&!d.trash)) ||
       requests.some(r=>FolioPersonal.reportInProgress(r.status)))pollTimer=setTimeout(refreshLive,1500);
  }catch(error){
    if(ticket!==loadSerial)return;
    toast('자료실을 불러오지 못했어요. '+message(error));
    pollTimer=setTimeout(refreshLive,5000);
  }
}
// Discover requests started or completed elsewhere even when this tab had no
// active work. Fetch a full snapshot only when the request list has changed.
let requestWatchInFlight=false;
async function watchRequestChanges(){
  if(!api||document.hidden||requestWatchInFlight)return;
  requestWatchInFlight=true;
  try{
    const requests=await api.requests();
    if(JSON.stringify(requests)!==JSON.stringify(requestList))await refreshLive();
  }catch{} // An existing refresh reports failures and performs its own retry.
  finally{requestWatchInFlight=false;}
}
if(api){
  setInterval(watchRequestChanges,5000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)watchRequestChanges();});
  window.addEventListener('focus',watchRequestChanges);
}
// Categories may settle just after the last file becomes ready. Refresh only
// when a category changed, keeping the current inputs and selection intact.
async function watchCategoryChanges(){
  if(!api||document.hidden||drawerId||!['library','map'].includes(route)||['search','editorarea','quick-note'].includes(document.activeElement?.id))return;
  try{
    const rows=await api.list();
    if(rows.some(row=>{const old=find(row.id);return old&&(old.topic!==row.topic||old.status!==row.status||old.summaryState!==row.summaryState||old.summaryCompleted!==row.summaryCompleted||old.summaryTotal!==row.summaryTotal);}))await refreshLive();
  }catch{} // The normal refresh path reports connection problems.
}
if(api)setInterval(watchCategoryChanges,5000);
async function uploadLive(files, instructions=false){
  const current=draft, results=[];
  const progress=instructions?$('#instruction-upload-status'):null;
  if(progress)progress.textContent='기준 파일을 보관하고 있어요.';
  let uploadProgress=null;
  if(!instructions){openModal(modalHead('파일 보관 중')+'<p id="upload-progress" class="desc">원본을 개인 자료실로 옮기고 있어요.</p>');uploadProgress=$('#upload-progress');}
  for(const file of files){
    try{
      const doc=await api.upload(file);
      storeRow(doc);
      results.push({name:file.name,id:doc.id,label:doc.trash?'같은 원본이 휴지통에 있습니다.':documentStatus(doc),active:!doc.trash});
    }catch(error){results.push({name:file.name,label:message(error)});}
  }
  if(instructions){
    if(draft===current){
      current.instructionIds=[...new Set([...current.instructionIds,...results.filter(x=>x.active).map(x=>x.id)])];
      purposeModal();
      $('#instruction-upload-status').textContent=results.map(x=>x.name+' · '+x.label).join(' / ');
    }
  }else{
    route=FolioPersonal.uploadDestination(results);
    if(route==='library'){topic='전체';query='';filter='전체 형식';}
    render();
    if(uploadProgress?.isConnected)closeModal();
    const failed=results.filter(r=>!r.active);
    if(failed.length)openModal(modalHead('파일을 보관하지 못했어요')+'<div class="bulk-list">'+failed.map(r=>'<p><b>'+esc(r.name)+'</b> · '+esc(r.label)+'</p>').join('')+'</div><div class="modalfoot"><button class="btn primary" data-action="closemodal">확인</button></div>');
  }
  await refreshLive();
}
function markEdit(text,problem=''){
  if($('#source-save-status'))$('#source-save-status').textContent=text;
  if($('#source-error')){
    $('#source-error').textContent=problem;
    if(problem){
      const retry=document.createElement('button');
      retry.className='btn'; retry.dataset.action='retry-save'; retry.textContent='다시 저장';
      const reload=document.createElement('button');
      reload.className='btn';reload.dataset.action='discard-edit';reload.textContent='내 변경을 버리고 다시 열기';
      $('#source-error').append(retry,reload);
    }
  }
}
function queueEdit(){
  const d=find(drawerId);
  if(!d)return;
  clearTimeout(editTimer);
  const fields={title:$('#source-title').value.trim(),summary:$('#source-summary').value,
    note:$('#source-note').value};
  pendingEdit={id:d.id,fields};
  if(!fields.title){markEdit('제목이 필요해요');return;}
  markEdit('저장 중…');
  editTimer=setTimeout(flushEdit,450);
}
async function flushEdit(){
  clearTimeout(editTimer);
  if(writing)return writing;
  writing=(async ()=>{
    while(pendingEdit){
      const task=pendingEdit, d=find(task.id);
      if(!task.fields.title){markEdit('제목이 필요해요');return false;}
      try{
        const changes=Object.fromEntries(Object.entries(task.fields).filter(([key,v])=>d[key]!==v));
        if(Object.keys(changes).length)storeRow(await api.edit(d.id,d.rev,changes));
        if(pendingEdit===task)pendingEdit=null;
      }catch(error){markEdit('저장되지 않음',message(error));return false;}
    }
    markEdit('저장됨');
    return true;
  })();
  try{return await writing;}finally{writing=null;}
}
async function liveBody(id,more=false,start=0){
  const target=$('#live-body');
  if(!target)return;
  const ticket=++bodySerial;
  if(!more){bodyNext=start;target.textContent='본문을 불러오고 있어요.';}
  try{
    const rows=await api.passages(id,bodyNext);
    if(ticket!==bodySerial||target!==$('#live-body'))return;
    if(!more || target.dataset.loadError==='1'){target.replaceChildren();delete target.dataset.loadError;}
    const tabular=['CSV','TSV','XLSX'].includes(find(id)?.type);
    for(const row of rows){
      const key=tabular&&/^(.*)![A-Z]+([0-9]+)$/.exec(row.locator);
      const rowKey=key&&JSON.stringify([key[1],key[2]]);
      const previous=target.lastElementChild;
      if(rowKey&&previous?.dataset.tableRow===rowKey){
        previous.append(document.createTextNode(' · '+row.text));
        continue;
      }
      const p=document.createElement('p');
      if(rowKey)p.dataset.tableRow=rowKey;
      p.append(document.createTextNode(row.text));
      target.append(p);
    }
    if(!target.childNodes.length)target.textContent='판독된 본문이 없습니다.';
    if(rows.length)bodyNext=rows.at(-1).seq+1;
    $('#more-body').hidden=rows.length<24;
  }catch(error){if(ticket===bodySerial&&target===$('#live-body')){if(!more){target.textContent='본문을 불러오지 못했어요.';target.dataset.loadError='1';}toast(message(error));$('#more-body').hidden=false;}}
}
function originalLive(id,target){
  const doc=find(id), link=document.createElement('a');
  const hit=route==='library'&&query.trim()===liveQuery&&query.trim()?foundHits.get(id):null;
  const location=FolioPersonal.searchLocation(hit,doc);
  link.href=api.original(id);link.className='btn';link.textContent='원본 파일 내려받기';
  target.replaceChildren(link);
  const textTypes=['TXT','MD','LOG','SRT','VTT','JSON','C','H','CC','CPP','CXX','HPP','HXX','PY','JAVA','JS','JSX','TS','TSX','CSS','HTML','SQL','SH','PS1','XML','YAML','YML','INI','TOML'];
  if(textTypes.includes(doc.type)){
    const body=document.createElement('pre');
    body.className='original-text';
    body.textContent='원본을 불러오고 있어요.';
    target.prepend(body);
    fetch(api.original(id)).then(response=>{
      if(!response.ok)throw Error();
      return response.arrayBuffer();
    }).then(buffer=>{
      if(!body.isConnected)return;
      const bytes=new Uint8Array(buffer);
      let decoder;
      if(bytes[0]===255&&bytes[1]===254)decoder=new TextDecoder('utf-16le');
      else if(bytes[0]===254&&bytes[1]===255)decoder=new TextDecoder('utf-16be');
      else{
        try{body.textContent=new TextDecoder('utf-8',{fatal:true}).decode(bytes);return;}
        catch{decoder=new TextDecoder('euc-kr');}
      }
      body.textContent=decoder.decode(bytes);
    }).catch(()=>{if(body.isConnected)body.textContent='원본 내용을 불러오지 못했어요.';});
  }
  if(['PDF','PNG','JPEG','JPG','GIF','WEBP'].includes(doc.type)){
    const view=document.createElement(doc.type==='PDF'?'iframe':'img');
    view.title='원본 미리보기';view.className='original-preview';view.src=doc.type==='PDF'?FolioPersonal.pdfPreviewUrl(api.preview(id),location.page):api.preview(id);
    target.prepend(view);
  }
}

async function refreshVisual(id){
  const target=$('#visual-results');
  if(!target)return;
  try{
    const rows=await api.visualPages(id);
    if(target!==$('#visual-results')||drawerId!==id)return;
    target.innerHTML=rows.map(row=>{
      const labels={preparing:'분석 준비 중',dispatched:'전송 후 결과 확인 중',
        proposed:'결과 확인',applied:'본문에 반영됨',unknown:'전송 후 결과를 확인하지 못했어요. 자동으로 다시 보내지 않았습니다.',
        failed:'전송 전 분석 실패',discarded:'자료가 변경되어 결과를 반영할 수 없어요.'};
      const content=row.description?'<p><b>이미지 해석</b><br>'+esc(row.description)+'</p>':'';
      const ocr=row.ocr?'<details><summary>인식한 글자</summary><p>'+esc(row.ocr)+'</p></details>':
        ['proposed','applied'].includes(row.state)?'<p>이 쪽에서 인식한 글자가 없어요.</p>':'';
      const action=row.state==='proposed'?'<button class="btn" data-action="apply-visual" data-id="'+esc(row.id)+'">본문에 반영</button>':'';
      return '<article><b>'+esc(labels[row.state]||'상태 확인')+'</b>'+ocr+content+action+'</article>';
    }).join('');
  }catch(error){if(target===$('#visual-results'))target.textContent=message(error);}
}
function rememberReportEdit(){
  const r=report();
  reportChange={id:r.id,text:$('#editorarea').value};
  $('#savestatus').textContent='저장 중…';
  clearTimeout(reportTimer);
  reportTimer=setTimeout(flushReport,450);
}
async function flushReport(){
  clearTimeout(reportTimer);
  if(reportWriting)return reportWriting;
  reportWriting=(async()=>{
    while(reportChange){
      const task=reportChange, r=s.reports.find(item=>item.id===task.id);
      try{
        Object.assign(r,await api.editReport(r.id,r.revision,{text:task.text}));
        if(reportChange===task) reportChange=null;
      }catch(error){if($('#savestatus')){const state=$('#savestatus');state.textContent='저장 실패 · '+message(error);const reload=document.createElement('button');reload.className='btn';reload.dataset.action='reload-report';reload.textContent='내 변경을 버리고 다시 열기';state.append(reload);}return false;}
    }
    if($('#savestatus'))$('#savestatus').textContent='저장됨';
    return true;
  })();
  try{return await reportWriting;}finally{reportWriting=null;}
}
function correctionRow(row){
  const size=Math.max(3,Math.min(14,row.text.split('\n').length+1));
  const hasOriginal=typeof row.original_text==='string'&&row.original_text!==row.text;
  const history=hasOriginal
    ? '<details class="correction-history"><summary>처음 판독한 내용</summary>'+
      '<div class="correction-original">'+esc(row.original_text||'처음 판독한 글자가 없습니다.')+'</div></details>'
    : '';
  return '<div class="correction-row"><textarea class="textarea" aria-label="본문" data-correction-seq="'+
    row.seq+'" rows="'+size+'">'+esc(row.text)+'</textarea>'+history+'</div>';
}
async function liveAction(action,id,button){
  if(action==='exam-view'){
    if(reportChange&&!await flushReport())return true;
    examView=true;render();return true;
  }
  if(action==='exam-back'){examView=false;render();return true;}
  if(action==='generate-exam'){
    if(examBusy)return true;
    const current=report();
    if(!current)return true;
    examBusy=true;button.disabled=true;button.textContent='문제를 만들고 있어요…';
    try{
      const result=await api.examQuestions(current.id);
      const index=s.reports.findIndex(item=>item.id===current.id);
      if(index>=0)s.reports[index]=result;
      examBusy=false;
      if(route==='editor'&&reportId===current.id&&examView)render();
      toast('예상 문제를 만들었어요.');
    }finally{examBusy=false;if(button.isConnected){button.disabled=false;button.textContent='예상 문제 만들기';}}
    return true;
  }
  if(action==='open-ai'){
    showAccountModal();
    return true;
  }
  if(action==='analyze-visual'){
    const doc=find(drawerId),page=Number($('#visual-page').value);
    if(!doc||!Number.isInteger(page)||page<1){toast('쪽 번호를 확인해 주세요.');return true;}
    if(!await flushEdit())return true;
    button.disabled=true;
    try{
      await api.analyzeVisualPage(doc.id,page,crypto.randomUUID());
      await refreshVisual(doc.id);
    }finally{button.disabled=false;}
    return true;
  }
  if(action==='apply-visual'){
    const doc=find(drawerId);
    if(!doc||!await flushEdit())return true;
    button.disabled=true;
    try{
      const result=await api.applyVisualPage(doc.id,id,doc.rev);
      doc.rev=result.rev;
      await refreshVisual(doc.id);
      await liveBody(doc.id,false,0);
      toast('이미지 해석을 본문에 반영했어요.');
    }finally{button.disabled=false;}
    return true;
  }
  if(action==='edit-all-body'){
    if(!await flushEdit())return true;
    const doc=find(drawerId);if(!doc||doc.trash)return true;
    const revision=doc.rev,id=doc.id;correctionDraft={id,revision,rows:[]};
    openModal(modalHead('전체 본문 교정')+'<p class="hint">전체 내용을 불러오고 있어요.</p><div id="all-correction-loading" role="status"></div>',true);
    const marker=$('#all-correction-loading');let start=0,rows=[];
    try{
      while(true){const batch=await api.passages(id,start,200);if(marker!==$('#all-correction-loading'))return true;rows.push(...batch);marker.textContent=rows.length+'개 구간 불러옴';if(batch.length<200)break;start=batch.at(-1).seq+1;}
      const current=(await api.list()).find(d=>d.id===id);if(!current||current.rev!==revision)throw Error('자료가 변경됐어요. 다시 열어 주세요.');
      if(marker!==$('#all-correction-loading'))return true;correctionDraft={id,revision,rows};
      openModal(modalHead('전체 본문 교정')+'<p class="hint">원본은 그대로 보관됩니다. 아래 내용을 이어서 수정한 뒤 한 번에 저장하세요.</p><div class="all-corrections">'+rows.map(correctionRow).join('')+'</div><div class="modalfoot"><button class="btn" data-action="closemodal">취소</button><button class="btn primary" data-action="save-all-correction">전체 저장</button></div>',true);
    }catch(error){if(marker===$('#all-correction-loading'))marker.textContent=message(error);}
    return true;
  }
  if(action==='save-all-correction'){
    const draft=correctionDraft;if(!draft?.rows)return true;
    const original=new Map(draft.rows.map(row=>[row.seq,row.text]));
    const changes=[...document.querySelectorAll('[data-correction-seq]')].map(el=>({seq:Number(el.dataset.correctionSeq),text:el.value})).filter(x=>original.get(x.seq)!==x.text);
    if(!changes.length){correctionDraft=null;closeModal();return true;}
    button.disabled=true;try{
      if(!await flushEdit())return true;
      const updated=await api.correctPassages(draft.id,draft.revision,changes);const doc=find(draft.id);if(doc)doc.rev=updated.rev;
      correctionDraft=null;closeModal();if(drawerId===draft.id)await liveBody(draft.id,false,0);await refreshLive();toast('교정한 본문을 저장했어요.');
    }finally{button.disabled=false;}return true;
  }
  if(action==='save-correction'){
    const draft=correctionDraft;
    if(!draft)return true;
    button.disabled=true;
    try{
      if(!await flushEdit())return true;
      const updated=await api.correctPassage(draft.id,draft.seq,draft.revision,$('#correction-text').value);
      const doc=find(draft.id);
      if(doc)doc.rev=updated.rev;
      correctionDraft=null;closeModal();
      if(drawerId===draft.id)await liveBody(draft.id,false,draft.start);
      await refreshLive();toast('교정한 본문을 저장했어요.');
    }finally{button.disabled=false;}
    return true;
  }
  if(action==='reload-report'){reportChange=null;clearTimeout(reportTimer);await refreshLive();render();return true;}
  if(reportChange && !await flushReport())return true;
  switch(action){
    case 'highlight-add':case 'highlight-remove':case 'highlight-clear':case 'highlight-clear-confirm':
      await handleHighlightAction(action,id);break;
    case 'choose-format':showFormatPicker();break;
    case 'preview-variant':previewVariant(id);break;
    case 'switch-variant':{
      const r=report();button.disabled=true;
      try{Object.assign(r,await api.selectVariant(r.id,r.revision,id));closeModal();render();toast('저장된 정리 형태로 전환했어요.');}finally{button.disabled=false;}
      break;
    }
    case 'submit-format':{
      const r=report(), format=$('input[name="report-format"]:checked')?.value;
      if(!r||!M.reportFormats.some(f=>f.id===format)){toast('정리 형태를 선택해 주세요.');break;}
      if(!subscription.included_only){toast('AI 연결과 구독 권한을 먼저 확인해 주세요.');break;}
      const fingerprint=JSON.stringify([r.id,r.revision,format]);
      if(!formatRequest||formatRequest.fingerprint!==fingerprint)formatRequest={fingerprint,id:crypto.randomUUID()};
      button.disabled=true;
      try{
        await api.submit({request_id:formatRequest.id,title:r.title,purpose:r.purpose,target:r.id,base:r.revision,
          sources:r.ids,instructions:r.instructionIds||[],instruction_text:r.instruction_text||'',report_format:format});
        await api.run(formatRequest.id);
        closeModal();route='library';await refreshLive();
        toast('선택한 형태의 정리 후보를 만들고 있어요.');
      }finally{button.disabled=false;}
      break;
    }
    case 'quicknote':{
      const value=$('#quick-note').value.trim();
      if(!value){toast('보관할 메모를 적어 주세요.');break;}
      await uploadLive([new File([value],value.slice(0,40).replace(/[\/\\\r\n]/g,' ')+'.txt',{type:'text/plain'})]);
      break;
    }
    case 'first-body':await liveBody(drawerId);button.hidden=true;break;
    case 'more-body': await liveBody(drawerId,true);break;
    case 'retry-save': await flushEdit();break;
    case 'discard-edit':{
      const rows=await api.list(), row=rows.find(d=>d.id===drawerId);
      if(!row)throw Error('자료를 찾을 수 없어요.');
      pendingEdit=null;clearTimeout(editTimer);storeRow(row);source(row.id);break;
    }
    case 'retryextract': storeRow(await api.edit(id,find(id).rev,{retry:true}));source(id);await refreshLive();break;
    case 'confirmbulk':{
      if(!await flushEdit())break;
      const errors=[];
      for(const key of pendingTrash){
        try{storeRow(await api.edit(key,find(key).rev,{deleted:true}));s.selected=s.selected.filter(x=>x!==key);}
        catch(error){errors.push(message(error));}
      }
      if(find(drawerId)?.trash){drawerId=null;sourceReturn=null;$('#drawer').replaceChildren();}
      pendingTrash=[];closeModal();toast(errors.length?errors.join(' / '):'휴지통으로 이동했어요.');await refreshLive();break;
    }
    case 'restore':if(!find(id)){const r=s.reports.find(r=>r.id===id);await api.editReport(id,r.revision,{trash:false});await refreshLive();break;}storeRow(await api.edit(id,find(id).rev,{deleted:false}));if(drawerId===id)closeSource();await refreshLive();break;
    case 'permanent':if(!find(id)){const r=s.reports.find(r=>r.id===id);await api.purgeReport(id,r.revision);closeModal();await refreshLive();break;}await api.purge(id,find(id).rev);s.docs=s.docs.filter(d=>d.id!==id);closeModal();await refreshLive();break;
    case 'confirmcategorydelete':
    case 'trashreport':{
      const r=action==='trashreport'?report():s.reports.find(item=>item.id===id);
      await api.editReport(r.id,r.revision,{trash:true});
      if(topic==='report:'+r.id)topic='전체';
      if(action==='trashreport')goBackToStructure();else closeModal();
      await refreshLive();break;
    }
    case 'applycandidate':{
      const r=report();Object.assign(r,await api.apply(r.id,r.revision,r.candidate.request_id));delete r.candidate;closeModal();await refreshLive();break;
    }
    case 'citation':
    case 'citation-source':{
      const r=report(),index=Number(id);if(!r?.citations?.[index]){toast('출처를 찾을 수 없어요.');break;}
      const ref=await api.currentCitation(r.id,index);if(report()?.id!==r.id)break;r.citations[index]=ref;
      const current=ref.current||{status:'unavailable'},doc=find(ref.id);
      if(current.status==='unavailable'){
        openModal(modalHead(FolioPersonal.citationLabel(ref,r,s.docs))+'<p class="citation-warning">현재 자료에서 원문 위치를 확인할 수 없어요. 정리 당시 발췌를 확인하거나 다시 정리해 주세요.</p><p class="hint">정리 당시 참조한 원문 발췌</p><p style="white-space:pre-wrap">'+esc(ref.quote||'')+'</p><div class="modalfoot"><button class="btn" data-action="closemodal">닫기</button></div>');break;
      }
      if(!doc||doc.trash){toast('보관된 자료를 찾을 수 없어요.');break;}
      if(doc.version!==ref.version||!Number.isInteger(current.seq)){toast('현재 원문 위치를 확인할 수 없어요. 출처를 다시 확인해 주세요.');break;}
      const rows=await api.passages(ref.id,current.seq);
      const target=rows.find(row=>row.seq===current.seq);
      if(!target||target.locator!==current.locator||target.text!==current.text){toast('자료가 다시 변경됐어요. 출처를 다시 열어 확인해 주세요.');break;}
      closeModal();source(ref.id);await liveBody(ref.id,false,current.seq);
      const page=/^(\d+)쪽/.exec(current.locator||''),frame=$('#original-file iframe');
      if(page&&frame)frame.src=FolioPersonal.pdfPreviewUrl(api.preview(ref.id),Number(page[1]));
      if(current.status==='changed')toast('자료 본문이 수정됐어요. 정리 내용이 현재 자료와 맞는지 확인하세요.');
      break;
    }
    case 'generate':{
      if(!await flushEdit())break;
      const fingerprint=JSON.stringify([draft.title,draft.purpose,draft.instructionText,draft.ids,draft.instructionIds,draft.existing]);
      if(draft.fingerprint!==fingerprint){draft.requestId=crypto.randomUUID();draft.fingerprint=fingerprint;}
      await api.submit({request_id:draft.requestId,title:draft.title,purpose:draft.purpose,target:draft.existing||null,base:draft.existing?report().revision:null,
        sources:draft.ids,instructions:draft.instructionIds,instruction_text:draft.instructionText});
      if(drawerId){drawerId=null;sourceReturn=null;$('#drawer').replaceChildren();}
      s.selected=[];closeModal();route='library';await refreshLive();
      toast('정리 요청을 보관했어요. 검색 탭에서 진행 상태를 확인하세요.');
      break;
    }
    case 'accountcheck':{
      button.disabled=true;
      try{
        const fromModal=!!button.closest('#modal');
        subscription=await api.checkAccount();
        render();
        if(fromModal)showAccountModal();
      }
      finally{button.disabled=false;}
      break;
    }
    case 'confirm-cost-settings':{
      button.disabled=true;
      try{
        subscription=await api.confirmSettings();
        render();
        showAccountModal();
      }finally{button.disabled=false;}
      break;
    }
    case 'review-retry-request':{
      const previous=requestList.find(r=>r.request_id===id);
      if(!previous||previous.status!=='held'||previous.target||!Array.isArray(previous.sources)){toast('요청을 다시 확인해 주세요.');break;}
      draft={ids:[...previous.sources],instructionIds:[...(previous.instructions||[])],purpose:previous.purpose||'',title:previous.title||'',instructionText:previous.instruction_text||'',existing:null};
      purposeModal();
      break;
    }
    case 'runrequest':
      button.disabled=true;
      try{await api.run(id);}finally{button.disabled=false;await refreshLive();}
      break;
    case 'ask-retry-final':
      openModal(modalHead('최종 문서를 다시 작성할까요?')+'<p class="desc">저장된 자료 검토 결과를 재사용하고 최종 문서만 다시 요청합니다. ChatGPT 사용량이 추가로 소모될 수 있으며, 앞선 응답이 이미 처리됐을 수도 있습니다. 자료나 권한이 바뀌었다면 다시 요청할 수 없습니다.</p><div class="modalfoot"><button class="btn" data-action="closemodal">취소</button><button class="btn primary" data-action="retry-final" data-id="'+esc(id)+'">최종 작성 다시 요청</button></div>');
      break;
    case 'retry-final':
      button.disabled=true;
      try{await api.retryFinal(id,crypto.randomUUID());closeModal();toast('저장된 검토 결과로 최종 작성을 요청했어요.');}finally{button.disabled=false;await refreshLive();}
      break;
    case 'accountconnect':{
      const result=await api.connect();window.location.assign(result.url);break;
    }
    case 'accountdisconnect':{
      button.disabled=true;
      try{
        await api.disconnect();
        subscription={linked:false,included_only:false,state:'not_connected'};
        await refreshLive();
        showAccountModal();
        toast('ChatGPT에서 로그아웃했어요.');
      }finally{button.disabled=false;}
      break;
    }
    case 'cancelrequest':{
      button.disabled=true;
      try{
        const result=await api.cancel(id);
        toast(result.dispatch_authorized?'결과 반영을 취소했어요. 이미 승인된 전송은 진행됐을 수 있어요.':'전송 전에 요청을 취소했어요.');
      }finally{button.disabled=false;await refreshLive();}
      break;
    }
    case 'ask-remove-request-history':{
      const request=requestList.find(r=>r.request_id===id);
      if(!request||!FolioPersonal.canRemoveRequestHistory(request.status)){toast('진행 중인 요청은 기록을 제거할 수 없어요.');break;}
      openModal(modalHead('정리 요청 기록을 제거할까요?')+'<p class="desc">요청 목록에서 이 기록이 사라집니다. 정리 문서와 원본 자료는 유지되며, 출처 확인과 검토 재사용에 필요한 데이터도 보관됩니다. 제거한 기록에서는 다시 시도할 수 없습니다.</p><div class="modalfoot"><button class="btn" data-action="closemodal">취소</button><button class="btn danger" data-action="remove-request-history" data-id="'+esc(id)+'">기록 제거</button></div>');
      break;
    }
    case 'remove-request-history':{
      button.disabled=true;
      try{await api.removeRequestHistory(id);closeModal();toast('정리 요청 기록을 목록에서 제거했어요.');}
      finally{button.disabled=false;await refreshLive();}
      break;
    }
    case 'request-history-select-all':{
      const ids=visibleRequests().filter(r=>FolioPersonal.canRemoveRequestHistory(r.status)).map(r=>r.request_id);
      selectedRequestHistory=M.toggleVisibleSelection(ids,selectedRequestHistory);
      syncRequestHistorySelection();
      break;
    }
    case 'ask-bulk-request-history':{
      if(removingRequestHistory)break;
      pendingRequestHistory=visibleRequests().filter(r=>selectedRequestHistory.includes(r.request_id)&&FolioPersonal.canRemoveRequestHistory(r.status));
      if(!pendingRequestHistory.length)break;
      openModal(modalHead(`선택한 정리 요청 기록 ${pendingRequestHistory.length}개를 삭제할까요?`)+
        '<p class="desc">요청 목록에서 기록이 사라집니다. 정리 문서, 원본 자료와 검토 결과는 보관됩니다. 삭제한 기록에서는 다시 시도할 수 없습니다.</p>'+
        '<div class="bulk-list">'+pendingRequestHistory.map(r=>'<div class="sourceitem">'+esc(r.title||r.purpose)+'</div>').join('')+'</div>'+
        '<div class="modalfoot"><button class="btn" data-action="closemodal">취소</button><button class="btn danger" data-action="bulk-request-history">선택 기록 삭제</button></div>');
      break;
    }
    case 'bulk-request-history':{
      await removeSelectedRequestHistory(button);
      break;
    }
    default:return false;
  }
  return true;
}
function visibleRequests(){
  return requestList.filter(r=>r.status!=='completed'||s.reports.some(doc=>doc.id===(r.target||r.request_id)&&!doc.trash));
}
function syncRequestHistorySelection(){
  const panel=$('#request-panel');
  const all=panel?.querySelector('[data-action="request-history-select-all"]');
  if(!all)return;
  const boxes=[...panel.querySelectorAll('[data-request-history-select]')];
  for(const box of boxes)box.checked=selectedRequestHistory.includes(box.dataset.requestHistorySelect);
  const count=boxes.filter(box=>box.checked).length;
  const active=count>0&&count===boxes.length;
  all.classList.toggle('is-active',active);
  all.setAttribute('aria-pressed',active);
  panel.querySelector('#request-history-count').textContent=count+'개 선택';
  panel.querySelector('[data-action="ask-bulk-request-history"]').disabled=!count;
}
document.addEventListener('change',event=>{
  const box=event.target.closest('[data-request-history-select]');
  if(!box)return;
  const id=box.dataset.requestHistorySelect;
  selectedRequestHistory=box.checked?[...new Set([...selectedRequestHistory,id])]:selectedRequestHistory.filter(key=>key!==id);
  syncRequestHistorySelection();
});
async function removeSelectedRequestHistory(button){
  if(removingRequestHistory||!pendingRequestHistory.length)return;
  const entries=pendingRequestHistory;
  pendingRequestHistory=[];
  removingRequestHistory=true;
  button.disabled=true;
  const dialog=button.closest('.modal');
  try{
    const removed=new Set(), failed=[];
    for(const record of entries){
      try{
        await api.removeRequestHistory(record.request_id);
        removed.add(record.request_id);
      }catch(error){failed.push({title:record.title||record.purpose,reason:message(error)});}
    }
    selectedRequestHistory=selectedRequestHistory.filter(id=>!removed.has(id));
    requestList=requestList.filter(r=>!removed.has(r.request_id));
    const panel=$('#request-panel');
    if(panel)panel.outerHTML=requestPanel();
    await refreshLive();
    if(dialog.isConnected)closeModal();
    if(failed.length&&!$('#modal .modal')){
      openModal(modalHead('삭제하지 못한 요청 기록이 있어요')+
        '<p class="desc">'+removed.size+'개 기록을 삭제했어요. 삭제하지 못한 기록은 목록에서 다시 시도할 수 있어요.</p>'+
        '<div class="bulk-list">'+failed.map(item=>'<div class="sourceitem"><b>'+esc(item.title)+'</b><small>'+esc(item.reason)+'</small></div>').join('')+'</div>'+
        '<div class="modalfoot"><button class="btn" data-action="closemodal">확인</button></div>');
    }else if(failed.length){
      toast(removed.size+'개 기록을 삭제했어요. '+failed.length+'개 기록은 삭제하지 못했어요.');
    }else{
      toast(removed.size+'개 정리 요청 기록을 삭제했어요.');
    }
  }finally{removingRequestHistory=false;}
}
function requestPanel(){
  if(!api)return '';
  const reconnect=['not_connected','reconnect','permission_required'].includes(subscription.state);
  const connect=reconnect?'<button class="btn" data-action="accountconnect">ChatGPT로 로그인</button>':'';
  const check=subscription.linked?'<button class="btn" data-action="accountcheck">구독 권한 확인</button>':'';
  const visible=visibleRequests();
  const removable=new Set(visible.filter(r=>FolioPersonal.canRemoveRequestHistory(r.status)).map(r=>r.request_id));
  selectedRequestHistory=selectedRequestHistory.filter(id=>removable.has(id));
  const count=selectedRequestHistory.length, all=count>0&&count===removable.size;
  const toolbar=removable.size?`<div class="trash-toolbar"><button class="btn trash-select-all ${all?'is-active':''}" data-action="request-history-select-all" aria-pressed="${all}">전체 선택</button><span id="request-history-count" aria-live="polite">${count}개 선택</span><button class="btn danger" data-action="ask-bulk-request-history" ${count?'':'disabled'}>선택 삭제</button></div>`:'';
  return '<section class="library-panel" id="request-panel"><div class="library-inner"><details '+(visible.length?'open':'')+'><summary>ChatGPT 구독</summary><p role="status" class="hint">'+esc(accountDescription())+'</p>'+connect+' '+check+' <a class="btn" href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">ChatGPT 사용량 설정</a></details>'+(visible.length?'<h3>정리 요청</h3>':'')+toolbar+visible.map(r=>requestRow(r,removable.has(r.request_id))).join('')+'</div></section>';
}

function accountDescription(){
  const labels={
    loading:'계정 상태 확인 중',not_connected:'ChatGPT 계정 연결 전',permission_required:'구독 사용 권한이 필요합니다.',
    check_required:'구독 사용 권한을 확인해 주세요.',reconnect:'ChatGPT에 다시 연결해 주세요.',
    limit_reached:'사용 한도에 도달했습니다. ChatGPT 사용량 설정을 확인해 주세요.',
    unavailable:'현재 구독 상태를 확인할 수 없습니다.',
    cost_unverified:'ChatGPT 설정에서 앱의 크레딧 사용과 자동 충전이 꺼져 있는지 확인해 주세요.',
    ready:subscription.cost_evidence==='user_confirmation'?
      '확인하신 설정으로 구독 포함 사용량을 이용합니다. ChatGPT에서 설정을 변경하면 다시 확인해 주세요.':
      '구독 포함량으로 정리할 수 있습니다.'
  };
  return labels[subscription.state]||labels.unavailable;
}

function showAccountModal(){
  const reconnect=['not_connected','reconnect','permission_required'].includes(subscription.state);
  const connect=reconnect?'<button class="btn" data-action="accountconnect">ChatGPT로 로그인</button>':'';
  const check=subscription.linked?'<button class="btn" data-action="accountcheck">구독 권한 확인</button>':'';
  const logout=subscription.linked?'<button class="btn" data-action="accountdisconnect">로그아웃</button>':'';
  const confirm=subscription.state==='cost_unverified'?
    '<p class="hint">ChatGPT 사용량 설정에서 두 옵션이 꺼진 것을 확인했다면 아래 버튼을 눌러 주세요. 확인은 현재 계정 연결이 유지되는 동안 적용됩니다. 설정을 변경하면 AI 연결을 다시 확인해 주세요.</p><a class="btn" href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">ChatGPT 사용량 설정</a> <button class="btn primary" data-action="confirm-cost-settings">두 설정이 꺼져 있어요</button>':'';
  openModal(modalHead('AI 연결')+'<p role="status" class="desc">'+esc(accountDescription())+'</p>'+
    confirm+'<div class="modalfoot">'+connect+check+logout+'<button class="btn" data-action="closemodal">닫기</button></div>');
}

function requestRow(r,removable){
  const labels={awaiting_subscription:subscription.included_only?'시작 대기':'구독 확인 대기',
    queued:'실행 대기열',preparing:'자료 준비 중',dispatched:'정리 생성 중',
    completed:r.target?'재정리 완료':'정리 완료',blocked:'자료 전송 권한 또는 구독 상태 확인 필요',
    interrupted:'전송 전 작업 중단 · 저장된 자료로 이어서 실행할 수 있어요.',
    failed:'정리 준비가 중단됐어요',held:'정리가 중단됐어요 · 자동으로 다시 보내지 않아요',
    discarded:'권한이 바뀌어 생성 결과를 반영하지 않았어요.',
    cancelled_after_dispatch:'결과 반영 취소됨 · 이미 승인된 전송은 진행됐을 수 있어요.'};
  const id=esc(r.request_id);
  let actions='';
  if(r.status==='completed'){
    actions='<button class="btn" data-action="openreport" data-id="'+esc(r.target||r.request_id)+'">문서 열기</button>';
  }else if(r.status!=='cancelled_after_dispatch'){
    const start=FolioPersonal.requestStartLabel(r.status,subscription.included_only);
    if(start)actions='<button class="btn primary" data-action="runrequest" data-id="'+id+'">'+start+'</button>';
    if(r.status==='held'&&!r.target&&Array.isArray(r.sources)&&r.sources.length>=2)actions+='<button class="btn" data-action="review-retry-request" data-id="'+id+'">다시 정리 요청</button>';
    if(r.can_retry_final && subscription.included_only)actions+='<button class="btn primary" data-action="ask-retry-final" data-id="'+id+'">최종 작성 다시 요청</button>';
    const cancelLabel=['dispatched','held','discarded'].includes(r.status)?'결과 반영 취소':'요청 취소';
    actions+='<button class="btn" data-action="cancelrequest" data-id="'+id+'">'+cancelLabel+'</button>';
  }
  if(removable)actions+='<button class="btn" data-action="ask-remove-request-history" data-id="'+id+'">기록 제거</button>';
  const progress=FolioPersonal.reportProgress(r);
  let progressBar='';
  if(progress){
    const descriptions={preparing:'정리 준비 중',finalizing:'검토를 마치고 문서를 작성하고 있어요',completed:'정리 완료'};
    const text=progress.phase==='review'?'자료 검토 '+progress.completed+' / '+progress.total+'묶음'+(r.status==='dispatched'?' · '+(progress.completed+1)+'번째 묶음 응답을 기다리는 중':''):descriptions[progress.phase];
    const value=progress.phase==='review'?' value="'+progress.completed+'" max="'+progress.total+'"':
      progress.phase==='completed'?' value="1" max="1"':'';
    progressBar='<div class="report-progress"><span>'+esc(text)+'</span><progress aria-label="'+esc(text)+'"'+value+'></progress></div>';
  }
  const failure=['held','failed'].includes(r.status)?'<small class="request-failure">'+esc(FolioPersonal.reportFailureDescription(r.failure_code))+'</small>':'';
  const savedProgress=r.progress?.phase==='stopped'&&Number.isInteger(r.progress.total)?'<small class="request-failure">완료된 자료 검토 '+r.progress.completed+' / '+r.progress.total+'묶음</small>':'';
  const reused=Number.isInteger(r.reused_reviews)&&r.reused_reviews>0?' · 기존 검토 '+r.reused_reviews+'묶음 재사용':'';
  const checkbox=removable?'<input class="check" type="checkbox" data-request-history-select="'+id+'" aria-label="'+esc(r.title||r.purpose)+' 선택" '+(selectedRequestHistory.includes(r.request_id)?'checked':'')+'>':'';
  return '<div class="sourceitem request-item"><div class="sourcegrow trash-entry">'+checkbox+'<div class="request-summary"><b>'+esc(r.title||r.purpose)+'</b><small>자료 '+r.sources.length+'개 · 기준 '+r.instructions.length+'개 · '+esc(labels[r.status]||'상태 확인 필요')+esc(reused)+'</small>'+failure+savedProgress+progressBar+'</div></div><div class="request-actions">'+actions+'</div></div>';
}
window.addEventListener('beforeunload',event=>{if(api && (pendingEdit||writing||reportChange||reportWriting)){event.preventDefault();event.returnValue='';}});

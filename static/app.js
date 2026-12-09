'use strict';
const state={page:location.hash==='#settings'?'settings':'home',topic:'',type:'전체',q:'',layout:'grid',doc:null};
const mapState={mode:'3D',spin:!matchMedia('(prefers-reduced-motion: reduce)').matches,limit:200,topic:'',selected:null,zoom:1,yaw:0,tilt:0};
let versionOf=null,proposal=null,automation={enabled:false,jobs:{}};
let docs=[],hits=[],linked=false,stopMap=()=>{},repaint=()=>{},timer,revision,sourceStart=0,viewRequest=0,searchRequest=0,refreshRequest=0;
const live=()=>docs.filter(d=>!d.deleted);
const allTopics=()=>[...new Set(live().flatMap(d=>d.tags))].sort();
const topicColor=t=>colors[Math.max(0,allTopics().indexOf(t))%colors.length];
const stages={ready:'정리 완료',partial:'일부 정리',queued:'순서 대기',working:'내용 확인 중',attention:'원본 보관'};
function notify(message){const n=$('#toast');n.textContent=message;n.hidden=false;clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,4500)}
async function api(path,options={}){
  const result=await fetch(path,{...options,headers:{'X-Folio':'1',...options.headers}});
  if(!result.ok){const error=await result.json().catch(()=>({}));throw Error(typeof error.detail==='string'?error.detail:'요청을 완료하지 못했습니다.')}
  return result.json();
}
function adapt(d){return {...d,title:d.name,ext:d.name.includes('.')?d.name.split('.').pop().toUpperCase().slice(0,9):'FILE'}}
async function refresh(){const ticket=++refreshRequest;const rows=await api('/api/documents');if(ticket!==refreshRequest)return;docs=rows.map(adapt);render()}
function selected(){return docs.find(d=>d.id===state.doc)}
function closeDialog(d){if(d.open)d.close()}
function showDialog(d){if(!d.open)d.showModal()}
function docPath(id,part=''){return '/api/documents/'+id+part}
function mark(d){
  if(['PNG','JPG','JPEG','WEBP','GIF'].includes(d.ext)&&!d.deleted)return '<img alt="" loading="lazy" src="'+docPath(d.id,'/preview')+'">';
  return '<div class="docmark"><span>'+esc(d.ext)+'</span></div>';
}
function card(d){
  const hit=state.page==='search'&&hits.find(h=>h.doc_id===d.id);
  return `<article class="docCard"><button class="docOpen" data-doc="${d.id}"><div class="cover">${mark(d)}</div><div class="cardbody"><span class="filetype">${esc(d.ext)}</span><strong>${esc(d.title)}</strong><span class="meta">${esc(d.tags[0]||'미분류')} · ${stages[d.status]} · ${esc(d.created.slice(5,10))}</span>${hit?`<div class="snippet"><b>${esc(hit.locator)}</b> · ${esc(hit.text.slice(0,170))}</div>`:''}</div></button>${!d.deleted?`<button class="iconBtn fav ${d.star?'chosen':''}" data-fav="${d.id}" aria-label="즐겨찾기" aria-pressed="${d.star}">${ic('star')}</button>`:''}</article>`;
}
function documentList(){
  let list=state.page==='trash'?docs.filter(d=>d.deleted):live();
  if(state.page==='star')list=list.filter(d=>d.star);
  if(state.page==='topic')list=list.filter(d=>d.tags.includes(state.topic));
  if(state.page==='search'){const byId=new Map(list.map(d=>[d.id,d]));list=hits.map(h=>byId.get(h.doc_id)).filter(Boolean)}
  if(state.type!=='전체')list=list.filter(d=>category(d)===state.type);
  let answer='';
  if(state.page==='search'&&list.length&&/얼마|금액|요약|언제/.test(state.q)){
    const d=list[0],h=hits.find(x=>x.doc_id===d.id);
    answer=`<div class="answer"><b>${/요약/.test(state.q)?'자료 요약':'원문에서 찾은 내용'}</b><p>${esc(/요약/.test(state.q)?d.summary||h.text:h.text)}</p><button class="textbtn" data-doc="${d.id}">${esc(d.name)} · ${esc(h.locator)} ↗</button></div>`;
  }
  return `${answer}<div class="sectionhead"><h2>${state.page==='home'?'최근 자료':titles[state.page]}<small>${list.length}</small></h2><div class="viewbuttons">${['grid','list'].map((k,i)=>`<button class="iconBtn ${state.layout===k?'on':''}" data-layout="${k}" aria-label="${i?'목록':'카드'} 보기">${ic(k)}</button>`).join('')}</div></div><div class="filters">${['전체','문서','이미지','스프레드시트','링크'].map(t=>`<button class="chip ${state.type===t?'on':''}" data-filter="${t}">${t}</button>`).join('')}</div><div class="cards ${state.layout==='list'?'list':''}">${list.length?list.map(card).join(''):`<div class="empty">${state.page==='search'?'일치하는 자료가 없습니다. 파일명이나 본문의 다른 단어로 검색해 보세요.':state.page==='home'?'첫 자료를 놓으면 이곳에서 다시 찾을 수 있습니다.':'이 보기에 해당하는 자료가 없습니다.'}</div>`}</div>`;
}
function render(){
  stopMap();sidebar();
  if(state.page==='map'){renderMap();return}
  if(state.page==='settings'){app.innerHTML=heading('WORKSPACE','설정','',false)+`<div class="settingbox"><h2>ChatGPT 구독</h2><p>${linked?'계정이 연결되어 있습니다.':'계정을 연결하면 허용한 자료의 요약과 분류를 ChatGPT에 요청할 수 있습니다.'}</p>${action(linked?'disconnect':'connect',linked?'연결 해제':'ChatGPT로 연결','','btn primary')}<p class="subtle">원본은 이 컴퓨터의 보관함에 저장됩니다. 자료를 열어 전송 여부를 선택하세요.</p><hr><h3>새 자료 자동 요약</h3><p>켜면 이후에 추가하는 자료의 제목과 본문 일부를 ChatGPT에 보내 자동으로 요약·분류합니다. 기존 자료의 설정은 개별적으로 바꿀 수 있습니다.</p>${action('toggleauto',automation.enabled?'자동 전송 끄기':'자동 전송 켜기')}<p class='subtle'>대기 ${automation.jobs.queued||0} · 처리 중 ${automation.jobs.working||0} · 보류 ${automation.jobs.held||0}</p>${automation.jobs.held?action('resumeai','보류 작업 재개'):''}<hr><p>원본 ${docs.length}개 · ${(docs.reduce((n,d)=>n+d.size,0)/1048576).toFixed(1)} MB · Docker 로컬 볼륨</p></div>`;return}
  const title=state.page==='topic'?state.topic:titles[state.page];
  app.innerHTML=heading(state.page==='home'?'PERSONAL ARCHIVE':'WORKSPACE',title)+searchbar()+(state.page==='home'?hero():'')+documentList();
}
async function search(query){const ticket=++searchRequest;if(!query.trim()){nav('home');return}const rows=await api('/api/search?q='+encodeURIComponent(query));if(ticket!==searchRequest)return;
  hits=rows;state.q=query;state.page='search';state.type='전체';render()}
async function upload(files){
  let ok=0;const errors=[];const previous=versionOf;versionOf=null;
  for(const file of files){try{const data=new FormData();data.append('file',file);await api('/api/documents'+(previous?'?previous='+previous:''),{method:'POST',body:data});ok++}catch(e){errors.push(file.name+' · '+e.message)}}
  closeDialog(collect);if(previous)closeDialog(detail);await refresh();notify([ok+'개 자료 보관 요청',...errors].join(' / '));
}
function openCollect(){
 collect.innerHTML=`<header><h3>자료 추가</h3>${action('closecollect','','x','iconBtn')}</header><div class="dialogbody"><button class="dropbox" data-action="files"><span class="dropicon">${ic('upload')}</span><strong>파일 선택 또는 드롭</strong><small>파일당 128 MB · 여러 파일 선택</small></button><label for="cliptitle">제목</label><input class="field" id="cliptitle" placeholder="제목 (선택)"><label for="clip">링크 또는 메모</label><textarea class="field" id="clip" placeholder="주소나 기억해 둘 내용을 붙여넣으세요"></textarea><label><input type='checkbox' id='captureArticle'> 공개 링크에 접속해 현재 본문도 보관</label>${action('saveclip','보관하기','plus','btn primary')}</div>`;showDialog(collect);
}
async function openDoc(id,start=null){
 const old=selected();
 const draft=detail.open&&$('#note')?{note:$('#note').value,summary:$('#summary').value,tags:$('#tags').value}:null;
 const dirty=draft&&old&&(draft.note!==old.note||draft.summary!==old.summary||draft.tags!==old.tags.join(', '));
 if(dirty&&old.id!==id&&!confirm('저장하지 않은 편집 내용이 있습니다. 다른 자료로 이동할까요?'))return;
 const ticket=++viewRequest;state.doc=id;proposal=null;const d=selected();if(!d)return;
 const preserve=old?.id===id?draft:null;
 const hit=state.page==='search'&&hits.find(h=>h.doc_id===id);
 const first=start??Math.max(0,(hit?.seq??0)-2);
 const [ps,versions]=d.deleted?[[],[]]:await Promise.all([api(docPath(id,'/passages?start='+first+'&limit=41')),api(docPath(id,'/versions'))]);if(viewRequest!==ticket||state.doc!==id)return;
 sourceStart=first;revision=d.rev;
 let preview='';
 if(!d.deleted&&['PNG','JPG','JPEG','WEBP','GIF'].includes(d.ext))preview='<img class="viewerimg" alt="원본 이미지" src="'+docPath(id,'/preview')+'">';
 if(!d.deleted&&d.ext==='PDF')preview='<iframe title="PDF 원문" class="viewerframe" src="'+docPath(id,'/preview')+'#page='+(parseInt(hit?.locator||'1',10)||1)+'"></iframe>';
 detail.innerHTML=`<header><h3>${esc(d.title)}</h3>${action('closedetail','','x','iconBtn')}</header><div class="workspace"><aside class="workspace-list"><h4>자료 선택</h4>${(state.page==='search'?hits.map(h=>docs.find(x=>x.id===h.doc_id)).filter(Boolean):docs.filter(x=>x.deleted===d.deleted)).map(x=>`<button class="workspace-item ${x.id===id?'active':''}" data-doc="${x.id}" ${x.id===id?'aria-current="true"':''}>${esc(x.name)}</button>`).join('')}</aside><div class="dialogbody"><p class="subtle">${esc(d.ext)} · ${(d.size/1024).toFixed(1)} KB · ${stages[d.status]} ${esc(d.reason||'')}</p>${d.deleted?action('restore','자료 복원','back','btn primary')+action('purge','영구 삭제','trash'):`
 <div class="toolbar"><a class="btn primary" href="${docPath(id,'/original')}" download>원본 다운로드</a>${action('delete','휴지통으로','trash')}${action('retry','내용 다시 읽기','rotate')}${action('version','새 버전 추가','plus')}${action('locatemap','지도에서 보기','map')}</div>${versions.length>1?'<div class="toolbar">다른 버전 '+versions.filter(v=>v.id!==id).map(v=>'<button class="btn small" data-doc="'+v.id+'">'+esc(v.name)+'</button>').join('')+'</div>':''}
 <div class="workspace-columns"><section class="workspace-source"><h3>원문 보기</h3>${preview}<section class="passages">${ps.slice(0,40).map(p=>`<div class="sourcepart ${p.seq===hit?.seq?'hit':''}"><strong>${esc(p.locator)}</strong>${esc(p.text)}</div>`).join('')||'<p class="subtle">추출한 본문이 아직 없습니다.</p>'}</section><div class="toolbar">${first?action('prev','이전 본문'):''}${ps.length>40?action('next','다음 본문'):''}</div>
 </section><section class="workspace-editor"><label for="summary">요약</label><textarea id="summary" class="field">${esc(preserve?.summary??d.summary)}</textarea><label for="tags">분류 (쉼표로 구분)</label><input id="tags" class="field" value="${esc(preserve?.tags??d.tags.join(', '))}"><label for="note">내 메모</label><textarea id="note" class="field">${esc(preserve?.note??d.note)}</textarea>
 <div class="toolbar">${action('save','편집 저장','','btn primary')}${action('undo','편집 되돌리기')}</div><hr><p>${d.local?'이 자료는 로컬 전용입니다.':'이 자료의 ChatGPT 전송을 허용했습니다.'}</p><div class="toolbar">${action('policy',d.local?'ChatGPT 전송 허용':'전송 차단')}${!d.local?action('analyze','ChatGPT로 요약·분류'):''}${!d.local&&d.ext==='PDF'?action('scan','스캔 글자·그림 분석'):''}</div></section></div>`}</div></div>`;showDialog(detail);
 const region=hit?.locator?.match(/\[(\d+),(\d+),(\d+),(\d+)\]/),img=detail.querySelector('.viewerimg');
 if(img&&region){
   function drawRegion(){
     if(!img.naturalWidth||!img.isConnected)return;
     img.outerHTML=`<svg class="viewerimg" role="img" aria-label="검색된 이미지 영역" viewBox="0 0 ${img.naturalWidth} ${img.naturalHeight}"><image width="${img.naturalWidth}" height="${img.naturalHeight}" href="${docPath(id,'/preview')}"/><rect x="${region[1]}" y="${region[2]}" width="${region[3]}" height="${region[4]}" fill="#f2c850" fill-opacity=".24" stroke="#b66323" stroke-width="3"/></svg>`;
   }
   if(img.complete)drawRegion();else img.onload=drawRegion;
 }
}
async function change(d,fields,rev=d.rev){
 await api(docPath(d.id),{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({...fields,rev})});await refresh();
}
async function dispatch(a){
 const d=selected();
 if(a==='files'||a==='version'){versionOf=a==='version'?d.id:null;$('#filein').multiple=!versionOf;return $('#filein').click()}
 if(a==='collect')return openCollect();
 if(a==='closecollect')return closeDialog(collect);
 if(a==='closedetail'){viewRequest++;return closeDialog(detail)}
 if(a==='openmap')return nav('map');
 if(a==='menu'){ $('#side').classList.toggle('open');$('#scrim').classList.toggle('on');return}
 if(a==='saveclip'){const text=$('#clip').value.trim();if(!text)return notify('저장할 내용을 입력하세요.');const url=/^https?:\/\/\S+$/i.test(text);if(url&&$('#captureArticle').checked){await api('/api/bookmarks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:text})});closeDialog(collect);await refresh();return notify('기사 사본을 보관했습니다.')}const title=$('#cliptitle').value.trim()||(url?new URL(text).hostname:text.split('\n')[0].slice(0,40));return upload([new File([text],title+(url?'.url':'.txt'))])}
 if(['mode3','mode2','spin','mapreset','mapmore'].includes(a)){
  if(a==='mode3'||a==='mode2')mapState.mode=a==='mode3'?'3D':'2D';
  if(a==='spin')mapState.spin=!mapState.spin;
  if(a==='mapreset')Object.assign(mapState,{selected:null,topic:'',zoom:1,yaw:0,tilt:0,limit:200});
  if(a==='mapmore'){const available=live().filter(x=>!mapState.topic||x.tags.includes(mapState.topic)||mapState.topic==='미분류'&&!x.tags.length);mapState.limit=mapState.limit>=available.length?200:mapState.limit+200}return render()
 }
 if(a==='toggleauto'){if(!automation.enabled&&!confirm('앞으로 새로 넣는 자료의 본문을 ChatGPT에 자동 전송할까요?'))return;automation=await api('/api/automation',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:!automation.enabled})});return render()}
 if(a==='resumeai'){automation=await api('/api/automation/resume',{method:'POST'});return render()}
 if(a==='connect'){const r=await api('/api/account/connect',{method:'POST'});location.assign(r.url);return}
 if(a==='disconnect'){await api('/api/account/disconnect',{method:'POST'});linked=false;automation=await api('/api/automation');return render()}
 if(!d)return;
 if(a==='next'||a==='prev')return openDoc(d.id,Math.max(0,sourceStart+(a==='next'?40:-40)));
 if(a==='locatemap'){closeDialog(detail);nav('map',d.tags[0]||'미분류');mapState.selected=d.id;return render()}
 if(a==='purge'){if(!confirm('원본과 검색 색인을 영구 삭제할까요? 복원할 수 없습니다.'))return;await api(docPath(d.id)+'?rev='+revision,{method:'DELETE'});closeDialog(detail);return refresh()}
 if(a==='applydraft'&&proposal){await api(docPath(d.id,'/apply/'+proposal.handle),{method:'POST'});await refresh();return openDoc(d.id)}
 if(a==='canceldraft')return openDoc(d.id);
 if(a==='scan'){if($('#note').value!==d.note||$('#summary').value!==d.summary||$('#tags').value!==d.tags.join(', ')){notify('분석 전에 수정한 내용을 저장해 주세요.');return;}if(!confirm('PDF 페이지 이미지를 ChatGPT에 보내 글자와 그림을 분석합니다. 페이지 수에 따라 시간이 걸리고 사용량이 발생할 수 있습니다. 계속할까요?'))return;notify('스캔 문서를 분석하고 있어요.');const draft=await api(docPath(d.id,'/scan'),{method:'POST'});if(state.doc!==d.id||!detail.open)return;proposal=draft;detail.innerHTML=`<header><h3>스캔 분석 결과</h3>${action('canceldraft','','x','iconBtn')}</header><div class="dialogbody"><p>인식된 글자와 AI가 해석한 그림을 페이지별로 표시합니다. 내용을 확인한 후 요약에 반영할 수 있습니다.</p>${draft.warnings.length?`<p class="subtle">확인 필요: ${esc(draft.warnings.join(' · '))}</p>`:''}<div style="white-space:pre-wrap">${esc(draft.summary)}</div><p>원문 근거 · ${esc(draft.sources.map(x=>x.locator).join(' · '))}</p><div class="toolbar">${action('applydraft','요약에 반영','','btn primary')}${action('canceldraft','취소')}</div></div>`;return;}
 if(a==='analyze'){const draft=await api(docPath(d.id,'/analyze'),{method:'POST'});if(state.doc!==d.id||!detail.open)return;proposal=draft;detail.innerHTML=`<header><h3>AI 수정 제안</h3>${action('canceldraft','','x','iconBtn')}</header><div class="dialogbody"><h4>기존 요약</h4><p>${esc(d.summary||'없음')}</p><h4>제안 요약</h4><p>${esc(draft.summary)}</p><p>제안 분류 · ${esc(draft.tags.join(', '))}</p><p>원문 근거 · ${esc(draft.sources.map(x=>x.locator).join(' · '))}</p><div class="toolbar">${action('applydraft','제안 적용','','btn primary')}${action('canceldraft','취소')}</div></div>`;return}
 if(a==='policy'&&d.local&&!confirm('이 자료의 제목과 본문을 ChatGPT에 전송할 수 있도록 허용할까요?'))return;
 const updates={policy:{local:!d.local},delete:{deleted:true},restore:{deleted:false},undo:{undo:true},retry:{retry:true}};
 if(a==='save'){updates.save={note:$('#note').value,summary:$('#summary').value};const tags=$('#tags').value.split(',').map(s=>s.trim()).filter(Boolean);if(JSON.stringify(tags)!==JSON.stringify(d.tags))updates.save.tags=tags}
 if(updates[a]){await change(d,updates[a],revision);if(a==='save'){ $('#note').value=selected().note;$('#summary').value=selected().summary;$('#tags').value=selected().tags.join(', ') }if(a==='delete'||a==='restore'){closeDialog(detail)}else await openDoc(d.id,sourceStart);notify('반영했습니다.')}
}
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;
 try{if(b.dataset.nav){searchRequest++;if(b.dataset.nav==='settings')automation=await api('/api/automation');nav(b.dataset.nav)}else if(b.dataset.topic)nav('topic',b.dataset.topic);
 else if(b.dataset.doc)await openDoc(b.dataset.doc);else if(b.dataset.hub){mapState.topic=b.dataset.hub;mapState.zoom=1;render()}
 else if(b.dataset.filter){state.type=b.dataset.filter;render()}else if(b.dataset.layout){state.layout=b.dataset.layout;render()}
 else if(b.dataset.fav){const d=docs.find(x=>x.id===b.dataset.fav);await change(d,{star:!d.star})}
 else if(b.dataset.action)await dispatch(b.dataset.action);else if(b.id==='scrim')await dispatch('menu');
 }catch(error){notify(error.message)}
});
document.addEventListener('submit',e=>{if(e.target.id==='searchform'){e.preventDefault();search($('#search').value).catch(e=>notify(e.message))}});
$('#filein').onchange=async e=>{const files=Array.from(e.target.files);e.target.value='';await upload(files)};
let depth=0;
window.addEventListener('dragenter',e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();depth++;$('#dragflag').hidden=false}});
window.addEventListener('dragleave',()=>{if(--depth<=0){depth=0;$('#dragflag').hidden=true}});
window.addEventListener('dragover',e=>e.preventDefault());
window.addEventListener('drop',e=>{e.preventDefault();depth=0;$('#dragflag').hidden=true;if(e.dataTransfer.files.length)upload([...e.dataTransfer.files]).catch(e=>notify(e.message))});
document.addEventListener('paste',e=>{if(e.clipboardData.files.length){e.preventDefault();upload([...e.clipboardData.files]).catch(e=>notify(e.message))}});
document.addEventListener('keydown',e=>{if(e.key==='/'&&!detail.open&&!collect.open&&!e.target.matches('input,textarea')){e.preventDefault();$('#search')?.focus()}});
async function boot(){linked=(await api('/api/account')).linked;automation=await api('/api/automation');await refresh();setInterval(()=>{if(!document.hidden&&!detail.open&&!collect.open&&!$('#search')?.matches(':focus')&&docs.some(d=>['queued','working'].includes(d.status)))refresh().catch(e=>notify(e.message))},1600)}
boot().catch(e=>{app.textContent=e.message});

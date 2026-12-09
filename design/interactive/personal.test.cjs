const test = require('node:test');
const assert = require('node:assert/strict');
const { material, createLibraryClient, searchLocation } = require('./personal.js');
test('only inactive request history can be removed',()=>{
 const {canRemoveRequestHistory}=require('./personal.js');
 for(const status of ['awaiting_subscription','completed','blocked','failed','interrupted','held','discarded','cancelled_after_dispatch'])assert.equal(canRemoveRequestHistory(status),true,status);
 for(const status of ['queued','preparing','dispatched','unknown'])assert.equal(canRemoveRequestHistory(status),false,status);
});
test('history removal calls the dedicated endpoint',async()=>{
 let called;const client=createLibraryClient(async(url,options)=>{called={url,method:options.method};return {ok:true,json:async()=>({removed:true})};});
 assert.deepEqual(await client.removeRequestHistory('id'),{removed:true});
 assert.deepEqual(called,{url:'/api/report-requests/id/history',method:'DELETE'});
});
test('PDF preview opens fit-to-page and preserves the requested page',()=>{
 const {pdfPreviewUrl}=require('./personal.js');
 assert.equal(pdfPreviewUrl('/preview'),'/preview#toolbar=0&view=Fit');
 assert.equal(pdfPreviewUrl('/preview',3),'/preview#toolbar=0&page=3&view=Fit');
 assert.equal(pdfPreviewUrl('/preview',0),'/preview#toolbar=0&view=Fit');
});
test('citation shows document name without any location',()=>{
 const {citationLabel}=require('./personal.js');
 const report={ids:['a','b']},docs=[{id:'b',originalTitle:'강의.pdf'}];
 assert.equal(citationLabel({id:'b',locator:'12쪽'},report,docs),'강의.pdf');
 assert.equal(citationLabel({id:'a',source_order:1,source_name:'원본.hwpx',locator:'3절 2문단'},report,docs),'원본.hwpx');
 assert.equal(citationLabel({id:'z'},report,docs),'이름 확인 불가');
});
test('display page accepts real pages and slides but never internal section or line numbers',()=>{
 const {displayPage}=require('./personal.js');
 for(const [locator,expected] of [['12쪽','12쪽'],['12쪽 · 이미지 해석','12쪽'],['슬라이드 7 · 블록 3','7쪽'],['3페이지','3쪽'],['section0 · 23단락',null],['234행',null],['내부 그림 1',null],['0쪽',null],['',null]])assert.equal(displayPage(locator),expected,locator);
});
test('citation does not expose pages, slide blocks, sections or lines',()=>{
 const {citationLabel}=require('./personal.js');
 assert.equal(citationLabel({id:'a',source_name:'발표.pptx',locator:'슬라이드 7 · 블록 3'},{ids:['a']},[]),'발표.pptx');
 assert.equal(citationLabel({id:'a',source_name:'코드.c',locator:'23행'},{ids:['a']},[]),'코드.c');
});
test('citation links retain code and only link known reference numbers',()=>{
 const {citationSegments}=require('./personal.js');
 assert.deepEqual(citationSegments('내용 [1] `buf[100]` 미확인 [9]',2),[
  {text:'내용 '},{citation:0},{text:' '},{text:'`buf[100]`'},{text:' 미확인 '},{text:'[9]'}]);
});
test('material sort metadata uses the actual ISO creation time, file size and optional edit time',()=>{
 const row={id:'a',name:'a.pdf',created:'2026-01-02T03:04:05Z',modified_at:100,size:42,tags:[]};
 const doc=material(row);
 assert.equal(doc.createdAt,Date.parse(row.created));assert.equal(doc.modifiedAt,100000);assert.equal(doc.sizeBytes,42);
 assert.equal(material({...row,modified_at:null}).modifiedAt,null);
});

test('report errors explain the problem without claiming the request was not sent', () => {
  const {reportFailureDescription}=require('./personal.js');
  assert.match(reportFailureDescription('review_missing_citations'),/출처/);
  assert.match(reportFailureDescription('response_invalid_json'),/응답 형식/);
  assert.match(reportFailureDescription(null),/상세 원인/);
});

test('report progress uses measured review counts and shows finalization separately', () => {
  const {reportProgress}=require('./personal.js');
  assert.deepEqual(reportProgress({status:'queued'}),{phase:'preparing'});
  assert.deepEqual(reportProgress({status:'dispatched',progress:{total:9,completed:4,phase:'review'}}),
                   {phase:'review',completed:4,total:9});
  assert.deepEqual(reportProgress({status:'dispatched',progress:{total:9,completed:9,phase:'finalizing'}}),
                   {phase:'finalizing'});
  assert.deepEqual(reportProgress({status:'dispatched'}),{phase:'preparing'});
  assert.deepEqual(reportProgress({status:'completed'}),{phase:'completed'});
  assert.equal(reportProgress({status:'held'}),null);
});

test('logout calls the authenticated local disconnect endpoint', async () => {
  let called;
  const client=createLibraryClient(async (url,options)=>{
    called={url,method:options.method,header:options.headers['X-Folio']};
    return {ok:true,json:async()=>({linked:false})};
  });
  assert.deepEqual(await client.disconnect(),{linked:false});
  assert.deepEqual(called,{url:'/api/account/disconnect',method:'POST',header:'1'});
});

test('global AI control reports connection without implying generation eligibility', () => {
  const {aiConnectionLabel} = require('./personal.js');
  assert.equal(aiConnectionLabel({linked:false}),'AI 연결');
  assert.equal(aiConnectionLabel({linked:true,state:'cost_unverified'}),'AI 연결됨');
  assert.equal(aiConnectionLabel({linked:true,state:'reconnect'}),'AI 다시 연결');
});

test('resume is offered only for a pre-dispatch failure with eligible subscription', () => {
  const {requestStartLabel} = require('./personal.js');
  assert.equal(requestStartLabel('interrupted',true),'이어서 실행');
  assert.equal(requestStartLabel('failed',true),'다시 시도');
  for(const state of ['held','discarded','cancelled_after_dispatch','dispatched'])
    assert.equal(requestStartLabel(state,true),'');
  assert.equal(requestStartLabel('interrupted',false),'');
});

test('only an active report job needs progress polling after reopening the library', () => {
  const {reportInProgress} = require('./personal.js');
  for (const state of ['queued','preparing','dispatched']) assert.equal(reportInProgress(state),true);
  for (const state of ['awaiting_subscription','held','blocked','completed','failed','cancelled'])
    assert.equal(reportInProgress(state),false);
});

test('material keeps original name, edit revision and processing state separate', () => {
  const doc = material({id:'a', name:'lecture.PDF', title:'기말', rev:3, deleted:false,
    local:true, tags:['학교'], size:2048, status:'queued', created:'2026-11-29T00:00:00Z'});
  assert.equal(doc.originalTitle,'lecture.PDF');
  assert.equal(doc.type,'PDF');
  assert.equal(doc.title,'기말');
  assert.equal(doc.status,'queued');
  assert.equal(doc.topic,'학교');
  assert.equal(doc.rev,3);
  assert.equal(doc.local,true);
});

test('shows confirmed content extent instead of file size', () => {
  const row={id:'a',name:'lecture.pdf',size:200000,created:'2026-01-01'};
  assert.equal(material({...row,page_count:12}).pages,'12쪽');
  assert.equal(material({...row,page_count:null}).pages,'분량 미확인');
  assert.equal(material({...row,name:'lecture.txt',passage_count:3}).pages,'분량 미확인');
});

test('only batches with an active saved file move to the library', () => {
  const {uploadDestination}=require('./personal.js');
  assert.equal(uploadDestination([{name:'bad'},{active:false}]),'inbox');
  assert.equal(uploadDestination([{name:'bad'},{active:true}]),'library');
});

test('opens the matching extracted passage and PDF page only for a current version', () => {
  const hit={doc_id:'d',version:'v',seq:26,locator:'14쪽'};
  assert.deepEqual(searchLocation(hit,{id:'d',version:'v',type:'PDF'}),{start:26,page:14});
  assert.deepEqual(searchLocation(hit,{id:'d',version:'new',type:'PDF'}),{start:0,page:null});
  assert.deepEqual(searchLocation({...hit,seq:null},{id:'d',version:'v',type:'PDF'}),{start:0,page:null});
});

test('saves revisions with local request header and preserves conflict', async () => {
  const calls=[];
  const api=createLibraryClient(async (url, opts) => {
    calls.push([url,opts]);
    return new Response(JSON.stringify({detail:'다른 편집'}), {status:409});
  });
  await assert.rejects(api.edit('a',3,{note:'new'}), e=>e.status===409);
  const [url, opts]=calls[0];
  assert.equal(url,'/api/documents/a');
  assert.equal(opts.headers['X-Folio'],'1');
  assert.deepEqual(JSON.parse(opts.body),{rev:3,note:'new'});
});

test('citation labels show current location and warn when evidence changed or unavailable',()=>{
 const {citationLabel}=require('./personal.js');const ref={id:'a',source_order:1,source_name:'강의.pdf',locator:'3쪽',quote:'이전'};
 assert.equal(citationLabel({...ref,current:{status:'moved',locator:'5쪽'}},{ids:['a']},[]),'강의.pdf');
 assert.equal(citationLabel({...ref,current:{status:'changed',locator:'5쪽'}},{ids:['a']},[]),'강의.pdf');
 assert.equal(citationLabel({...ref,current:{status:'unavailable'}},{ids:['a']},[]),'강의.pdf');
});
test('legacy HWP reasons are displayed with actionable guidance', () => {
  const doc = material({name:'old.hwp',status:'attention',reason:'분석 실패 (NotOleFileError)'});
  assert.match(doc.reason,/HWP.*손상.*원본.*다시 올려/);
  assert.equal(doc.sub,doc.reason);
  assert.doesNotMatch(doc.reason,/NotOleFileError/);
});
test('connection failure is distinct from server conflict when saving', async () => {
  const offline = createLibraryClient(async () => {throw new TypeError('Failed to fetch');});
  await assert.rejects(offline.edit('a',0,{note:'초안'}),/연결을 확인한 뒤 다시 저장/);
  const conflict = createLibraryClient(async () => ({ok:false,status:409,json:async()=>({detail:'저장 충돌'})}));
  await assert.rejects(conflict.edit('a',0,{note:'초안'}),{message:'저장 충돌',status:409});
});

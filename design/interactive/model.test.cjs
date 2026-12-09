const assert=require('node:assert/strict');const test=require('node:test');const m=require('./model.js');
test('sorting covers all four criteria, both directions and unknown values',()=>{
 const rows=[{kind:'source',item:{id:'a',title:'나',createdAt:20,modifiedAt:30,sizeBytes:10}},{kind:'report',item:{id:'b',title:'가',createdAt:10,modifiedAt:10,sizeBytes:20}},{kind:'source',item:{id:'c',title:'다'}}];
 for(const [key,asc,desc] of [['created',['b','a','c'],['a','b','c']],['modified',['b','a','c'],['a','b','c']],['size',['a','b','c'],['b','a','c']],['name',['b','a','c'],['c','a','b']]]){
  assert.deepEqual(m.sortLibraryItems(rows,key,'asc').map(x=>x.item.id),asc);
  assert.deepEqual(m.sortLibraryItems(rows,key,'desc').map(x=>x.item.id),desc);
 }
 assert.deepEqual(rows.map(x=>x.item.id),['a','b','c']);
});
test('four distinct AI restructuring formats are offered',()=>{
 assert.deepEqual(m.reportFormats.map(f=>f.id),['concept','steps','comparison','questions']);
 assert.ok(m.reportFormats.every(f=>f.title&&f.description));
});
test('report return retains the search context and falls back safely',()=>{
 const input={route:'library',topic:'report:r',query:'키워드',filter:'PDF',list:true,scrollY:400,mapMode:'2D',mapView:{yaw:2}};
 const saved=m.reportReturn(input);input.mapView.yaw=0;
 assert.deepEqual(m.reportDestination(saved),{route:'library',topic:'report:r',query:'키워드',filter:'PDF',list:true,scrollY:400,mapMode:'2D',mapView:{yaw:2}});
 assert.equal(m.reportDestination(null).route,'library');
});
test('report category pins its report before filtered source materials',()=>{
 const reports=[{id:'r',title:'정리',ids:['a','b']},{id:'hidden',trash:true,ids:['a']}],docs=[{id:'b'},{id:'a'}];
 assert.deepEqual(m.libraryItems(docs,'report:r',reports).map(x=>[x.kind,x.item.id]),[['report','r'],['source','b'],['source','a']]);
 assert.deepEqual(m.libraryItems([],'report:r',reports).map(x=>x.item.id),['r']);
 assert.deepEqual(m.libraryItems(docs,'전체',reports).map(x=>x.item.id),['b','a','r']);
 assert.deepEqual(m.libraryItems(docs,'report:hidden',reports).map(x=>x.item.id),['b','a']);
});
test('all materials include reports in date order and apply search, type and trash filters',()=>{
 const docs=[{id:'older',createdAt:1000},{id:'newer',createdAt:3000}],reports=[{id:'r',title:'AI 보고서',text:'검색할 내용',createdAt:2000},{id:'gone',trash:true,title:'AI'}];
 assert.deepEqual(m.libraryItems(docs,'전체',reports).map(x=>x.item.id),['newer','r','older']);
 assert.deepEqual(m.libraryItems([],'전체',reports,'검색할','전체 형식').map(x=>x.item.id),['r']);
 assert.deepEqual(m.libraryItems(docs,'전체',reports,'','정리 문서').map(x=>x.item.id),['r']);
 assert.deepEqual(m.libraryItems(docs,'전체',reports,'','PDF').map(x=>x.item.id),['newer','older']);
});
test('reports appear in every category of their active source documents',()=>{
 const docs=[{id:'a',topic:'AI',title:'강의',type:'PDF'},{id:'b',topic:'제품',title:'설계',type:'PDF'},{id:'c',topic:'AI',title:'추가',type:'TXT'},{id:'z',topic:'기타',trash:true}];
 const reports=[{id:'r',title:'통합 정리',text:'핵심 내용',ids:['a','b','c','a']},{id:'deleted',title:'삭제 문서',trash:true,ids:['a']},{id:'other',title:'다른 문서',ids:['z']}];
 for(const topic of ['AI','제품']){const visible=m.searchMaterials(docs,'',topic,'전체 형식',reports);const items=m.libraryItems(visible,topic,reports,'','전체 형식','created','desc',docs);assert.equal(items.filter(x=>x.kind==='report'&&x.item.id==='r').length,1);assert.ok(!items.some(x=>x.item.id==='deleted'||x.item.id==='other'));}
 const cats=m.mapCategories(docs,reports);assert.equal(cats.find(c=>c.key==='AI').count,3);assert.equal(cats.find(c=>c.key==='제품').count,2);
});
test('category membership follows the current active source categories without changing the report',()=>{
 const report={id:'r',title:'정리',ids:['a','b']},docs=[{id:'a',topic:'기존'},{id:'b',topic:'다른'}];
 assert.equal(m.reportBelongsToTopic(report,docs,'기존'),true);
 const updated=docs.map(d=>d.id==='a'?{...d,topic:'변경'}:d);
 assert.equal(m.reportBelongsToTopic(report,updated,'기존'),false);
 assert.equal(m.reportBelongsToTopic(report,updated,'변경'),true);
 assert.equal(m.reportBelongsToTopic(report,[{id:'a',topic:'변경',trash:true}],'변경'),false);
 assert.deepEqual(report.ids,['a','b']);
});
test('source category reports obey report text search and type filters independently of filtered sources',()=>{
 const docs=[{id:'a',topic:'AI',title:'강의',type:'PDF'},{id:'b',topic:'제품',title:'설계',type:'PDF'}],reports=[{id:'r',title:'통합 정리',text:'핵심 내용',ids:['a','b']}];
 assert.deepEqual(m.libraryItems([],'AI',reports,'핵심','전체 형식','created','desc',docs).map(x=>x.item.id),['r']);
 assert.deepEqual(m.libraryItems([],'AI',reports,'핵심','정리 문서','created','desc',docs).map(x=>x.item.id),['r']);
 assert.deepEqual(m.libraryItems([],'AI',reports,'핵심','PDF','created','desc',docs).map(x=>x.item.id),[]);
 assert.deepEqual(m.libraryItems([],'AI',reports,'없는 제목','전체 형식','created','desc',docs).map(x=>x.item.id),[]);
});
test('selection remains a unique set',()=>{assert.deepEqual(m.toggle(['a'],'b'),['a','b']);assert.deepEqual(m.toggle(['a','b'],'a'),['b']);});
test('a source used by a saved report variant stays protected',()=>{
 assert.equal(m.deleteCheck('a',[{id:'a',trash:true}],[{title:'문서',ids:[],variants:[{content:{ids:['a']}}]}]).reason,'referenced');
});
test('blank purpose and empty sources block generation',()=>{assert.ok(m.validate([], 'study',[]));assert.ok(m.validate(['a'],'  ',[{id:'a',status:'ready'}]));});
test('unreadable sources are blocked and previously local sources are selectable',()=>{assert.ok(m.validate(['a'],'study',[{id:'a',status:'partial'}]));assert.equal(m.validate(['a'],'study',[{id:'a',status:'ready',local:true}]),'');});
test('removed source blocks generation',()=>assert.ok(m.validate(['missing'],'study',[])));
test('valid saved selection is allowed',()=>assert.equal(m.validate(['a'],'발표 준비',[{id:'a',status:'ready'}]),''));
test('old candidate does not replace manual edits including empty text',()=>{const r={revision:2,text:''};assert.equal(m.canApply(r,{base:1}),false);assert.equal(m.canApply(r,{base:2}),true);});
test('source edits preserve the original and accept an empty note',()=>{const doc={title:'기존',body:'원문',summary:'요약',note:'메모'};const next=m.editSource(doc,{title:' 새 제목 ',summary:'새 요약',note:''});assert.equal(next.title,'새 제목');assert.equal(next.originalTitle,'기존');assert.equal(next.body,'원문');assert.equal(next.note,'');assert.equal(doc.title,'기존');});
test('source title is mandatory',()=>assert.throws(()=>m.editSource({body:'원문'},{title:'  ',summary:'',note:''}),/제목/));
test('detail edits leave the selection unchanged',()=>{const selected=['a','b'];const updated=m.editSource({id:'a',title:'기존',body:'원문'},{title:'수정',summary:'요약',note:'메모'});assert.deepEqual(selected,['a','b']);assert.equal(updated.id,'a');});
test('detail return preserves the list context',()=>{const state={route:'library',topic:'제품 설계',query:'메모',filter:'메모',list:true,scrollY:820};assert.deepEqual(m.captureReturn(state),state);});
test('empty search shows all materials while notes alone do not match',()=>{const docs=[{id:'a',title:'AI 수업',body:'원문',topic:'공부',note:'중요'},{id:'b',title:'메모',body:'본문',topic:'일상'}];assert.deepEqual(m.searchMaterials(docs,'','전체','전체 형식').map(x=>x.id),['a','b']);assert.deepEqual(m.searchMaterials(docs,'  ','전체','전체 형식').map(x=>x.id),['a','b']);assert.deepEqual(m.searchMaterials(docs,'중요','전체','전체 형식').map(x=>x.id),[]);});
test('changing tabs clears selection; navigation within the same tab preserves it',()=>{const selected=['a'];assert.deepEqual(m.selectionAfterNavigation('map','library',selected),[]);assert.deepEqual(m.selectionAfterNavigation('map','inbox',selected),[]);assert.deepEqual(m.selectionAfterNavigation('map','reports',selected),[]);assert.deepEqual(m.selectionAfterNavigation('library','map',selected),[]);assert.deepEqual(m.selectionAfterNavigation('map','map',selected),['a']);assert.deepEqual(m.selectionAfterNavigation('reports','editor',selected),['a']);assert.deepEqual(selected,['a']);});
test('selection tray is available in search and space only',()=>{for(const route of ['map','library'])assert.equal(m.showTray(route,['a']),true);for(const route of ['inbox','editor'])assert.equal(m.showTray(route,['a']),false);assert.equal(m.showTray('library',[]),false);});
test('map positions remain anchored to the projected points',()=>{assert.deepEqual(m.mapPoint({x:0,y:0},800,600),{x:400,y:300});assert.deepEqual(m.mapPoint({x:1,y:-1},800,600),{x:800,y:600});});
test('each report is its own center with direct source connections and no redundant group',()=>{const docs=[{id:'a',topic:'생성형 AI'},{id:'b',topic:'제품 설계'}],reports=[{id:'r',ids:['a','b','missing']}];const g=m.mapGraph(docs,reports,'전체');assert.equal(g.nodes.filter(n=>n.id==='r').length,1);assert.ok(!g.nodes.some(n=>n.id==='group:reports'));assert.ok(g.edges.some(e=>e.from==='r'&&e.to==='a'&&e.kind==='input'));assert.ok(g.edges.some(e=>e.from==='r'&&e.to==='b'&&e.kind==='input'));assert.ok(!g.edges.some(e=>e.to==='missing'));});
test('same category uses same color and centers are darker and larger',()=>{assert.equal(m.mapStyle('source','생성형 AI').color,m.mapStyle('source','생성형 AI').color);assert.notEqual(m.mapStyle('source','생성형 AI').color,m.mapStyle('source','제품 설계').color);assert.ok(m.mapStyle('category','생성형 AI').size>m.mapStyle('source','생성형 AI').size);assert.notEqual(m.mapStyle('category','생성형 AI').color,m.mapStyle('source','생성형 AI').color);assert.ok(m.mapStyle('report','정리 문서').size>m.mapStyle('source','제품 설계').size);});
test('category view retains only relevant reports and their real source connections',()=>{const docs=[{id:'a',topic:'생성형 AI'},{id:'b',topic:'제품 설계'}],reports=[{id:'r',ids:['a']},{id:'s',ids:['b']}];let g=m.mapGraph(docs,reports,'생성형 AI');assert.ok(g.nodes.some(n=>n.id==='r'));assert.ok(!g.nodes.some(n=>n.id==='s'));assert.ok(g.edges.some(e=>e.from==='r'&&e.to==='a'&&e.kind==='input'));g=m.mapGraph(docs,reports,'정리 문서');assert.ok(g.nodes.some(n=>n.id==='a'));assert.ok(g.nodes.some(n=>n.id==='b'));assert.ok(g.edges.some(e=>e.from==='r'&&e.to==='a'&&e.kind==='input'));});
test('return from a report restores the originating structure view',()=>{const state={route:'map',topic:'정리 문서',mapMode:'2D',scrollY:320,mapView:{yaw:2,distance:20}};const saved=m.reportReturn(state);state.mapView.yaw=0;assert.equal(saved.route,'map');assert.equal(saved.topic,'정리 문서');assert.equal(saved.mapMode,'2D');assert.equal(saved.scrollY,320);assert.equal(saved.mapView.yaw,2);});
test('additional sources are added once without mutating the current document',()=>{const current=['a','b'],added=['b','c'];assert.deepEqual(m.addDraftSources(current,added),['a','b','c']);assert.deepEqual(current,['a','b']);assert.deepEqual(m.addDraftSources(current,[]),['a','b']);});
test('report nodes have the actual report title as their display name',()=>{const g=m.mapGraph([{id:'a',topic:'공부'}],[{id:'r',title:'시험 핵심 정리',ids:['a']}],'전체');const n=g.nodes.find(n=>n.id==='r');assert.equal(m.mapNodeTitle(n),'시험 핵심 정리');});
test('each report title is a separate category identified by report id',()=>{const ds=[{id:'a',topic:'공부'},{id:'b',topic:'일상'}],rs=[{id:'r1',title:'시험 핵심',ids:['a']},{id:'r2',title:'여행 계획',ids:['b']}];const cats=m.mapCategories(ds,rs);assert.deepEqual(cats.filter(c=>c.type==='report').map(c=>[c.key,c.title,c.count]),[['report:r1','시험 핵심',2],['report:r2','여행 계획',2]]);assert.ok(!cats.some(c=>c.title==='정리 문서'));const g=m.mapGraph(ds,rs,'report:r1');assert.ok(g.nodes.some(n=>n.id==='r1'));assert.ok(g.nodes.some(n=>n.id==='a'));assert.ok(!g.nodes.some(n=>n.id==='r2'||n.id==='b'));assert.ok(g.edges.some(e=>e.from==='r1'&&e.to==='a'));});
test('focused view keeps other nodes and connections as muted context',()=>{const ds=[{id:'a',topic:'공부'},{id:'b',topic:'일상'},{id:'c',topic:'일상'}],rs=[{id:'r',title:'시험',ids:['a']}];const g=m.contextGraph(ds,rs,'공부');assert.equal(g.nodes.find(n=>n.id==='a').muted,false);assert.equal(g.nodes.find(n=>n.id==='b').muted,true);assert.ok(!g.nodes.some(n=>n.id==='group:공부'));assert.ok(g.edges.some(e=>e.from==='group:일상'&&e.to==='b'&&e.muted));assert.ok(!g.edges.some(e=>e.kind==='input'));assert.equal(g.nodes.find(n=>n.id==='r').muted,false);const all=m.contextGraph(ds,rs,'전체');assert.ok(all.nodes.every(n=>!n.muted));});
test('new report category highlights the report and its selected source edges only',()=>{const ds=[{id:'a',topic:'공부'},{id:'b',topic:'일상'},{id:'c',topic:'공부'}],rs=[{id:'new',title:'새 정리',ids:['a','b']},{id:'old',title:'이전',ids:['c']}];const g=m.contextGraph(ds,rs,'report:new');for(const id of ['new','a','b'])assert.equal(g.nodes.find(n=>n.id===id).muted,false);for(const id of ['old','c'])assert.equal(g.nodes.find(n=>n.id===id).muted,true);for(const id of ['a','b'])assert.ok(g.edges.some(e=>e.from==='new'&&e.to===id&&!e.muted));assert.ok(!g.edges.some(e=>e.from==='old'&&e.kind==='input'));});

test('report input edges appear in all view and the selected report category',()=>{const docs=[{id:'a',topic:'공부'},{id:'b',topic:'일상'}],reports=[{id:'r',title:'정리 A',ids:['a','b']},{id:'s',title:'정리 B',ids:['b']}];for(const t of ['공부','일상'])assert.equal(m.contextGraph(docs,reports,t).edges.filter(e=>e.kind==='input').length,0);const all=m.contextGraph(docs,reports,'전체');assert.deepEqual(all.edges.filter(e=>e.kind==='input').map(e=>[e.from,e.to,e.muted]),[['r','a',false],['r','b',false],['s','b',false]]);const selected=m.contextGraph(docs,reports,'report:r');assert.deepEqual(selected.edges.filter(e=>e.kind==='input').map(e=>[e.from,e.to,e.muted]),[['r','a',false],['r','b',false]]);assert.ok(selected.edges.some(e=>e.kind==='category'&&e.muted));});

test('related report points remain active in source categories without input edges',()=>{const docs=[{id:'a',topic:'공부'},{id:'b',topic:'일상'}],reports=[{id:'r',title:'정리',ids:['a']},{id:'s',title:'다른 정리',ids:['b']}];const g=m.contextGraph(docs,reports,'공부');assert.equal(g.nodes.find(n=>n.id==='r').muted,false);assert.equal(g.nodes.find(n=>n.id==='s').muted,true);assert.ok(!g.edges.some(e=>e.kind==='input'));});
test('search report category lists only its current source materials and applies search and filters',()=>{const docs=[{id:'a',title:'강의',body:'내용',topic:'공부',type:'PDF'},{id:'b',title:'메모',body:'내용',topic:'일상',type:'메모'},{id:'c',title:'기타',body:'내용',topic:'공부',type:'PDF'}],reports=[{id:'r',title:'정리 결과',ids:['a','b']}];assert.deepEqual(m.searchMaterials(docs,'','report:r','전체 형식',reports).map(x=>x.id),['a','b']);assert.deepEqual(m.searchMaterials(docs,'강의','report:r','전체 형식',reports).map(x=>x.id),['a']);assert.deepEqual(m.searchMaterials(docs,'','report:r','메모',reports).map(x=>x.id),['b']);assert.deepEqual(m.searchMaterials(docs,'','report:missing','전체 형식',reports),[]);});
test('returning to search from another tab resets category and filters, same tab preserves them',()=>{const current={topic:'report:r',query:'강의',filter:'PDF'};for(const from of ['map','inbox','editor','trash'])assert.deepEqual(m.searchStateAfterNavigation(from,'library',current),{topic:'전체',query:'',filter:'전체 형식'});assert.deepEqual(m.searchStateAfterNavigation('library','library',current),current);assert.deepEqual(m.searchStateAfterNavigation('library','map',current),current);});

test('bulk trash moves only confirmed selected materials and preserves report references and originals',()=>{const docs=[{id:'a',body:'원본 A'},{id:'b',body:'원본 B'},{id:'c',body:'원본 C'}],selected=['a','c'],report={ids:['a','b']};const result=m.trashSelected(docs,selected);assert.deepEqual(result.map(d=>!!d.trash),[true,false,true]);assert.equal(result[0].body,'원본 A');assert.deepEqual(report.ids,['a','b']);assert.equal(docs[0].trash,undefined);assert.deepEqual(m.trashSelected(docs,[]),docs);});
test('permanent deletion only allows trash items without report references',()=>{const docs=[{id:'a',trash:true},{id:'b',trash:true},{id:'c',trash:false}],reports=[{id:'r',ids:['a'],trash:true}];assert.equal(m.deleteCheck('a',docs,reports).reason,'referenced');assert.equal(m.deleteCheck('b',docs,reports).allowed,true);assert.equal(m.deleteCheck('c',docs,reports).reason,'not_trash');assert.equal(m.deleteCheck('missing',docs,reports).reason,'missing');assert.equal(m.deleteCheck('r',docs,reports).allowed,true);});
test('candidate sources also block permanent deletion of referenced original',()=>{const docs=[{id:'a',trash:true}],reports=[{id:'r',ids:[],candidate:{ids:['a']}}];assert.equal(m.deleteCheck('a',docs,reports).reason,'referenced');});

test('large originals are stored, with per-file storage failures isolated',async()=>{
 const saved=[];const files=[{name:'large.pdf',size:150*1024*1024},{name:'one.txt',size:4,text:async()=> 'body'},{name:'bad.exe',size:1},{name:'broken.md',size:1,text:async()=>{throw Error('read')}},{name:'quota.pdf',size:10}];
 const results=await m.prepareInboxFiles(files,i=>'id-'+i,async(id,file)=>{if(file.name==='quota.pdf')throw Error('quota');saved.push(id)});
 assert.deepEqual(results.map(x=>x.status),['partial','ready','unsupported','read_error','storage_error']);
 assert.deepEqual(saved,['id-0','id-1']); assert.equal(results[0].doc.originalStored,true); assert.equal(results[1].doc.body,'body');
});

test('PDF and large text extraction are persisted and failures preserve originals',async()=>{
 const originals=[],texts=[];
 const files=[{name:'big.pdf',size:150*1024*1024},{name:'big.txt',size:8*1024*1024},{name:'scan.pdf',size:123}];
 const results=await m.prepareInboxFiles(files,i=>'x'+i,async(id)=>originals.push(id),async(file)=>file.name==='scan.pdf'?{text:'',warnings:['no text']}:{text:'searchable '+file.name,warnings:[]},async(id,text)=>texts.push([id,text]));
 assert.deepEqual(results.map(x=>x.status),['ready','ready','partial']);
 assert.deepEqual(originals,['x0','x1','x2']);assert.equal(results[0].doc.bodyStored,true);assert.match(results[1].doc.body,/big.txt/);assert.equal(texts.length,2);
});

test('instruction documents must remain available, readable and allowed',()=>{
 const docs=[{id:'a',status:'ready'},{id:'rules',status:'ready'},{id:'bad',status:'partial'},{id:'private',status:'ready',local:true}];
 assert.equal(m.validate(['a'],'시험 준비',docs,['rules']),'');
 for(const id of ['missing','bad'])assert.ok(m.validate(['a'],'시험 준비',docs,[id]));
 assert.equal(m.validate(['a'],'시험 준비',docs,['private']),'');
});
test('report instruction references prevent permanent deletion',()=>{
 const docs=[{id:'rules',trash:true}];
 assert.equal(m.deleteCheck('rules',docs,[{title:'공부',ids:[],instructionIds:['rules']}]).reason,'referenced');
 assert.equal(m.deleteCheck('rules',docs,[{title:'공부',ids:[],candidate:{ids:[],instructionIds:['rules']}}]).reason,'referenced');
});

test('new document requires two distinct source materials, not instruction attachments',()=>{
 const docs=[{id:'a',status:'ready'},{id:'b',status:'ready'},{id:'guide',status:'ready'}];
 assert.ok(m.validateCreation(['a'],'정리',docs,['guide']));
 assert.ok(m.validateCreation(['a','a'],'정리',docs));
 assert.equal(m.validateCreation(['a','b'],'정리',docs), '');
 assert.ok(m.validateCreation(['a','missing'],'정리',docs));
});

test('deleting a report category removes only the report and its graph connections',()=>{
 const docs=[{id:'a',topic:'자동 분류',status:'ready'},{id:'b',topic:'자동 분류',status:'ready'}];
 const reports=[{id:'r',title:'내 정리',ids:['a','b'],trash:false}];
 const next=m.trashReportCategory(reports,'r');
 assert.equal(next[0].trash,true);assert.equal(reports[0].trash,false);
 assert.deepEqual(docs.map(d=>d.id),['a','b']);assert.equal(docs.some(d=>d.trash),false);
 assert.equal(m.mapCategories(docs,next).some(c=>c.key==='report:r'),false);
 assert.equal(m.mapGraph(docs,next,'전체').edges.some(e=>e.from==='r'),false);
 assert.equal(m.mapCategories(docs,next).some(c=>c.key==='자동 분류'),true);
});
test('automatic categories cannot be deleted through report category operation',()=>{
 const reports=[{id:'r',title:'내 정리',ids:[]}];
 assert.deepEqual(m.trashReportCategory(reports,'자동 분류'),reports);
});
test('entering structure from another tab shows all materials, while the same tab keeps its category',()=>{
 for(const from of ['library','inbox','trash']) assert.equal(m.mapTopicAfterNavigation(from,'map','report:r'),'전체');
 assert.equal(m.mapTopicAfterNavigation('map','map','생성형 AI'),'생성형 AI');
 assert.equal(m.mapTopicAfterNavigation('map','library','생성형 AI'),'생성형 AI');
});
test('unfinished materials are separated above ready items while preserving pinned reports and sort order',()=>{
 const items=[{kind:'report',item:{id:'r'},pinned:true},{kind:'source',item:{id:'ready',status:'ready'}},{kind:'source',item:{id:'waiting',status:'queued'}},{kind:'source',item:{id:'partial',status:'partial'}},{kind:'source',item:{id:'working',status:'working'}},{kind:'source',item:{id:'attention',status:'attention'}},{kind:'report',item:{id:'other'}}];
 const groups=m.groupByReadingState(items);
 assert.deepEqual(groups.pinned.map(x=>x.item.id),['r']);
 assert.deepEqual(groups.pending.map(x=>x.item.id),['waiting','partial','working','attention']);
 assert.deepEqual(groups.ready.map(x=>x.item.id),['ready','other']);
});
test('summary work does not move a fully extracted document into the reading queue',()=>{
 const states=['pending','working','analyzing','stopped','done'];
 const items=states.map(state=>({kind:'source',item:{id:state,status:'ready',summaryState:state}}));
 const groups=m.groupByReadingState(items);
 assert.deepEqual(groups.pending,[]);
 assert.deepEqual(groups.ready.map(x=>x.item.id),states);
});
test('code files can be added to the library',async()=>{const files=[{name:'main.c',size:10},{name:'image.h',size:10}];const out=await m.prepareInboxFiles(files,i=>'c'+i,async()=>{},async()=>({text:'int value;',warnings:[]}),async()=>{});assert.deepEqual(out.map(x=>x.status),['ready','ready']);});
test('search matches only literal title or body, never notes, category, or report purpose',()=>{
 const docs=[{id:'a',title:'문서',body:'본문',topic:'분류용',note:'메모용',summary:'요약용'},{id:'b',title:'다른 문서',body:'Neural Network 설명',topic:'분류'}];
 for(const q of ['분류용','메모용','요약용','문서 본문'])assert.deepEqual(m.searchMaterials(docs,q,'전체','전체 형식').map(x=>x.id),[]);
 assert.deepEqual(m.searchMaterials(docs,'NEURAL network','전체','전체 형식').map(x=>x.id),['b']);
 const reports=[{id:'r',title:'정리 제목',text:'실제 본문',purpose:'목적용',ids:['a']}];
 assert.deepEqual(m.libraryItems([],'전체',reports,'목적용').map(x=>x.item.id),[]);
 assert.deepEqual(m.libraryItems([],'report:r',reports,'찾지못함').map(x=>x.item.id),[]);
 assert.deepEqual(m.libraryItems([],'report:r',reports,'제목').map(x=>x.item.id),['r']);
});
test('3D layout spreads categories, documents and reports through depth while retaining groups',()=>{
 const topics=['A','B','C','D'];const docs=topics.flatMap((topic,i)=>Array.from({length:12},(_,j)=>({id:`${i}-${j}`,title:`자료 ${j}`,topic})));
 const graph=m.contextGraph(docs,[{id:'r1',title:'정리1',ids:['0-0']},{id:'r2',title:'정리2',ids:['1-0']}],'전체');const before=JSON.stringify(graph.nodes);
 const positioned=m.layoutMap3D(graph.nodes,topics),again=m.layoutMap3D(graph.nodes,topics);
 assert.equal(JSON.stringify(graph.nodes),before);assert.deepEqual(positioned,again);
 const cats=positioned.filter(n=>n.type==='category');assert.ok(Math.max(...cats.map(n=>n.z))-Math.min(...cats.map(n=>n.z))>3);
 const sources=positioned.filter(n=>n.type==='source');assert.ok(Math.max(...sources.map(n=>n.z))-Math.min(...sources.map(n=>n.z))>4.8);
 assert.ok(positioned.filter(n=>n.type==='report').some(n=>Math.abs(n.z)>1));
 for(const source of sources){const center=cats.find(c=>c.title===source.item.topic);assert.ok(Math.hypot(source.x-center.x,source.y-center.y,source.z-center.z)<5);}
 assert.ok(positioned.every(n=>[n.x,n.y,n.z].every(Number.isFinite)));
 // Category and report centers retain the previous spacing and 60% depth.
 for(const [id,x,y,z] of [
  ['group:A',2.5345549483137946*1.15,3.375*1.15,2.6096754997466753*1.15*.6]]){
  const n=positioned.find(n=>n.id===id);assert.ok(Math.abs(n.x-x)<1e-9);assert.ok(Math.abs(n.y-y)<1e-9);assert.ok(Math.abs(n.z-z)<1e-9);
 }
});
test('3D positions remain stable when focusing a category or report',()=>{
 const docs=Array.from({length:8},(_,i)=>({id:'d'+i,topic:i%2?'B':'A'})),reports=[{id:'r',ids:['d0','d1']}],topics=['A','B'];
 const all=m.layoutMap3D(m.contextGraph(docs,reports,'전체').nodes,topics),focus=m.layoutMap3D(m.contextGraph(docs,reports,'A').nodes,topics);
 for(const n of focus){const p=all.find(x=>x.id===n.id);assert.deepEqual([n.x,n.y,n.z],[p.x,p.y,p.z]);}
});

test('3D source distances vary modestly and remain stable when input order changes',()=>{
 const docs=Array.from({length:20},(_,i)=>({id:'material-'+i,topic:'A'}));
 const graph=m.contextGraph(docs,[],'전체');
 const nodes=m.layoutMap3D(graph.nodes,['A']);const center=nodes.find(n=>n.type==='category');
 const distances=nodes.filter(n=>n.type==='source').map(n=>Math.hypot(n.x-center.x,n.y-center.y,(n.z-center.z)/.6));
 const base=2.5+Math.min(1.8,Math.sqrt(docs.length)*.28);
 assert.ok(Math.max(...distances)-Math.min(...distances)>.4,'자료마다 중심에서 떨어진 거리가 달라야 함');
 assert.ok(distances.every(d=>d>=base*.85-1e-9&&d<=base*1.15+1e-9),'거리 변화는 제한된 범위여야 함');
 const reordered=m.layoutMap3D(m.contextGraph([...docs].reverse(),[],'전체').nodes,['A']);
 for(const n of nodes){const other=reordered.find(x=>x.id===n.id);assert.deepEqual([n.x,n.y,n.z],[other.x,other.y,other.z]);}
});

test('자료 상태가 AI 판독 검토만 필요하면 정리 요청을 허용한다',()=>{
 const docs=[{id:'a',status:'partial',reason:'이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.'},{id:'b',status:'ready'}];
 assert.equal(m.validateCreation(['a','b'],'복습',docs),'');
 assert.notEqual(m.validateCreation(['a','b'],'복습',[{...docs[0],reason:'암호로 일부 판독 실패'},docs[1]]),'');
});

test('검색 결과 전체 선택은 보이는 자료만 토글하고 다른 선택을 보존한다',()=>{
 const visible=['a','b'],selected=['outside','a'];
 assert.equal(m.allVisibleSelected(visible,selected),false);
 assert.deepEqual(m.toggleVisibleSelection(visible,selected),['outside','a','b']);
 assert.equal(m.allVisibleSelected(visible,['outside','a','b']),true);
 assert.deepEqual(m.toggleVisibleSelection(visible,['outside','a','b']),['outside']);
 assert.equal(m.allVisibleSelected([],['outside']),false);
 assert.deepEqual(m.toggleVisibleSelection([],['outside']),['outside']);
 assert.deepEqual(m.toggleVisibleSelection(['a','a'],[]),['a']);
});
test('3D report centers avoid categories and categories receive distinct colors',()=>{
 const topics=['A','B','C','D','E','F','G'];
 const docs=topics.map((topic,i)=>({id:'d'+i,topic}));
 const reports=topics.map((_,i)=>({id:'r'+i,title:'정리'+i,ids:['d0']}));
 const nodes=m.layoutMap3D(m.contextGraph(docs,reports,'전체').nodes,topics);
 const centers=nodes.filter(n=>n.type==='category'||n.type==='report');
 for(let i=0;i<centers.length;i++)for(let j=i+1;j<centers.length;j++)assert.ok(Math.hypot(centers[i].x-centers[j].x,centers[i].y-centers[j].y,centers[i].z-centers[j].z)>=3,'centers must be separated');
 const colors=topics.map(t=>m.mapStyle('category',t,topics).color);
 assert.equal(new Set(colors).size,topics.length);
});
test('report connection routes around unrelated category clusters',()=>{
 const start={x:-8,y:0,z:0},end={x:8,y:0,z:0};
 const obstacles=[{x:0,y:0,z:0,radius:3}];
 const path=m.routeMapEdge(start,end,obstacles);
 assert.ok(path.length>2);
 for(let i=1;i<path.length;i++){
  const a=path[i-1],b=path[i],v=[b.x-a.x,b.y-a.y,b.z-a.z],w=[-a.x,-a.y,-a.z];
  const t=Math.max(0,Math.min(1,(v[0]*w[0]+v[1]*w[1]+v[2]*w[2])/(v[0]**2+v[1]**2+v[2]**2)));
  assert.ok(Math.hypot(a.x+t*v[0],a.y+t*v[1],a.z+t*v[2])>=3);
 }
});

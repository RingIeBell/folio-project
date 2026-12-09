(function(root){const model={
 prepareInboxFiles:async(files,makeId,storeFile,extractFile,storeText)=>Promise.all(Array.from(files,async(file,i)=>{
   const name=file.name||'';
   if(!/\.(txt|md|pdf|hwp|hwpx|docx|pptx|xlsx|csv|png|jpg|jpeg|json|c|h|cc|cpp|cxx|hpp|hxx|py|java|js|jsx|ts|tsx|css|html|sql|sh|ps1|xml|yaml|yml|ini|toml)$/i.test(name))return {name,status:'unsupported'};
   const id=makeId(i);let result;
   if(!extractFile){const ready=/\.(txt|md)$/i.test(name)&&file.size<=2*1024*1024;try{result={text:ready?await file.text():'',warnings:ready?[]:['본문 검색 미지원']};}catch{return {name,status:'read_error'};}}
   try{await storeFile(id,file);}catch{return {name,status:'storage_error'};}
   if(extractFile){try{result=await extractFile(file);}catch{result={text:'',warnings:['본문을 추출하지 못했습니다.']};}}
   let body=result.text||'',bodyStored=false;
   if(body&&storeText){try{await storeText(id,body);bodyStored=true;}catch{body='';result.warnings.push('본문 저장 공간 부족');}}
   const status=body&&!result.warnings.length?'ready':'partial';
   return {name,status,doc:{id,title:name,type:name.split('.').pop().toUpperCase(),topic:'제품 설계',pages:'추가한 파일',date:'방금',status,originalStored:true,bodyStored,color:'sage note',sub:status==='ready'?'본문 검색 준비':result.warnings.join(' · ')||'본문 추출 결과 없음',loc:'추가한 자료 · 본문',body:body||'원본은 보관되었지만 검색할 본문이 없습니다.'}};
 })),
 toggle:(ids,id)=>ids.includes(id)?ids.filter(x=>x!==id):[...new Set([...ids,id])],
 allVisibleSelected:(visible,selected)=>visible.length>0&&visible.every(id=>selected.includes(id)),
 toggleVisibleSelection:(visible,selected)=>{const ids=[...new Set(visible)],all=ids.length>0&&ids.every(id=>selected.includes(id)),shown=new Set(ids);return all?selected.filter(id=>!shown.has(id)):[...new Set([...selected,...ids])];},
 validate:(ids,purpose,docs,instructionIds=[])=>{if(!ids.length)return '정리할 자료를 하나 이상 선택해 주세요.';if(!purpose.trim())return '어떤 목적으로 정리할지 적어 주세요.';if([...purpose.trim()].length>4000)return '정리 목적은 4,000자 이내로 적어 주세요.';if(ids.length>100)return '자료는 100개까지 선택할 수 있어요.';for(const id of [...new Set([...ids,...instructionIds])]){const d=docs.find(x=>x.id===id&&!x.trash);if(!d)return '선택한 자료가 변경됐어요. 선택 목록을 확인해 주세요.';if(d.status!=='ready'&&!(d.status==='partial'&&d.reason==='이미지 글자는 AI가 판독했으며 원문 확인이 필요합니다.'))return '판독이 불완전한 자료가 있어요. 확인 후 선택에서 제외해 주세요.';}return '';},
 validateCreation:(ids,purpose,docs,instructionIds=[])=>new Set(ids).size<2?'정리 문서를 만들려면 자료가 2개 이상 필요해요.':model.validate(ids,purpose,docs,instructionIds),
 canApply:(report,candidate)=>report.revision===candidate.base,
 editSource:(doc,edit)=>{const title=edit.title.trim();if(!title)throw new Error('자료 제목을 입력해 주세요.');return {...doc,originalTitle:doc.originalTitle||doc.title,title,summary:edit.summary,note:edit.note};},
 captureReturn:({route,topic,query,filter,list,scrollY})=>({route,topic,query,filter,list,scrollY}),
 reportReturn:({route,topic,query,filter,list,mapMode,mapView,scrollY})=>({route,topic,query,filter,list,mapMode,mapView:JSON.parse(JSON.stringify(mapView)),scrollY}),
 reportDestination:saved=>saved&&['map','library'].includes(saved.route)?saved:{route:'library',topic:'전체',query:'',filter:'전체 형식',list:false,scrollY:0},
 reportFormats:[{id:'concept',title:'개념 중심',description:'핵심 개념과 정의, 예시를 묶어요.'},{id:'steps',title:'단계별',description:'과정과 흐름을 순서대로 살펴봐요.'},{id:'comparison',title:'비교 중심',description:'공통점과 차이, 조건을 비교해요.'},{id:'questions',title:'질문과 답변',description:'질문에 답하며 내용을 확인해요.'}],
 searchMaterials:(docs,query,topic,filter,reports=[])=>{const report=topic.startsWith('report:')?reports.find(r=>!r.trash&&r.id===topic.slice(7)):null;return docs.filter(d=>!d.trash&&(topic==='전체'||(topic.startsWith('report:')?!!report&&report.ids.includes(d.id):d.topic===topic))&&(filter==='전체 형식'||d.type===filter)&&[d.title||'',d.body||''].some(text=>text.toLowerCase().includes(query.trim().toLowerCase())));},
 sortLibraryItems:(items,key='created',direction='desc')=>{const sign=direction==='asc'?1:-1,collator=new Intl.Collator('ko',{numeric:true,sensitivity:'base'});const val=x=>{const d=x.item;if(key==='name')return (d.title||'').trim()||null;if(key==='size')return Number.isFinite(d.sizeBytes)?d.sizeBytes:(x.kind==='report'?new TextEncoder().encode(d.text||'').length:null);if(key==='modified')return Number.isFinite(d.modifiedAt)?d.modifiedAt:(Number.isFinite(d.modified_at)?d.modified_at*1000:null);return Number.isFinite(d.createdAt)?d.createdAt:(Number.isFinite(d.created_at)?d.created_at*1000:(Date.parse(d.date)||null));};return items.map((item,index)=>({item,index,value:val(item)})).sort((a,b)=>{if(a.item.pinned!==b.item.pinned&&(a.item.pinned||b.item.pinned))return a.item.pinned?-1:1;if(a.value===null||b.value===null)return a.value===b.value?a.index-b.index:a.value===null?1:-1;const diff=key==='name'?collator.compare(a.value,b.value):a.value-b.value;return diff?diff*sign:a.index-b.index;}).map(x=>x.item);},
 reportBelongsToTopic:(report,docs,topic)=>!report.trash&&docs.some(d=>!d.trash&&d.topic===topic&&(report.ids||[]).includes(d.id)),
 libraryItems:(docs,topic,reports=[],query='',filter='전체 형식',sortKey='created',direction='desc',allDocs=docs)=>{const report=topic.startsWith('report:')?reports.find(r=>!r.trash&&r.id===topic.slice(7)):null;const sources=(filter==='정리 문서'?[]:docs).map(item=>({kind:'source',item}));const q=query.trim().toLowerCase(),reportMatches=r=>[r.title||'',r.text||''].some(text=>text.toLowerCase().includes(q));if(topic!=='전체'){const related=report?(reportMatches(report)?[{kind:'report',item:report,pinned:true}]:[]):topic.startsWith('report:')||!['전체 형식','정리 문서'].includes(filter)?[]:reports.filter(r=>model.reportBelongsToTopic(r,allDocs,topic)&&reportMatches(r)).map(item=>({kind:'report',item,pinned:false}));return model.sortLibraryItems([...related,...sources],sortKey,direction);}const items=filter==='전체 형식'||filter==='정리 문서'?reports.filter(r=>!r.trash&&reportMatches(r)).map(item=>({kind:'report',item,pinned:false})):[];return model.sortLibraryItems([...sources,...items],sortKey,direction);},
 groupByReadingState:items=>{const groups={pinned:[],pending:[],ready:[]};for(const x of items){if(x.pinned)groups.pinned.push(x);else if(x.kind==='source'&&['queued','working','partial','attention','loading'].includes(x.item.status))groups.pending.push(x);else groups.ready.push(x);}return groups;},
 showTray:(route,selected)=>(route==='map'||route==='library')&&selected.length>0,
 trashReportCategory:(reports,id)=>reports.map(r=>r.id===id&&!r.trash?{...r,trash:true}:r),
 trashSelected:(docs,ids)=>{const selected=new Set(ids);return docs.map(d=>selected.has(d.id)?{...d,trash:true}:d);},
 deleteCheck:(id,docs,reports)=>{const doc=docs.find(d=>d.id===id),item=doc||reports.find(r=>r.id===id);if(!item)return {allowed:false,reason:'missing',references:[]};if(!item.trash)return {allowed:false,reason:'not_trash',references:[]};const includes=x=>(x?.ids||[]).includes(id)||(x?.instructionIds||[]).includes(id);const references=doc?reports.filter(r=>includes(r)||includes(r.candidate)||(r.variants||[]).some(v=>includes(v.content))).map(r=>r.title||'정리 문서'):[];return references.length?{allowed:false,reason:'referenced',references}:{allowed:true,reason:'',references:[]};},
 selectionAfterNavigation:(previous,next,selected)=>((previous==='editor'?'reports':previous)===(next==='editor'?'reports':next)?[...selected]:[]),
 mapTopicAfterNavigation:(previous,next,topic)=>previous!==next&&next==='map'?'전체':topic,
 searchStateAfterNavigation:(previous,next,state)=>previous!=='library'&&next==='library'?{topic:'전체',query:'',filter:'전체 형식'}:{...state},
 layoutMap3D:(nodes,topics)=>{
   const names=[...new Set(topics)].sort((a,b)=>String(a).localeCompare(String(b),'ko'));
   const sphere=(i,n,phase)=>{const y=1-2*(i+.5)/Math.max(1,n),r=Math.sqrt(Math.max(0,1-y*y)),a=i*2.399963229728653+phase;return {x:r*Math.cos(a),y,z:r*Math.sin(a)};};
   const centers=new Map(names.map((name,i)=>{if(names.length===1)return [name,{x:0,y:0,z:0}];const p=sphere(i,names.length,.8);return [name,{x:p.x*5.5*1.15,y:p.y*4.5*1.15,z:p.z*5.5*1.15}];}));
   const groups=new Map();for(const node of nodes)if(node.type==='source'){const key=node.item.topic;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(node.id);}
   for(const ids of groups.values())ids.sort((a,b)=>String(a).localeCompare(String(b)));
   const reports=nodes.filter(n=>n.type==='report').map(n=>n.id).sort((a,b)=>String(a).localeCompare(String(b)));
   const occupied=[...centers.values()].map(p=>({x:p.x,y:p.y,z:p.z*.6}));const reportCenters=new Map();for(const id of reports){let chosen;for(let attempt=0;attempt<10000;attempt++){const p=sphere(attempt,10000,1.6),radius=9+Math.floor(attempt/80)*2;const candidate={x:p.x*radius,y:p.y*radius,z:p.z*radius*.6};if(occupied.every(q=>Math.hypot(candidate.x-q.x,candidate.y-q.y,candidate.z-q.z)>=3.5)){chosen=candidate;break;}}if(!chosen)throw new Error('Unable to position report');occupied.push(chosen);reportCenters.set(id,chosen);}
   return nodes.map(node=>{let position;if(node.type==='category')position=centers.get(node.title)||{x:0,y:0,z:0};
     else if(node.type==='report'){const p=reportCenters.get(node.id);position={x:p.x,y:p.y,z:p.z/.6};}
     else{const ids=groups.get(node.item.topic)||[node.id],i=ids.indexOf(node.id),center=centers.get(node.item.topic)||{x:0,y:0,z:0},p=sphere(i,ids.length,.7);let hash=2166136261;for(const c of String(node.id))hash=Math.imul(hash^c.charCodeAt(0),16777619)>>>0;const radius=(2.5+Math.min(1.8,Math.sqrt(ids.length)*.28))*(.85+(hash%301)/1000);position={x:center.x+p.x*radius,y:center.y+p.y*radius,z:center.z+p.z*radius};}
     return {...node,...position,z:position.z*.6};});
 },
 routeMapEdge:(start,end,obstacles)=>{
   const distance=(a,b,o)=>{const dx=b.x-a.x,dy=b.y-a.y,dz=b.z-a.z,den=dx*dx+dy*dy+dz*dz;if(!den)return Math.hypot(a.x-o.x,a.y-o.y,a.z-o.z);const t=Math.max(0,Math.min(1,((o.x-a.x)*dx+(o.y-a.y)*dy+(o.z-a.z)*dz)/den));return Math.hypot(a.x+t*dx-o.x,a.y+t*dy-o.y,a.z+t*dz-o.z);};
   const clear=(a,b)=>obstacles.every(o=>distance(a,b,o)>=o.radius);
   if(clear(start,end))return [start,end];
   const mid={x:(start.x+end.x)/2,y:(start.y+end.y)/2,z:(start.z+end.z)/2};
   for(let radius=4;radius<=100;radius+=2)for(let i=0;i<72;i++){const y=1-2*(i+.5)/72,r=Math.sqrt(1-y*y),angle=i*2.399963229728653;const waypoint={x:mid.x+radius*r*Math.cos(angle),y:mid.y+radius*y,z:mid.z+radius*r*Math.sin(angle)};if(clear(start,waypoint)&&clear(waypoint,end))return [start,waypoint,end];}
   return [start,end];
 },
 mapPoint:(point,width,height)=>({x:(point.x*.5+.5)*width,y:(-.5*point.y+.5)*height}),
 addDraftSources:(existing,added)=>[...new Set([...existing,...added])],
 mapNodeTitle:node=>node.type==='category'?node.title:node.item.title,
 mapCategories:(docs,reports)=>[...[...new Set(docs.filter(d=>!d.trash).map(d=>d.topic))].map(t=>({key:t,title:t,type:'topic',count:docs.filter(d=>!d.trash&&d.topic===t).length+reports.filter(r=>model.reportBelongsToTopic(r,docs,t)).length})),...reports.filter(r=>!r.trash).map(r=>({key:'report:'+r.id,title:r.title,type:'report',reportId:r.id,count:1+new Set(r.ids.filter(id=>docs.some(d=>!d.trash&&d.id===id))).size}))],
 mapStyle:(type,topic,topics=[])=>{
   if(topics.length){const names=[...new Set(topics)].sort((a,b)=>String(a).localeCompare(String(b),'ko'));const i=names.indexOf(topic);if(i>=0){const hue=Math.round(i*360/names.length);const center=type==='category'||type==='report';return {color:`hsl(${hue}, ${center?65:72}%, ${center?38:58}%)`,size:center?.40:.22};}}
   const palette=[['#3985b6','#174d71'],['#42a58b','#17614e'],['#5792a8','#28566d'],['#73a896','#285f51'],['#688bd0','#364d85']];
   const fixed={'생성형 AI':0,'제품 설계':1,'정리 문서':2};let hash=0;for(const c of (topic||''))hash=(hash*31+c.charCodeAt(0))>>>0;
   const pair=palette[fixed[topic]??(hash%palette.length)];const center=type==='category'||type==='report';return {color:pair[center?1:0],size:center?.40:.22};
 },
 mapGraph:(docs,reports,topic)=>{
   const available=docs.filter(d=>!d.trash), existing=new Set(available.map(d=>d.id));
   const chosen=topic.startsWith('report:')?reports.find(r=>!r.trash&&r.id===topic.slice(7)):null;
   const base=topic==='전체'?available:chosen?available.filter(d=>chosen.ids.includes(d.id)):topic==='정리 문서'?available.filter(d=>reports.some(r=>!r.trash&&r.ids.includes(d.id))):available.filter(d=>d.topic===topic);
   const baseIds=new Set(base.map(d=>d.id));
   const related=reports.filter(r=>!r.trash&&(topic==='전체'||(chosen?r.id===chosen.id:topic==='정리 문서'||r.ids.some(id=>baseIds.has(id)))));
   const nodes=[...base.map(d=>({id:d.id,type:'source',item:d})),...related.map(r=>({id:r.id,type:'report',item:r}))];
   const edges=[];
   if(topic==='전체'){for(const t of [...new Set(available.map(d=>d.topic))])nodes.push({id:'group:'+t,type:'category',title:t});for(const d of base)edges.push({from:'group:'+d.topic,to:d.id,kind:'category'});}
   for(const r of related)for(const id of new Set(r.ids))if(existing.has(id)&&baseIds.has(id))edges.push({from:r.id,to:id,kind:'input'});
   return {nodes,edges};
 },
 contextGraph:(docs,reports,topic)=>{
   const all=model.mapGraph(docs,reports,'전체');
   if(topic==='전체')return {nodes:all.nodes.map(n=>({...n,muted:false})),edges:all.edges.map(e=>({...e,muted:false}))};
   const focused=model.mapGraph(docs,reports,topic),isReport=topic.startsWith('report:'),ids=new Set(focused.nodes.map(n=>n.id));
   const excluded=topic.startsWith('report:')?null:'group:'+topic;
   const nodes=all.nodes.filter(n=>n.id!==excluded).map(n=>({...n,muted:!ids.has(n.id)}));
   const visible=new Set(nodes.map(n=>n.id));
   const edges=all.edges.filter(e=>visible.has(e.from)&&visible.has(e.to)&&(e.kind!=='input'||(isReport&&e.from===topic.slice(7)))).map(e=>({...e,muted:!(ids.has(e.from)&&ids.has(e.to))}));
   return {nodes,edges};
 }
};if(typeof module!=='undefined')module.exports=model;else root.FolioModel=model;})(globalThis);

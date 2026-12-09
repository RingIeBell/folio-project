(function(root){
 'use strict';
 function resolve(text,rows){
  const found=[];
  for(const row of rows||[]){
   if(!row||typeof row.quote!=='string'||!row.quote)continue;
   let start=row.start;
   const contextual=typeof row.prefix!=='string'||typeof row.suffix!=='string'||
      (text.slice(Math.max(0,start-row.prefix.length),start)===row.prefix&&text.slice(start+row.quote.length,start+row.quote.length+row.suffix.length)===row.suffix);
   if(!Number.isInteger(start)||text.slice(start,start+row.quote.length)!==row.quote||!contextual){
    start=text.indexOf(row.quote);
    if(start<0||text.indexOf(row.quote,start+1)!==-1)continue;
   }
   const end=start+row.quote.length;
   if(found.some(x=>start<x.end&&end>x.start))continue;
   found.push({...row,start,end});
  }
  return found.sort((a,b)=>a.start-b.start);
 }
 function nodes(container){
  const walker=document.createTreeWalker(container,NodeFilter.SHOW_TEXT),result=[];let node,offset=0;
  while((node=walker.nextNode())){
   if(node.parentElement?.closest('button,.report-figure'))continue;
   result.push({node,start:offset,end:offset+node.data.length});offset+=node.data.length;
  }
  return result;
 }
 function text(container){return nodes(container).map(x=>x.node.data).join('');}
 function selection(container,selection){
  if(!selection||selection.rangeCount!==1||selection.isCollapsed)return null;
  const range=selection.getRangeAt(0);
  if(!container.contains(range.startContainer)||!container.contains(range.endContainer))return null;
  let start=null,end=null,quote='';
  for(const item of nodes(container)){
   if(!range.intersectsNode(item.node))continue;
   const a=range.startContainer===item.node?range.startOffset:0;
   const b=range.endContainer===item.node?range.endOffset:item.node.data.length;
   if(b<=a)continue;
   if(start===null)start=item.start+a;
   end=item.start+b;quote+=item.node.data.slice(a,b);
  }
  if(start===null||!quote.trim()||quote.length>2000||end-start!==quote.length)return null;
  const all=text(container);
  return {start,end,quote,prefix:all.slice(Math.max(0,start-20),start),suffix:all.slice(end,end+20)};
 }
 function apply(container,rows){
  const all=nodes(container),resolved=resolve(all.map(x=>x.node.data).join(''),rows);
  for(const item of all){
   const hits=resolved.filter(h=>h.start<item.end&&h.end>item.start);
   if(!hits.length)continue;
   const fragment=document.createDocumentFragment();let cursor=0;
   for(const h of hits){
    const start=Math.max(h.start,item.start)-item.start,end=Math.min(h.end,item.end)-item.start;
    if(start>cursor)fragment.append(document.createTextNode(item.node.data.slice(cursor,start)));
    const mark=document.createElement('mark');mark.className='study-highlight';mark.dataset.action='highlight-remove';mark.dataset.id=h.id;
    mark.setAttribute('role','button');mark.tabIndex=0;mark.setAttribute('aria-label','형광펜 표시 해제');mark.textContent=item.node.data.slice(start,end);fragment.append(mark);cursor=end;
   }
   if(cursor<item.node.data.length)fragment.append(document.createTextNode(item.node.data.slice(cursor)));
   item.node.replaceWith(fragment);
  }
  return resolved;
 }
 const api={resolve,text,selection,apply};
 if(typeof module!=='undefined')module.exports=api;else root.FolioHighlights=api;
})(globalThis);

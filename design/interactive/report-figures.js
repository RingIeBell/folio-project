(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.FolioFigures=factory();})(typeof globalThis==='object'?globalThis:this,function(){
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function render(f,index,reportId){
    if(f.kind==='source')return '<span class="report-figure"><span class="figure-label">원본 자료의 그림 · 인용 위치</span><img loading="lazy" src="/api/reports/'+encodeURIComponent(reportId)+'/figures/'+index+'" alt="인용한 원본 자료의 그림 또는 해당 페이지"/><span class="figure-caption">원본 자료의 그림 또는 해당 페이지입니다.</span></span>';
    if(f.kind!=='diagram'||!Array.isArray(f.nodes)||f.nodes.length<2||f.nodes.length>6)return '';
    const nodes=f.nodes, rows=nodes.length, height=rows*90+10, center=280;
    const boxes=nodes.map((n,i)=>{const parts=Array.from(String(n)).slice(0,60).join('').match(/.{1,20}/gu)||[''];return '<rect x="85" y="'+(i*90+8)+'" width="390" height="70" rx="9" fill="#e8f3f1" stroke="#7baba8"/><text x="'+center+'" y="'+(i*90+31)+'" text-anchor="middle">'+parts.map((p,j)=>'<tspan x="'+center+'" dy="'+(j?'17':'0')+'">'+esc(p)+'</tspan>').join('')+'</text>';}).join('');
    const edges=(Array.isArray(f.edges)?f.edges:[]).filter(e=>Number.isInteger(e.from)&&Number.isInteger(e.to)&&e.from>=0&&e.to>=0&&e.from<rows&&e.to<rows&&e.from!==e.to).map(e=>{const y1=e.from*90+43,y2=e.to*90+43;return '<path d="M 475 '+y1+' C 535 '+y1+', 535 '+y2+', 480 '+y2+'" fill="none" stroke="#53898a" stroke-width="2" marker-end="url(#arrow-'+index+')"/><text x="510" y="'+((y1+y2)/2-4)+'" text-anchor="middle" font-size="10">'+esc(String(e.label||'').slice(0,12))+'</text>';}).join('');
    return '<span class="report-figure"><span class="figure-label">AI가 만든 설명 그림 · 출처 기반</span><span class="figure-title">'+esc(f.title||'설명 그림')+'</span><svg viewBox="0 0 560 '+height+'" role="img" aria-label="'+esc(f.title||'설명 그림')+'"><defs><marker id="arrow-'+index+'" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8 Z" fill="#53898a"/></marker></defs>'+edges+boxes+'</svg><span class="figure-caption">AI가 원문을 바탕으로 구성한 도식입니다. 인용한 원문과 함께 확인하세요.</span></span>';
  }
  return {render};
});

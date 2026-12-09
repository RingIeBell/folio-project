"""Bounded, source-linked illustrations returned by the report model."""
import re
from pathlib import PurePath

IMAGE_EXTENSIONS={'.png','.jpg','.jpeg','.webp','.gif'}
VISUAL=re.compile(r'그림|도표|그래프|다이어그램|사진|이미지|figure|diagram|chart|image',re.I)

def candidates(snapshot):
    result=[]
    for item in snapshot:
        if item.get('role')!='source':continue
        ext=PurePath(item.get('name','')).suffix.lower()
        for p in item.get('passages',[]):
            if ext in IMAGE_EXTENSIONS or (ext=='.pdf' and re.search(r'\d+쪽',p.get('locator',''))) or (ext in {'.hwp','.hwpx','.docx'} and re.fullmatch(r'내부 그림 [1-9]\d*',p.get('locator',''))):
                result.append({'id':item['id'],'seq':p['seq']})
                if len(result)>=100:return result
    return result

def validate(figures,refs,available):
    if not isinstance(figures,list):return []
    allowed={(v['id'],v['seq']) for v in available}
    result=[]
    for f in figures[:12]:
        if not isinstance(f,dict):continue
        citation=f.get('citation')
        if type(citation) is not int or not 1<=citation<=len(refs):continue
        ref=refs[citation-1]
        if f.get('kind')=='source':
            if (ref['id'],ref['seq']) in allowed:result.append({'kind':'source','citation':citation})
        elif f.get('kind')=='diagram':
            title,nodes,edges=f.get('title'),f.get('nodes'),f.get('edges',[])
            if not isinstance(title,str) or not 1<=len(title.strip())<=100 or not isinstance(nodes,list) or not 2<=len(nodes)<=6 or not isinstance(edges,list) or len(edges)>10:continue
            if any(not isinstance(n,str) or not 1<=len(n.strip())<=60 for n in nodes):continue
            if any(not isinstance(e,dict) or type(e.get('from')) is not int or type(e.get('to')) is not int or not 0<=e['from']<len(nodes) or not 0<=e['to']<len(nodes) or e['from']==e['to'] or not isinstance(e.get('label',''),str) or len(e.get('label',''))>40 for e in edges):continue
            result.append({'kind':'diagram','citation':citation,'title':title.strip(),'nodes':[n.strip() for n in nodes], 'edges':[{'from':e['from'],'to':e['to'],'label':e.get('label','')} for e in edges]})
        if len(result)>=6:break
    return result

"""Conservative local category discovery; no file content is sent externally."""
import math
import re
from collections import defaultdict
from pathlib import PurePath

_GENERIC = {'자료','문서','파일','수업','강의','과제','시험','공부','기록','정리','내용','일반',
            'lecture','chapter','class','lesson','notes','note','document','file','자료집','sample','test','final','midterm','assignment','week','report','homework','summary','참고','기말고사','중간고사',
            '데이터','정보','기본','소개','개요','실습','활용','분석','방법','기술','시스템','모델','변화','변동','변동과','관계','결과','전망','경제','영향'}

def _first_topic(name):
    stem=PurePath(name or '').stem
    words=re.findall(r'[가-힣A-Za-z][가-힣A-Za-z0-9]{1,29}',stem)
    if not words:return None
    word=words[0]
    if word.casefold() in _GENERIC or re.fullmatch(r'(?:lecture|chapter|week|주차)\d+',word,re.I):return None
    return word

def _cosine(a,b):
    if not a or not b or len(a)!=len(b):return -1.0
    norm=math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
    return sum(x*y for x,y in zip(a,b))/norm if norm else -1.0

def plan_categories(rows,vectors):
    groups=defaultdict(list);labels={}
    for row in rows:
        word=_first_topic(row.get('title') or row['name'])
        if word:
            key=word.casefold();groups[key].append(row);labels.setdefault(key,word)
    groups={key:items for key,items in groups.items() if len(items)>=2}
    result={row['id']:list(row.get('tags') or []) for row in rows if not row.get('manual_tags')}
    assigned={}
    for key,items in groups.items():
        for row in items:
            if not row.get('manual_tags'):
                result[row['id']]=[labels[key]];assigned[row['id']]=key
    anchors={key:[vectors[r['id']] for r in items if r['id'] in vectors] for key,items in groups.items()}
    for row in rows:
        if row.get('manual_tags'):
            for tag in row.get('tags') or []:
                if row['id'] in vectors:
                    key=tag.casefold();labels.setdefault(key,tag);anchors.setdefault(key,[]).append(vectors[row['id']])
    for row in rows:
        key=row['id']
        if row.get('manual_tags') or key in assigned or key not in vectors:continue
        ranked=sorted(((max(_cosine(vectors[key],v) for v in group),groupkey) for groupkey,group in anchors.items() if group),reverse=True)
        if ranked and ranked[0][0]>=.86 and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>=.06):
            result[key]=[labels[ranked[0][1]]]
    # For similarly-worded content with different filenames, only form a new
    # group if both semantic similarity and a shared specific term support it.
    remaining=[row for row in rows if not row.get('manual_tags') and not result[row['id']] and row['id'] in vectors]
    def terms(row):
        return {w.casefold() for w in re.findall(r'[가-힣A-Za-z][가-힣A-Za-z0-9]{1,29}',PurePath(row.get('title') or row.get('name') or '').stem+' '+(row.get('summary') or '')) if w.casefold() not in _GENERIC}
    tokens={row['id']:terms(row) for row in remaining}
    for i,left in enumerate(remaining):
        if result[left['id']]:continue
        for right in remaining[i+1:]:
            if result[right['id']]:continue
            shared=tokens[left['id']] & tokens[right['id']]
            if shared and _cosine(vectors[left['id']],vectors[right['id']])>=.90:
                topic=sorted(shared,key=lambda x:(-len(x),x))[0]
                result[left['id']]=[topic];result[right['id']]=[topic]
                for other in remaining[i+1:]:
                    if not result[other['id']] and topic in tokens[other['id']] and _cosine(vectors[left['id']],vectors[other['id']])>=.90:
                        result[other['id']]=[topic]
                break
    return result

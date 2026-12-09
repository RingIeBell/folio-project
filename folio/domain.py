from dataclasses import dataclass
import re

class Conflict(Exception):
    """The caller edited an older revision."""

class DocumentReadError(Exception):
    """Extraction failure with a message safe to show to the user."""


DAMAGED_PDF = 'PDF가 손상됐거나 일부가 누락됐을 수 있습니다. 원본을 확인하거나 정상 파일을 다시 올려 주세요.'
LOCKED_PDF = '암호로 보호된 PDF입니다. 원본을 확인하고 암호를 해제한 복사본을 다시 올려 주세요.'
UNREADABLE_DOCUMENT = '파일 내용을 읽지 못했습니다. 원본을 확인하거나 정상 파일을 다시 올려 주세요.'


def material_preview(name, passages):
    if not name.lower().endswith(('.csv','.tsv','.xlsx')):
        return '\n'.join(p.text.rstrip() for p in passages[:3])[:460]
    rows=[]
    previous=None
    size=0
    for passage in passages:
        key=re.sub(r'![A-Z]+([0-9]+)$',r'!\1',passage.locator)
        if key!=previous:
            if len(rows)==3:break
            rows.append([])
            previous=key
        cell=passage.text.strip()
        size+=len(cell)+(3 if rows[-1] else int(len(rows)>1))
        rows[-1].append(cell)
        if size>=460:break
    return '\n'.join(' · '.join(row) for row in rows)[:460]


class ReviewError(ValueError):
    def __init__(self,code):
        super().__init__(code)
        self.code=code

@dataclass(frozen=True)
class Passage:
    locator: str
    text: str
    focus: str = ''

def query_terms(query):
    words = re.findall(r'[가-힣A-Za-z0-9]+', query.lower())
    stop = {'내가','얼마','얼마야','얼마였지','찾아줘','보여줘','요약해줘','지난번','저장한','언제','뭐였지'}
    return list(dict.fromkeys(w for w in words if w not in stop))[:10]

def classify(name, passages):
    sample = (name + ' ' + ' '.join(p.text[:350] for p in passages[:25])).lower()
    topics = {'졸업전시':('졸업','전시','포스터'), '브랜드 사례':('브랜드','로고','리필','패키지'),
              '생활 기록':('영수증','장보기','생활','수리'), '업무':('회의','견적','예산','프로젝트'),
              '학교':('과제','수업','학기','학과')}
    return [tag for tag, terms in topics.items() if any(t in sample for t in terms)]


@dataclass(frozen=True)
class MonthFilter:
    year: int | None
    month: int
    field: str

    def matches(self, year, month):
        return (self.year is None or self.year == year) and self.month == month


def split_date_query(query):
    pattern = r'(?<![0-9])(?:(\d{4})년\s*)?(1[0-2]|0?[1-9])월(?:에)?\s*(저장|수집|발행|발간|작성|게시)(?:했던|했었던|된|한|일)?'
    match = re.search(pattern, query)
    if not match:
        return query, None
    year, month, field = match.groups()
    remaining = (query[:match.start()] + ' ' + query[match.end():]).strip()
    remaining = re.sub(r'(?:^|\s)(?:자료|문서|찾아줘|보여줘)(?=\s|$)', ' ', remaining).strip()
    return remaining, MonthFilter(int(year) if year else None, int(month), field)


def labeled_months(text, field):
    labels = {'발행':'발행|발간', '발간':'발행|발간', '게시':'게시', '작성':'작성'}
    pattern = rf'(?:{labels[field]})(?:일자|날짜|일)?\s*[:：|]?\s*(\d{{4}})\s*(?:년|[-./])\s*(1[0-2]|0?[1-9])(?!\d)'
    return [(int(y), int(m)) for y, m in re.findall(pattern, text)]

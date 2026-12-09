"""Page-aware scan analysis. Concrete OCR and vision tools are injected."""
from dataclasses import dataclass
from typing import Callable, Iterable

@dataclass(frozen=True)
class PageInput:
    number: int
    image: bytes

@dataclass(frozen=True)
class PageResult:
    page: int
    ocr: str
    description: str

@dataclass(frozen=True)
class ScanResult:
    pages: list[PageResult]
    warnings: list[str]


def analyze_pages(pages: Iterable[PageInput], ocr: Callable[[bytes], str],
                  vision: Callable[[bytes, str], str], authorize: Callable[[], None]) -> ScanResult:
    results=[]
    warnings=[]
    for page in pages:
        try:
            text=ocr(page.image).strip()
            if not text: warnings.append(f'{page.number}쪽에서 글자 인식 결과 없음')
        except Exception:
            text=''
            warnings.append(f'{page.number}쪽 글자 인식 실패')
        authorize()
        try:
            description=vision(page.image,text).strip()
            if not description:
                warnings.append(f'{page.number}쪽 이미지 해석 결과 없음')
        except PermissionError:
            raise
        except Exception:
            description=''
            warnings.append(f'{page.number}쪽 이미지 해석 실패')
        results.append(PageResult(page.number,text,description))
    return ScanResult(results,warnings)

import re

def is_exam_purpose(purpose):
    return bool(re.search(r'시험|고사|자격증',purpose or ''))

def validate_questions(value,source_count):
    questions=value.get('questions') if isinstance(value,dict) else None
    if not isinstance(questions,list) or not 1<=len(questions)<=20:
        raise ValueError('예상 문제의 형식을 확인할 수 없습니다.')
    for item in questions:
        if not isinstance(item,dict):
            raise ValueError('예상 문제의 형식을 확인할 수 없습니다.')
        refs=item.get('sources')
        if (not isinstance(item.get('question'),str) or not item['question'].strip()
            or not isinstance(item.get('answer'),str) or not item['answer'].strip()
            or not isinstance(refs,list) or not refs
            or any(type(ref) is not int or not 1<=ref<=source_count for ref in refs)):
            raise ValueError('예상 문제의 출처를 확인할 수 없습니다.')
    return questions

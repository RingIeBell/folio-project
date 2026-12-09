import unittest
from folio.exam_questions import validate_questions, is_exam_purpose

class ExamQuestionTests(unittest.TestCase):
    def test_exam_intent(self):
        self.assertTrue(is_exam_purpose('기말고사 준비'))
        self.assertFalse(is_exam_purpose('발표 준비'))

    def test_validate_references_and_answers(self):
        valid={'questions':[{'question':'접근 제어란?','answer':'권한을 제한한다','sources':[1]}]}
        self.assertEqual(validate_questions(valid,2),valid['questions'])
        for invalid in ([],[0],[3]):
            with self.assertRaises(ValueError):
                validate_questions({'questions':[{'question':'질문','answer':'답','sources':invalid}]},2)

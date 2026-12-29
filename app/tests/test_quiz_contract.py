from _support import TEMP
import copy
import random
import unittest
from backend.services.assessment_service import validate_questions
from backend.services.quiz_quality import reorder_single_choices


def example_quiz():
    def question(kind, content, reference):
        return {"question_type": kind, "content": content, "reference_answer": reference,
                "options": {"A": "选项一", "B": "选项二", "C": "选项三", "D": "选项四"} if kind == "single" else {},
                "rubric": ["依据示例资料"], "topic": "示例", "difficulty": "easy", "source_refs": ["synthetic"]}
    return {"questions": [question("single", "示例单选题一", "A"), question("single", "示例单选题二", "B"),
                          question("boolean", "向量检索用于寻找语义相关片段。", "A"),
                          question("boolean", "重排序能够恢复未进入候选的文字。", "B"),
                          question("short", "简述RAG先检索再生成的顺序。", "先检索依据，再生成回答。") ]}


class QuizContractTests(unittest.TestCase):
    def test_five_question_shape_and_distribution(self):
        questions = validate_questions(example_quiz(), 5, {"synthetic"})
        self.assertEqual([q["question_type"] for q in questions].count("short"), 1)
        self.assertEqual([q["question_type"] for q in questions].count("boolean"), 2)

    def test_unknown_source_rejected(self):
        value = example_quiz(); value["questions"][0]["source_refs"] = ["unknown"]
        with self.assertRaises(ValueError):
            validate_questions(value, 5, {"synthetic"})

    def test_complex_short_item_rejected(self):
        value = example_quiz(); value["questions"][-1]["rubric"] = ["一", "二", "三"]
        with self.assertRaises(ValueError):
            validate_questions(value, 5, {"synthetic"})

    def test_duplicate_options_rejected(self):
        value = example_quiz(); value["questions"][0]["options"]["B"] = "选项一"
        with self.assertRaises(ValueError):
            validate_questions(value, 5, {"synthetic"})

    def test_choice_shuffle_keeps_correct_text_and_input(self):
        questions = validate_questions(example_quiz(), 5, {"synthetic"})
        before = copy.deepcopy(questions)
        shuffled = reorder_single_choices(questions, random.Random(42))
        self.assertEqual(questions, before)
        for old, new in zip(questions, shuffled):
            if old["question_type"] == "single":
                self.assertEqual(old["options"][old["reference_answer"]], new["options"][new["reference_answer"]])

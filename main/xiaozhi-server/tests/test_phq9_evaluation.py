import unittest

from plugins_func.functions.phq9_evaluation import (
    handle_phq9_input,
    is_explicit_phq9_start,
    is_phq9_active,
    start_phq9_session,
)


class FakeConnection:
    pass


class Phq9EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.conn = FakeConnection()

    def test_explicit_request_starts_but_technical_discussion_does_not(self):
        self.assertTrue(is_explicit_phq9_start("请对我进行抑郁症水平评测"))
        self.assertTrue(is_explicit_phq9_start("我想做一下PHQ-9测评"))
        self.assertFalse(is_explicit_phq9_start("PHQ-9评测系统怎么实现"))
        self.assertFalse(is_explicit_phq9_start("我们讨论一下机器人的量表功能"))

    def test_negative_emotion_alone_does_not_start(self):
        for text in (
            "我现在好痛苦啊",
            "有一点难过",
            "我最近感觉很抑郁",
            "我觉得自己很糟糕",
            "我想哭",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_explicit_phq9_start(text))

    def test_unrelated_answer_does_not_advance(self):
        start_phq9_session(self.conn)

        response = handle_phq9_input(
            self.conn,
            "我们先讨论一下机器人灯光和人脸识别，有时候这个机器人每天需要做灯光测试",
        )

        self.assertIn("请只回答", response)
        self.assertIn("第1题", response)
        self.assertEqual(self.conn._phq9_session["question_index"], 0)
        self.assertEqual(self.conn._phq9_session["answers"], [])

    def test_valid_answer_advances_one_question(self):
        start_phq9_session(self.conn)

        response = handle_phq9_input(self.conn, "偶尔有几天")

        self.assertIn("第2题", response)
        self.assertEqual(self.conn._phq9_session["question_index"], 1)
        self.assertEqual(self.conn._phq9_session["answers"], [1])

    def test_cancel_returns_to_normal_chat(self):
        start_phq9_session(self.conn)

        response = handle_phq9_input(self.conn, "取消评测")

        self.assertIn("评测已取消", response)
        self.assertFalse(is_phq9_active(self.conn))

    def test_restart_discards_existing_answers(self):
        start_phq9_session(self.conn)
        handle_phq9_input(self.conn, "几天")

        response = handle_phq9_input(self.conn, "重新开始")

        self.assertIn("第1题", response)
        self.assertEqual(self.conn._phq9_session["question_index"], 0)
        self.assertEqual(self.conn._phq9_session["answers"], [])

    def test_nine_answers_finish_and_clear_session(self):
        start_phq9_session(self.conn)
        response = ""

        for answer in ("没有", "几天", "一半以上", "几乎每天") * 2 + ("没有",):
            response = handle_phq9_input(self.conn, answer)

        self.assertIn("总分12分", response)
        self.assertIn("第9题0分", response)
        self.assertFalse(is_phq9_active(self.conn))

    def test_positive_item_nine_adds_safety_message(self):
        start_phq9_session(self.conn)
        response = ""

        for answer in ("没有",) * 8 + ("有几天",):
            response = handle_phq9_input(self.conn, answer)

        self.assertIn("第9题选择了非零答案", response)
        self.assertIn("急救或报警电话", response)
        self.assertFalse(is_phq9_active(self.conn))


if __name__ == "__main__":
    unittest.main()

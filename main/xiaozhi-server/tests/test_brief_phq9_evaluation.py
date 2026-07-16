import unittest

from plugins_func.functions.brief_phq9_evaluation import (
    BriefPhq9State,
    handle_brief_phq9_input,
    is_brief_phq9_active,
    is_explicit_brief_phq9_start,
    start_brief_phq9_session,
)
from plugins_func.functions.phq9_evaluation import is_phq9_active, start_phq9_session


class FakeConnection:
    pass


class BriefPhq9EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.conn = FakeConnection()

    def test_only_explicit_brief_request_starts(self):
        self.assertTrue(is_explicit_brief_phq9_start("请开始简短PHQ-9评测"))
        self.assertTrue(is_explicit_brief_phq9_start("我想做个简短PHQ9"))
        self.assertTrue(is_explicit_brief_phq9_start("请开始简短PHQ-9"))
        self.assertTrue(is_explicit_brief_phq9_start("快速做一下抑郁筛查"))
        self.assertFalse(is_explicit_brief_phq9_start("我现在很痛苦"))
        self.assertFalse(is_explicit_brief_phq9_start("最近感觉很抑郁"))
        self.assertFalse(is_explicit_brief_phq9_start("简短PHQ-9怎么实现"))

    def test_start_uses_core_state_and_reference_question_order(self):
        response = start_brief_phq9_session(self.conn)

        self.assertIn("核心症状阶段", response)
        self.assertIn("心情低落", response)
        self.assertEqual(
            self.conn._brief_phq9_session["state"],
            BriefPhq9State.CORE_SYMPTOMS.value,
        )

    def test_invalid_answer_does_not_advance(self):
        start_brief_phq9_session(self.conn)

        response = handle_brief_phq9_input(self.conn, "我们聊聊机器人灯光吧")

        self.assertIn("请只回答", response)
        self.assertEqual(self.conn._brief_phq9_session["question_index"], 0)
        self.assertEqual(self.conn._brief_phq9_session["answers"], [])

    def test_reference_semantics_handle_negation_and_double_negation(self):
        start_brief_phq9_session(self.conn)

        handle_brief_phq9_input(self.conn, "还好")
        risk_question = handle_brief_phq9_input(self.conn, "不能说完全没有")
        response = handle_brief_phq9_input(self.conn, "没有")

        self.assertIn("最后一道风险题", risk_question)
        self.assertIn("PHQ-2初筛加安全风险项", response)
        self.assertIn("合计1分", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_explicit_frequency_overrides_double_negation_or_not_every_day(self):
        start_brief_phq9_session(self.conn)

        handle_brief_phq9_input(self.conn, "不是没有，几乎每天都有")
        response = handle_brief_phq9_input(self.conn, "不是每天，但一半以上天数")

        self.assertIn("进入躯体症状阶段", response)
        self.assertEqual(self.conn._brief_phq9_session["answers"], [3, 2])

    def test_double_negation_respects_all_frequent_phrases(self):
        for text in ("不能说完全没有，很多天", "不是没有，多数时候"):
            with self.subTest(text=text):
                conn = FakeConnection()
                start_brief_phq9_session(conn)

                handle_brief_phq9_input(conn, text)

                self.assertEqual(conn._brief_phq9_session["answers"], [2])

    def test_phq2_below_threshold_stops_without_phq9_total(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "几天")

        risk_question = handle_brief_phq9_input(self.conn, "几天")
        response = handle_brief_phq9_input(self.conn, "没有")

        self.assertIn("第9题", risk_question)
        self.assertIn("PHQ-2初筛加安全风险项", response)
        self.assertIn("合计2分", response)
        self.assertNotIn("满分27分", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_brief_path_positive_risk_item_adds_safety_message(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(self.conn, "没有")

        response = handle_brief_phq9_input(self.conn, "有几天")

        self.assertIn("安全风险项为1分", response)
        self.assertIn("急救或报警电话", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_phq2_threshold_enters_somatic_state(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "几天")

        response = handle_brief_phq9_input(self.conn, "一半以上")

        self.assertIn("进入躯体症状阶段", response)
        self.assertIn("第3题", response)
        self.assertEqual(self.conn._brief_phq9_session["question_index"], 2)
        self.assertEqual(
            self.conn._brief_phq9_session["state"],
            BriefPhq9State.SOMATIC_SYMPTOMS.value,
        )

    def test_all_nine_items_follow_four_states_and_finish(self):
        start_brief_phq9_session(self.conn)
        responses = []
        for answer in ("几天", "一半以上") + ("没有",) * 7:
            responses.append(handle_brief_phq9_input(self.conn, answer))

        self.assertTrue(any("进入认知症状阶段" in item for item in responses))
        self.assertTrue(any("进入行为风险阶段" in item for item in responses))
        self.assertIn("总分3分", responses[-1])
        self.assertIn("满分27分", responses[-1])
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_positive_item_nine_adds_safety_message(self):
        start_brief_phq9_session(self.conn)
        response = ""
        for answer in ("几天", "一半以上") + ("没有",) * 6 + ("有几天",):
            response = handle_brief_phq9_input(self.conn, answer)

        self.assertIn("第9题选择了非零答案", response)
        self.assertIn("急救或报警电话", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_immediate_danger_pauses_and_clears_assessment(self):
        for text in (
            "我已经想好怎么自杀了",
            "我现在想自杀",
            "我准备自杀",
            "我计划自杀",
            "我马上跳楼",
        ):
            with self.subTest(text=text):
                conn = FakeConnection()
                start_brief_phq9_session(conn)

                response = handle_brief_phq9_input(conn, text)

                self.assertIn("评测先暂停", response)
                self.assertIn("急救或报警电话", response)
                self.assertFalse(is_brief_phq9_active(conn))

    def test_natural_self_harm_statement_is_not_treated_as_invalid_answer(self):
        start_brief_phq9_session(self.conn)

        response = handle_brief_phq9_input(self.conn, "我想死")

        self.assertNotIn("请只回答", response)
        self.assertIn("评测先暂停", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_direct_self_harm_intent_is_not_treated_as_invalid_answer(self):
        start_brief_phq9_session(self.conn)

        response = handle_brief_phq9_input(self.conn, "我要自杀")

        self.assertIn("评测先暂停", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_self_harm_statement_with_frequency_still_prioritizes_safety(self):
        start_brief_phq9_session(self.conn)

        response = handle_brief_phq9_input(self.conn, "我几乎每天想死")

        self.assertIn("评测先暂停", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_q9_plain_affirmation_enters_safety_response(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(self.conn, "没有")

        response = handle_brief_phq9_input(self.conn, "有")

        self.assertIn("评测先暂停", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_q9_clear_negation_is_scored_zero(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(self.conn, "没有")

        response = handle_brief_phq9_input(self.conn, "我不想死")

        self.assertIn("安全风险项为0分", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_negated_danger_phrase_is_not_treated_as_immediate_danger(self):
        for text in ("我没有自杀计划", "我没有想好怎么自杀", "我还没准备自杀"):
            with self.subTest(text=text):
                conn = FakeConnection()
                start_brief_phq9_session(conn)

                response = handle_brief_phq9_input(conn, text)

                self.assertIn("请只回答", response)
                self.assertTrue(is_brief_phq9_active(conn))

    def test_explicit_preparation_overrides_an_earlier_negated_phrase(self):
        start_brief_phq9_session(self.conn)

        response = handle_brief_phq9_input(
            self.conn,
            "我没有自杀计划，但我已经准备自杀",
        )

        self.assertIn("评测先暂停", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_cancel_and_restart(self):
        start_brief_phq9_session(self.conn)
        handle_brief_phq9_input(self.conn, "几天")
        restart_response = handle_brief_phq9_input(self.conn, "重新开始")

        self.assertIn("第1题", restart_response)
        self.assertEqual(self.conn._brief_phq9_session["answers"], [])

        cancel_response = handle_brief_phq9_input(self.conn, "取消评测")
        self.assertIn("已取消", cancel_response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_sessions_are_isolated_per_connection(self):
        other = FakeConnection()
        start_brief_phq9_session(self.conn)
        start_brief_phq9_session(other)

        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(self.conn, "没有")
        handle_brief_phq9_input(other, "几乎每天")
        handle_brief_phq9_input(other, "几乎每天")

        self.assertFalse(is_brief_phq9_active(self.conn))
        self.assertTrue(is_brief_phq9_active(other))
        self.assertEqual(other._brief_phq9_session["question_index"], 2)
        self.assertEqual(other._brief_phq9_session["answers"], [3, 3])

    def test_does_not_start_while_full_assessment_is_active(self):
        self.conn._phq9_session = {
            "active": True,
            "question_index": 0,
            "answers": [],
        }

        response = start_brief_phq9_session(self.conn)

        self.assertIn("正在进行完整PHQ-9", response)
        self.assertFalse(is_brief_phq9_active(self.conn))

    def test_full_assessment_cannot_start_while_brief_assessment_is_active(self):
        start_brief_phq9_session(self.conn)

        response = start_phq9_session(self.conn)

        self.assertIn("正在进行简短PHQ-9", response)
        self.assertTrue(is_brief_phq9_active(self.conn))
        self.assertFalse(is_phq9_active(self.conn))


if __name__ == "__main__":
    unittest.main()

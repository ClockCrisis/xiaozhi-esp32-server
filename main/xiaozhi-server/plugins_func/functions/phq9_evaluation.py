import re
from typing import TYPE_CHECKING, Optional

from config.logger import setup_logging
from plugins_func.register import Action, ActionResponse, ToolType, register_function

if TYPE_CHECKING:
    from core.connection import ConnectionHandler


TAG = __name__
logger = setup_logging()

_SESSION_ATTR = "_phq9_session"

PHQ9_QUESTIONS = [
    "过去两周，做事时提不起劲或没有兴趣？",
    "感到心情低落、沮丧或绝望？",
    "入睡困难、睡不安稳或睡眠过多？",
    "感到疲倦或没有活力？",
    "食欲不振或吃得太多？",
    "觉得自己很糟，或觉得自己让家人失望？",
    "难以集中注意力，例如阅读或看电视？",
    "动作或说话变慢，或相反地坐立不安？",
    "有不如死掉或伤害自己的念头？",
]

PHQ9_OPTIONS = "完全不会、几天、一半以上或几乎每天"

_CANCEL_COMMANDS = {
    "取消评测",
    "退出评测",
    "结束评测",
    "停止评测",
    "不测了",
    "不想测了",
}

_RESTART_COMMANDS = {
    "重新开始",
    "重新评测",
    "重做评测",
    "从头开始",
}


def _normalize_text(text: str) -> str:
    """压缩口语输入，供明确指令和量表答案匹配使用。"""
    return re.sub(r"[\s，。！？、,.!?：:；;\-—_]+", "", (text or "").lower())


def is_explicit_phq9_start(text: str) -> bool:
    """只接受包含明确启动动作的评测请求，负面情绪表达不触发。"""
    normalized = _normalize_text(text).replace("phq九", "phq9")
    has_scale = "phq9" in normalized or "抑郁" in normalized
    has_evaluation = any(
        keyword in normalized for keyword in ("评测", "测评", "筛查", "测试", "量表")
    )
    has_start_action = any(
        keyword in normalized
        for keyword in (
            "开始",
            "进行",
            "做个",
            "做一下",
            "做一次",
            "测一下",
            "测测",
        )
    )
    is_explanation_request = any(
        keyword in normalized
        for keyword in ("怎么实现", "怎么开发", "是什么", "介绍一下", "原理", "代码")
    )
    return has_scale and has_evaluation and has_start_action and not is_explanation_request


def is_phq9_active(conn: "ConnectionHandler") -> bool:
    state = getattr(conn, _SESSION_ATTR, None)
    return isinstance(state, dict) and state.get("active") is True


def _current_question(state: dict) -> str:
    index = state["question_index"]
    return f"第{index + 1}题：{PHQ9_QUESTIONS[index]}"


def start_phq9_session(conn: "ConnectionHandler") -> str:
    """创建连接级会话；题序与答案不再依赖大模型上下文。"""
    brief_state = getattr(conn, "_brief_phq9_session", None)
    if isinstance(brief_state, dict) and brief_state.get("active") is True:
        return "当前正在进行简短PHQ-9评测，请先说“取消评测”，再开始完整评测。"

    setattr(
        conn,
        _SESSION_ATTR,
        {"active": True, "question_index": 0, "answers": []},
    )
    logger.bind(tag=TAG).info("开始PHQ-9评测")
    return (
        f"陛下，我们做个简短筛查。请按过去两周的情况回答：{PHQ9_OPTIONS}。"
        f"{_current_question(getattr(conn, _SESSION_ATTR))}"
    )


def clear_phq9_session(conn: "ConnectionHandler") -> None:
    setattr(conn, _SESSION_ATTR, None)


def _parse_score(text: str) -> Optional[int]:
    """仅接受明确频率回答；无关长文本不会被模型擅自评分。"""
    normalized = _normalize_text(text)

    numeric_scores = {
        "0": 0,
        "零": 0,
        "1": 1,
        "一": 1,
        "2": 2,
        "二": 2,
        "两": 2,
        "3": 3,
        "三": 3,
    }
    if normalized in numeric_scores:
        return numeric_scores[normalized]

    # 量表答案应当是简短频率描述；包含关键词的长篇跑题内容也不能推进题号。
    if len(normalized) > 24:
        return None

    # 先匹配否定和组合表达，避免把“不是每天，只是几天”误判成3分。
    if any(
        phrase in normalized
        for phrase in ("一直没有", "完全不会", "完全没有", "从来没有", "没有这种")
    ):
        return 0
    if any(
        phrase in normalized
        for phrase in ("有几天", "好几天", "偶尔", "有时候", "少数几天")
    ) or normalized == "几天":
        return 1
    if any(
        phrase in normalized
        for phrase in ("一半以上", "大半时间", "很多天", "大多数天", "多数时候")
    ):
        return 2
    if any(
        phrase in normalized
        for phrase in ("几乎每天", "基本每天", "每天都有", "天天", "一直这样")
    ) or normalized == "每天":
        return 3
    if normalized in ("没有", "没", "不会", "从不"):
        return 0

    return None


def _severity_and_suggestion(total: int) -> tuple[str, str]:
    if total <= 4:
        return "无或极轻微抑郁倾向", "继续关注自己的睡眠、情绪和日常状态。"
    if total <= 9:
        return "轻度抑郁倾向", "建议持续观察；如果症状影响生活，可以咨询专业人员。"
    if total <= 14:
        return "中度抑郁倾向", "建议预约精神科或心理健康专业人员进一步评估。"
    if total <= 19:
        return "中重度抑郁倾向", "建议尽快联系精神科或心理健康专业人员。"
    return "重度抑郁倾向", "建议尽快接受精神科或心理健康专业评估。"


def _build_result(answers: list[int]) -> str:
    total = sum(answers)
    severity, suggestion = _severity_and_suggestion(total)
    item_scores = "；".join(
        f"第{index}题{score}分" for index, score in enumerate(answers, start=1)
    )
    result = (
        f"筛查完成。{item_scores}。总分{total}分，满分27分。"
        f"初步程度：{severity}。{suggestion}这只是筛查结果，不等同于临床诊断。"
    )
    if answers[8] > 0:
        result += (
            "你在第9题选择了非零答案。如果这些念头现在仍存在、已经有计划或可能马上行动，"
            "请立即联系当地急救或报警电话，并让可信任的人陪在身边。"
        )
    return result


def handle_phq9_input(conn: "ConnectionHandler", text: str) -> str:
    """处理评测中的单轮输入，并返回固定流程的下一句。"""
    state = getattr(conn, _SESSION_ATTR, None)
    if not isinstance(state, dict) or state.get("active") is not True:
        return "当前没有正在进行的PHQ-9评测。"

    normalized = _normalize_text(text)
    if normalized in _CANCEL_COMMANDS:
        clear_phq9_session(conn)
        logger.bind(tag=TAG).info("用户取消PHQ-9评测")
        return "评测已取消，我们可以继续正常聊天。"

    if normalized in _RESTART_COMMANDS:
        return start_phq9_session(conn)

    score = _parse_score(text)
    if score is None:
        return f"请只回答：{PHQ9_OPTIONS}。{_current_question(state)}"

    state["answers"].append(score)
    if state["question_index"] == len(PHQ9_QUESTIONS) - 1:
        answers = list(state["answers"])
        clear_phq9_session(conn)
        logger.bind(tag=TAG).info(f"PHQ-9评测完成，总分: {sum(answers)}")
        return _build_result(answers)

    state["question_index"] += 1
    return _current_question(state)


start_phq9_evaluation_function_desc = {
    "type": "function",
    "function": {
        "name": "start_phq9_evaluation",
        "description": (
            "非常重要，仅当用户明确要求对自己进行PHQ-9、抑郁症评测或抑郁筛查时调用！！！！其他时候禁止调用"
            "不要因为用户讨论量表、心理学或机器人功能而调用。"
            "不要因为用户表达了负面情绪就调用。"
        ),
        "parameters": {"type": "object", "properties": {}},
    },
}


@register_function(
    "start_phq9_evaluation",
    start_phq9_evaluation_function_desc,
    ToolType.SYSTEM_CTL,
)
def start_phq9_evaluation(conn: "ConnectionHandler"):
    response = start_phq9_session(conn)
    return ActionResponse(action=Action.RESPONSE, result="开始PHQ-9评测", response=response)

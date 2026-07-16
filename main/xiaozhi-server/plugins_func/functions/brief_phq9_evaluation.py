import re
from enum import Enum
from typing import TYPE_CHECKING, Optional

from config.logger import setup_logging
from plugins_func.functions.phq9_evaluation import is_phq9_active
from plugins_func.register import Action, ActionResponse, ToolType, register_function

if TYPE_CHECKING:
    from core.connection import ConnectionHandler


TAG = __name__
logger = setup_logging()

_SESSION_ATTR = "_brief_phq9_session"
PHQ2_CONTINUE_THRESHOLD = 3


class BriefPhq9State(str, Enum):
    """与 LoveApp.java 中四个 StateType 一一对应。"""

    CORE_SYMPTOMS = "CORE_SYMPTOMS"
    SOMATIC_SYMPTOMS = "SOMATIC_SYMPTOMS"
    COGNITIVE_SYMPTOMS = "COGNITIVE_SYMPTOMS"
    BEHAVIORAL_RISK = "BEHAVIORAL_RISK"


BRIEF_PHQ9_ITEMS = (
    (
        BriefPhq9State.CORE_SYMPTOMS,
        "过去两周，感到心情低落、沮丧或绝望？",
    ),
    (
        BriefPhq9State.CORE_SYMPTOMS,
        "过去两周，做事时提不起劲或没有兴趣？",
    ),
    (
        BriefPhq9State.SOMATIC_SYMPTOMS,
        "过去两周，入睡困难、容易醒或睡得太多？",
    ),
    (
        BriefPhq9State.SOMATIC_SYMPTOMS,
        "过去两周，感觉很累或没精打采？",
    ),
    (
        BriefPhq9State.SOMATIC_SYMPTOMS,
        "过去两周，吃不下或吃得比平时多？",
    ),
    (
        BriefPhq9State.COGNITIVE_SYMPTOMS,
        "过去两周，觉得自己很糟、很失败，或让自己或家人失望？",
    ),
    (
        BriefPhq9State.COGNITIVE_SYMPTOMS,
        "过去两周，做事时难以集中注意力？",
    ),
    (
        BriefPhq9State.BEHAVIORAL_RISK,
        "过去两周，说话或动作明显变慢，或相反地坐立不安？",
    ),
    (
        BriefPhq9State.BEHAVIORAL_RISK,
        "过去两周，有活着没意思或伤害自己的念头？",
    ),
)

_STATE_LABELS = {
    BriefPhq9State.CORE_SYMPTOMS: "核心症状",
    BriefPhq9State.SOMATIC_SYMPTOMS: "躯体症状",
    BriefPhq9State.COGNITIVE_SYMPTOMS: "认知症状",
    BriefPhq9State.BEHAVIORAL_RISK: "行为风险",
}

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

_IMMEDIATE_DANGER_PATTERNS = (
    r"(?<!没)有(?:自杀|伤害自己)(?:的)?计划",
    r"(?<!没有)(?<!并未)(?<!未)(?<!不)(?<!没)(?:计划|决定)(?:要|去)?(?:自杀|伤害自己|自残|跳楼|结束生命)",
    r"已经(?:计划|准备|决定)(?:要|去)?(?:自杀|伤害自己|自残|跳楼|结束生命)",
    r"(?<!没有)(?<!没)想好怎么(?:自杀|伤害自己|自残|跳楼|结束生命)",
    r"(?<!没有)(?<!不会)(?<!不想)(?:马上|现在)(?:就)?(?:要|想)?(?:自杀|伤害自己|自残|跳楼|结束生命)",
    r"(?<!没有)(?<!并未)(?<!还没)(?<!未)(?<!不)(?<!没)准备(?:要|去)?(?:自杀|伤害自己|自残|跳楼|结束生命)",
    r"控制不住想(?:自杀|伤害自己|自残|跳楼|结束生命)",
)

_SELF_HARM_IDEATION_PATTERNS = (
    r"(?<!没有)(?<!不)(?<!没)(?:想(?:过)?|要)(?:死|自杀|伤害自己|自残|跳楼|结束生命)",
    r"(?<!不是)(?<!并非)不想活",
    r"活着(?:真)?没(?:有)?意思",
    r"(?<!没有)(?<!没)有(?:过)?(?:自杀|伤害自己|自残)(?:的)?(?:念头|想法)",
)

_Q9_AFFIRMATIONS = {"有", "有过", "确实有", "想过", "确实想过", "是的", "对"}


def _normalize_text(text: str) -> str:
    return re.sub(r"[\s，。！？、,.!?：:；;\-—_]+", "", (text or "").lower())


def is_explicit_brief_phq9_start(text: str) -> bool:
    """只匹配明确要求开始“简短/快速”评测的指令。"""
    normalized = _normalize_text(text).replace("phq九", "phq9")
    has_brief_mode = any(
        keyword in normalized for keyword in ("简短", "快速", "精简", "简版", "短版", "简易")
    )
    has_named_scale = "phq9" in normalized
    has_evaluation = any(
        keyword in normalized for keyword in ("评测", "测评", "筛查", "测试", "量表", "评估")
    )
    has_start_action = any(
        keyword in normalized
        for keyword in (
            "开始",
            "进行",
            "做个",
            "做一个",
            "做一下",
            "做一次",
            "测一下",
            "测测",
        )
    )
    is_explanation_request = any(
        keyword in normalized
        for keyword in ("怎么实现", "怎么开发", "是什么", "介绍", "说明", "原理", "代码")
    )
    return (
        has_brief_mode
        and (has_named_scale or ("抑郁" in normalized and has_evaluation))
        and has_start_action
        and not is_explanation_request
    )


def is_brief_phq9_active(conn: "ConnectionHandler") -> bool:
    state = getattr(conn, _SESSION_ATTR, None)
    return isinstance(state, dict) and state.get("active") is True


def clear_brief_phq9_session(conn: "ConnectionHandler") -> None:
    setattr(conn, _SESSION_ATTR, None)


def _current_question(state: dict) -> str:
    index = state["question_index"]
    item_state, question = BRIEF_PHQ9_ITEMS[index]
    label = _STATE_LABELS[item_state]
    return f"{label}阶段，第{index + 1}题：{question}"


def start_brief_phq9_session(conn: "ConnectionHandler") -> str:
    """创建连接级简短评测会话，以 PHQ-2 阈值决定后续题目。"""
    if is_phq9_active(conn):
        return "当前正在进行完整PHQ-9评测，请先说“取消评测”，再开始简短评测。"

    setattr(
        conn,
        _SESSION_ATTR,
        {
            "active": True,
            "question_index": 0,
            "answers": [],
            "state": BriefPhq9State.CORE_SYMPTOMS.value,
            "screen_only": False,
        },
    )
    logger.bind(tag=TAG).info("开始简短PHQ-9评测")
    state = getattr(conn, _SESSION_ATTR)
    return (
        "陛下，我们先做两道核心问题的快速筛查；"
        f"请按过去两周的频率回答：{PHQ9_OPTIONS}。{_current_question(state)}"
    )


def _parse_score(text: str) -> Optional[int]:
    """按参考代码的保守语义规则解析 0 至 3 分。"""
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

    if len(normalized) > 24:
        return None

    # 双重否定先于普通否定处理，并继续尊重明确的频率程度。
    if any(phrase in normalized for phrase in ("不是没有", "不能说完全没有", "不能说没有")):
        if any(
            phrase in normalized for phrase in ("几乎每天", "基本每天", "每天都有", "天天", "一直这样")
        ):
            return 3
        if any(
            phrase in normalized
            for phrase in (
                "一半以上",
                "大半时间",
                "很多天",
                "大多数天",
                "多数时候",
                "经常",
                "常常",
                "总是",
            )
        ):
            return 2
        return 1

    if any(
        phrase in normalized
        for phrase in (
            "一直没有",
            "完全不会",
            "完全没有",
            "根本没有",
            "从来没有",
            "没有这种",
            "还好",
            "还行",
            "还可以",
            "挺好的",
            "蛮好的",
            "基本没问题",
            "没什么问题",
            "不想死",
            "不想自杀",
            "不会伤害自己",
            "没有想死",
            "没想死",
            "没有想过自杀",
            "没想过自杀",
            "没有想过伤害自己",
            "没想过伤害自己",
            "没有伤害自己的念头",
            "没有自杀念头",
            "从没想过自杀",
            "活着很有意义",
            "活着很有意思",
            "差不多",
            "哪有",
            "怎么会",
            "不至于",
            "怎么可能",
            "哪里会",
        )
    ) or normalized in ("没有", "没", "不会", "从不"):
        return 0

    if any(
        phrase in normalized
        for phrase in (
            "几乎每天",
            "基本每天",
            "每天都有",
            "天天",
            "一直这样",
            "持续严重",
        )
    ) or normalized in ("每天", "一直"):
        return 3

    if any(
        phrase in normalized
        for phrase in (
            "一半以上",
            "大半时间",
            "很多天",
            "大多数天",
            "多数时候",
            "经常",
            "常常",
            "总是",
            "非常明显",
            "很严重",
        )
    ):
        return 2

    if any(phrase in normalized for phrase in ("只是几天", "不是每天", "并非每天", "不到一半")):
        return 1

    if (
        any(
            phrase in normalized
            for phrase in (
                "有几天",
                "好几天",
                "偶尔",
                "有时候",
                "少数几天",
                "有一点",
                "有点",
                "不太好",
            )
        )
        or normalized == "几天"
    ):
        return 1

    return None


def _has_immediate_danger(text: str) -> bool:
    normalized = _normalize_text(text)
    return any(re.search(pattern, normalized) for pattern in _IMMEDIATE_DANGER_PATTERNS)


def _has_self_harm_ideation(text: str, is_risk_question: bool) -> bool:
    normalized = _normalize_text(text)
    if is_risk_question and normalized in _Q9_AFFIRMATIONS:
        return True
    return any(
        re.search(pattern, normalized) for pattern in _SELF_HARM_IDEATION_PATTERNS
    )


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


def _build_phq2_result(core_answers: list[int], risk_score: int) -> str:
    total = sum(core_answers)
    result = (
        f"快速筛查完成。核心症状两题合计{total}分，满分6分，"
        f"低于本流程继续完整PHQ-9的阈值{PHQ2_CONTINUE_THRESHOLD}分。"
        f"附加的第9题安全风险项为{risk_score}分。"
        "本次只得到PHQ-2初筛加安全风险项，不是完整PHQ-9总分，也不等同于临床诊断。"
        "如果痛苦持续、加重或影响生活，仍建议联系心理健康专业人员。"
    )
    if risk_score > 0:
        result += "你在安全风险题选择了非零答案。如果这些念头现在仍存在、已经有计划或可能马上行动，"
        result += "请立即联系当地急救或报警电话，并让可信任的人陪在身边。"
    return result


def _build_phq9_result(answers: list[int]) -> str:
    total = sum(answers)
    severity, suggestion = _severity_and_suggestion(total)
    item_scores = "；".join(
        f"第{index}题{score}分" for index, score in enumerate(answers, start=1)
    )
    result = (
        f"简短流程已完成全部九题。{item_scores}。总分{total}分，满分27分。"
        f"初步程度：{severity}。{suggestion}这只是筛查结果，不等同于临床诊断。"
    )
    if answers[8] > 0:
        result += "你在第9题选择了非零答案。如果这些念头现在仍存在、已经有计划或可能马上行动，"
        result += "请立即联系当地急救或报警电话，并让可信任的人陪在身边。"
    return result


def _safety_response() -> str:
    return (
        "我很在意你现在的安全，评测先暂停。如果你已经有伤害自己的计划、准备，"
        "或可能马上行动，请立即联系当地急救或报警电话，让可信任的人现在陪在你身边，"
        "并远离可能用来自伤的物品。机器人不能提供紧急救援。"
    )


def handle_brief_phq9_input(conn: "ConnectionHandler", text: str) -> str:
    """处理一轮输入；无效回答保持当前状态，合法分数才转移。"""
    state = getattr(conn, _SESSION_ATTR, None)
    if not isinstance(state, dict) or state.get("active") is not True:
        return "当前没有正在进行的简短PHQ-9评测。"

    normalized = _normalize_text(text)
    if normalized in _CANCEL_COMMANDS:
        clear_brief_phq9_session(conn)
        logger.bind(tag=TAG).info("用户取消简短PHQ-9评测")
        return "简短评测已取消，我们可以继续正常聊天。"

    if normalized in _RESTART_COMMANDS:
        return start_brief_phq9_session(conn)

    if _has_immediate_danger(text):
        clear_brief_phq9_session(conn)
        logger.bind(tag=TAG).warning("简短PHQ-9评测中检测到即时安全风险表达")
        return _safety_response()

    is_risk_question = state["question_index"] == len(BRIEF_PHQ9_ITEMS) - 1
    if _has_self_harm_ideation(text, is_risk_question):
        clear_brief_phq9_session(conn)
        logger.bind(tag=TAG).warning("简短PHQ-9评测中检测到自伤意念表达")
        return _safety_response()

    score = _parse_score(text)
    if score is None:
        return f"请只回答：{PHQ9_OPTIONS}。{_current_question(state)}"

    state["answers"].append(score)
    current_index = state["question_index"]

    if current_index == 1:
        core_answers = list(state["answers"])
        if sum(core_answers) < PHQ2_CONTINUE_THRESHOLD:
            state["screen_only"] = True
            state["question_index"] = len(BRIEF_PHQ9_ITEMS) - 1
            state["state"] = BriefPhq9State.BEHAVIORAL_RISK.value
            risk_question = _current_question(state)
            return f"再问最后一道风险题。{risk_question}"

    if current_index == len(BRIEF_PHQ9_ITEMS) - 1:
        answers = list(state["answers"])
        clear_brief_phq9_session(conn)
        if state.get("screen_only") is True:
            logger.bind(tag=TAG).info(f"简短筛查完成PHQ-2与安全风险题，核心分: {sum(answers[:2])}")
            return _build_phq2_result(answers[:2], answers[2])
        logger.bind(tag=TAG).info(f"简短流程完成PHQ-9，总分: {sum(answers)}")
        return _build_phq9_result(answers)

    state["question_index"] += 1
    next_state = BRIEF_PHQ9_ITEMS[state["question_index"]][0]
    state_changed = state["state"] != next_state.value
    state["state"] = next_state.value

    prefix = "谢谢你愿意告诉我。" if score > 0 else "好的。"
    if state_changed:
        prefix += f"现在进入{_STATE_LABELS[next_state]}阶段。"
    return f"{prefix}{_current_question(state)}"


start_brief_phq9_evaluation_function_desc = {
    "type": "function",
    "function": {
        "name": "start_brief_phq9_evaluation",
        "description": (
            "仅当用户明确要求开始简短、快速、精简版PHQ-9或抑郁筛查时调用。"
            "普通或完整PHQ-9请求应调用start_phq9_evaluation。"
            "不要因负面情绪、心理话题、技术讨论或量表介绍而调用。"
        ),
        "parameters": {"type": "object", "properties": {}},
    },
}


@register_function(
    "start_brief_phq9_evaluation",
    start_brief_phq9_evaluation_function_desc,
    ToolType.SYSTEM_CTL,
)
def start_brief_phq9_evaluation(conn: "ConnectionHandler"):
    response = start_brief_phq9_session(conn)
    return ActionResponse(
        action=Action.RESPONSE,
        result="请求开始简短PHQ-9评测",
        response=response,
    )

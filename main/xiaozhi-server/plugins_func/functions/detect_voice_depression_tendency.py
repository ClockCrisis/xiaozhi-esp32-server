"""将最近一条用户 WAV 录音发送到语音抑郁倾向识别服务。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import requests

from config.logger import setup_logging
from plugins_func.register import Action, ActionResponse, ToolType, register_function

if TYPE_CHECKING:
    from core.connection import ConnectionHandler


TAG = __name__
logger = setup_logging()

FUNCTION_NAME = "detect_voice_depression_tendency"
DEFAULT_SERVER = "http://127.0.0.1:8040"
DEFAULT_HEALTH_TIMEOUT = 10.0
DEFAULT_INFERENCE_TIMEOUT = 180.0
PROJECT_DIR = Path(__file__).resolve().parents[2]
AUDIO_DIR = PROJECT_DIR / "tmp"


detect_voice_depression_tendency_function_desc = {
    "type": "function",
    "function": {
        "name": FUNCTION_NAME,
        "description": (
            "仅当用户明确要求进行语音抑郁症倾向识别、语音抑郁检测时调用。"
            "调用后会把服务器tmp目录中最新的用户WAV录音发送给识别服务并直接返回结果。"
            "不要仅因为用户表达痛苦、难过、抑郁等负面情绪就调用，也不要用于PHQ-9评测。"
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


def _reply(message: str) -> ActionResponse:
    """所有结果均直接回复用户，避免错误分支没有可播报文本。"""
    return ActionResponse(action=Action.RESPONSE, result=message, response=message)


def _latest_wav(audio_dir: Path = AUDIO_DIR) -> Path | None:
    """按最后修改时间选择最新的ASR用户录音，排除TTS等临时WAV。"""
    try:
        wav_files = [path for path in audio_dir.glob("asr_*.wav") if path.is_file()]
        return max(
            wav_files,
            key=lambda path: (path.stat().st_mtime_ns, path.name),
            default=None,
        )
    except OSError as exc:
        logger.bind(tag=TAG).error(f"读取用户语音目录失败: {exc}")
        return None


def _plugin_config(conn: "ConnectionHandler") -> dict[str, Any]:
    config = getattr(conn, "config", {}) or {}
    plugins = config.get("plugins", {}) or {}
    plugin_config = plugins.get(FUNCTION_NAME, {}) or {}
    return plugin_config if isinstance(plugin_config, dict) else {}


@register_function(
    FUNCTION_NAME,
    detect_voice_depression_tendency_function_desc,
    ToolType.SYSTEM_CTL,
)
def detect_voice_depression_tendency(conn: "ConnectionHandler") -> ActionResponse:
    """上传tmp目录中最新的用户WAV录音，并返回模型判断结果。"""
    wav_path = _latest_wav()
    if wav_path is None:
        return _reply("没有找到可用于识别的用户语音记录。请确认已开启WAV录音保留后再试。")

    plugin_config = _plugin_config(conn)
    server = str(plugin_config.get("server", DEFAULT_SERVER)).rstrip("/")
    try:
        health_timeout = float(
            plugin_config.get("health_timeout", DEFAULT_HEALTH_TIMEOUT)
        )
        inference_timeout = float(
            plugin_config.get("inference_timeout", DEFAULT_INFERENCE_TIMEOUT)
        )
    except (TypeError, ValueError) as exc:
        logger.bind(tag=TAG).error(f"语音抑郁倾向识别超时配置无效: {exc}")
        return _reply("语音抑郁倾向识别服务配置无效，请检查后再试。")
    conversation_id = str(getattr(conn, "session_id", "") or wav_path.stem)

    logger.bind(tag=TAG).info(f"开始上传最新用户语音记录: {wav_path.name}")

    try:
        health_response = requests.get(
            f"{server}/health",
            timeout=health_timeout,
        )
        health_response.raise_for_status()
        health = health_response.json()
        if not isinstance(health, dict) or not health.get("ok"):
            return _reply("语音抑郁倾向识别服务尚未就绪，请稍后再试。")

        with wav_path.open("rb") as wav_file:
            response = requests.post(
                f"{server}/depaudio/score-file",
                data={"conversation_id": conversation_id},
                files={"file": (wav_path.name, wav_file, "audio/wav")},
                timeout=inference_timeout,
            )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException as exc:
        detail = ""
        if exc.response is not None and exc.response.text:
            detail = f"，服务器响应：{exc.response.text[:300]}"
        logger.bind(tag=TAG).error(f"语音抑郁倾向识别请求失败: {exc}{detail}")
        return _reply("语音抑郁倾向识别服务请求失败，请稍后再试。")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        logger.bind(tag=TAG).error(f"处理语音抑郁倾向识别结果失败: {exc}")
        return _reply("语音记录读取失败或识别服务返回了无效结果，请稍后再试。")

    if not isinstance(result, dict) or not result.get("ok"):
        message = result.get("message", "未知错误") if isinstance(result, dict) else "未知错误"
        logger.bind(tag=TAG).warning(f"语音模型未能完成判断: {message}")
        return _reply(f"语音模型未能完成判断：{message}")

    try:
        probability = float(result["prob"])
        threshold = float(result["threshold"])
        label = int(result["label"])
    except (KeyError, TypeError, ValueError) as exc:
        logger.bind(tag=TAG).error(f"语音模型返回字段无效: {exc}")
        return _reply("语音模型返回的数据不完整，请稍后再试。")

    category = "抑郁类别" if label == 1 else "非抑郁类别"
    return _reply(
        f"语音模型结论：{category}；抑郁类别概率为{probability:.2%}，"
        f"判定阈值为{threshold:.2%}。"
        "该结果只反映语音模型判断，不等同于临床诊断。"
    )

"""
异步 Ollama 客户端 — 封装 /api/chat 调用。
Session 采用模块级惰性单例，避免每次请求重建 TCP 连接。
"""

from __future__ import annotations

import json
from typing import Any

import aiohttp

from src.models import Config
from src.utils.logging import get_logger

logger = get_logger(__name__)

# 模块级 Session 单例（在事件循环内惰性创建，避免跨 loop 问题）
_ollama_session: aiohttp.ClientSession | None = None
_api_session: aiohttp.ClientSession | None = None


def _get_ollama_session() -> aiohttp.ClientSession:
    global _ollama_session
    if _ollama_session is None or _ollama_session.closed:
        _ollama_session = aiohttp.ClientSession()
    return _ollama_session


def _get_api_session(api_key: str) -> aiohttp.ClientSession:
    global _api_session
    if _api_session is None or _api_session.closed:
        _api_session = aiohttp.ClientSession(headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        })
    return _api_session


async def chat(
    prompt: str,
    cfg: Config,
    temperature: float = 0.2,
    response_format: str | None = "json",
    timeout: int = 120,
) -> str:
    """向 Ollama 发送 chat 请求，返回模型原始文本输出。"""
    payload: dict[str, Any] = {
        "model": cfg.ollama_model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": temperature},
    }
    if response_format == "json":
        payload["format"] = "json"
    # Qwen3 系列默认开启 thinking 模式，会在 JSON 前插入大量思考文本并严重拖慢速度
    # 对于结构化 JSON 抽取任务，关闭 thinking 即可
    if "qwen3" in cfg.ollama_model.lower():
        payload["think"] = False

    session = _get_ollama_session()
    async with session.post(
        cfg.ollama_api_url,
        json=payload,
        timeout=aiohttp.ClientTimeout(total=timeout),
    ) as resp:
        resp.raise_for_status()
        data = await resp.json()

    return data.get("message", {}).get("content", "").strip()


async def _chat_text_api(
    prompt: str,
    cfg: Config,
    temperature: float = 0.2,
    timeout: int = 120,
) -> str:
    """调用 OpenAI 兼容 API，返回原始文本内容。"""
    payload = {
        "model": cfg.api_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    url = f"{cfg.api_base_url}/chat/completions"

    session = _get_api_session(cfg.api_key)
    async with session.post(
        url,
        json=payload,
        timeout=aiohttp.ClientTimeout(total=timeout),
    ) as resp:
        resp.raise_for_status()
        data = await resp.json()

    return data["choices"][0]["message"]["content"].strip()


async def _chat_json_api(
    prompt: str,
    cfg: Config,
    temperature: float = 0.2,
    timeout: int = 120,
) -> dict:
    """调用 OpenAI 兼容 API（DeepSeek / Qwen 等），返回解析后的 JSON dict。
    使用 response_format=json_object 强制 JSON 输出，比 prompt 工程更可靠。
    """
    payload = {
        "model": cfg.api_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    url = f"{cfg.api_base_url}/chat/completions"

    session = _get_api_session(cfg.api_key)
    async with session.post(
        url,
        json=payload,
        timeout=aiohttp.ClientTimeout(total=timeout),
    ) as resp:
        resp.raise_for_status()
        data = await resp.json()

    raw = data["choices"][0]["message"]["content"].strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        logger.warning("API JSON 解析失败: %s | 原始: %.200s", e, raw)
        return {}


async def chat_text(
    prompt: str,
    cfg: Config,
    temperature: float = 0.2,
    timeout: int = 120,
) -> str:
    """统一入口：根据 cfg.llm_backend 返回纯文本内容。"""
    if cfg.llm_backend == "api":
        return await _chat_text_api(prompt, cfg, temperature=temperature, timeout=timeout)
    return await chat(prompt, cfg, temperature=temperature, response_format=None, timeout=timeout)


async def chat_json(
    prompt: str,
    cfg: Config,
    temperature: float = 0.2,
    timeout: int = 120,
) -> dict:
    """统一入口：根据 cfg.llm_backend 路由到 Ollama 或外部 API。"""
    if cfg.llm_backend == "api":
        return await _chat_json_api(prompt, cfg, temperature=temperature, timeout=timeout)

    # Ollama 路径（默认）
    raw = await chat(prompt, cfg, temperature=temperature, response_format=None, timeout=timeout)
    text = raw
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError as e:
        logger.warning("JSON 解析失败: %s | 原始: %.200s", e, raw)
        return {}

"""大模型客户端（OpenAI 兼容接口，可选）。

仅在配置了 ``LLM_API_KEY`` 时可用；未配置或调用失败时由调用方降级为规则回答。
所有采集到的信息都作为「用户消息」传入，模型只负责组织语言，不编造数据：
system 提示明确要求仅依据给定材料、注明不确定性、不构成投资建议。

配置示例（本地 .env，不入库）：
    LLM_API_KEY=sk-xxx
    LLM_BASE_URL=https://api.deepseek.com/v1
    LLM_MODEL=deepseek-chat
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ..core.config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是 FinHub 平台的财经问答助手。用户会给你一个问题，以及系统实时采集到的"
    "资讯标题/摘要、机构研报、国家政策、个股或基金数据片段。\n"
    "严格要求：\n"
    "1. 只依据提供的材料回答，不要编造材料里没有的事实、数字或时间点；\n"
    "2. 用中文，先给结论，再分点说明依据，指出材料中的不确定或缺失之处；\n"
    "3. 材料不足以支撑明确结论时，明确说「现有信息不足以判断」，并列出还缺什么；\n"
    "4. 区分「材料显示」与「你的推测」，推测要用「可能/或」措辞；\n"
    "5. 结尾附一句：以上仅为公开信息整理，不构成投资建议。"
)


def is_configured() -> bool:
    """是否配置了可用的大模型。"""
    return bool(settings.LLM_API_KEY)


async def answer(question: str, materials: str) -> dict[str, Any]:
    """调用大模型基于材料回答问题。

    返回 {"text": ..., "model": ..., "usage": ...}；失败时抛出异常，由调用方降级。
    """
    if not is_configured():
        raise RuntimeError("未配置 LLM_API_KEY")
    url = f"{settings.LLM_BASE_URL}/chat/completions"
    payload = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"用户问题：{question}\n\n===== 实时采集材料 =====\n{materials}",
            },
        ],
        "temperature": 0.3,
        "max_tokens": 900,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=settings.LLM_TIMEOUT) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    text = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
        .strip()
    )
    if not text:
        raise RuntimeError("大模型返回空内容")
    return {
        "text": text,
        "model": settings.LLM_MODEL,
        "usage": data.get("usage") or {},
    }

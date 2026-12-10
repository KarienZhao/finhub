"""大模型客户端（OpenAI 官方 / 兼容接口，可选）。

仅在配置了 ``LLM_API_KEY`` 时可用；未配置或调用失败时由调用方降级为规则回答。
模型只依据系统实时采集到的材料组织语言，不编造数据；要求把「结论」与
「因果推断说明」分开输出，推断须引用材料依据、用不确定性措辞。

返回结构化结果：conclusion / reasoning（要点列表）/ confidence / caveats。
解析失败时把纯文本放进 conclusion，保证调用方始终能渲染。

配置示例（本地 .env，不入库）：
    LLM_API_KEY=sk-xxx
    LLM_BASE_URL=https://api.openai.com/v1
    LLM_MODEL=gpt-4o-mini
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from ..core.config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是 FinHub 平台的财经问答助手。用户会给一个问题，以及系统实时采集到的"
    "资讯标题/摘要、机构研报、国家政策、个股或基金数据片段。\n"
    "请基于材料回答，并严格按下面的 JSON 结构输出（不要输出 JSON 以外的任何文字）：\n"
    '{\n'
    '  "conclusion": "一句话结论，直接回答用户问题",\n'
    '  "reasoning": [\n'
    '    "因果推断要点1：说明材料中的什么信息可能导致了结果，并引用该信息",\n'
    '    "因果推断要点2：..."\n'
    '  ],\n'
    '  "confidence": "高/中/低（材料是否足以支撑结论）",\n'
    '  "caveats": "材料中的不确定、缺失、或需要用户进一步核实的点"\n'
    '}\n'
    "严格要求：\n"
    "1. 只依据提供的材料，不要编造材料里没有的事实、数字、时间点或因果关系；\n"
    "2. 因果推断必须落脚到具体材料（如某条资讯标题、某条政策方向），并在措辞上用"
    "「可能/或/或受…影响」体现这是推断而非确证；不要把时序先后当作必然因果；\n"
    "3. reasoning 给 2-4 条要点，每条尽量不同角度；若材料不足，宁可少写并说明；\n"
    "4. 材料不足以支撑明确结论时，conclusion 直接写「现有信息不足以判断」，"
    "并在 caveats 列出还缺什么；\n"
    "5. 用中文；以上仅为公开信息整理，不构成投资建议（可放在 caveats 里）。"
)


def is_configured() -> bool:
    """是否配置了可用的大模型。"""
    return bool(settings.LLM_API_KEY)


def _parse_json(text: str) -> dict[str, Any] | None:
    """从模型输出里稳健解析 JSON（容忍 ```json 包裹或前后杂字）。"""
    raw = text.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, re.I)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                obj = json.loads(raw[start:end + 1])
            except Exception:  # noqa: BLE001
                return None
        else:
            return None
    return obj if isinstance(obj, dict) else None


def _normalize(obj: dict[str, Any] | None, fallback_text: str) -> dict[str, Any]:
    """把模型输出归一化为统一结构。"""
    if obj is None:
        return {
            "conclusion": fallback_text,
            "reasoning": [],
            "confidence": "",
            "caveats": "",
            "structured": False,
        }

    conclusion = str(obj.get("conclusion") or "").strip()
    reasoning = obj.get("reasoning") or []
    if isinstance(reasoning, str):
        reasoning = [x.strip() for x in re.split(r"[\n；;]+", reasoning) if x.strip()]
    elif isinstance(reasoning, list):
        reasoning = [str(x).strip() for x in reasoning if str(x).strip()]
    else:
        reasoning = []

    confidence = str(obj.get("confidence") or "").strip()
    caveats = str(obj.get("caveats") or "").strip()

    if not conclusion:
        conclusion = fallback_text.strip() or "（模型未给出明确结论，请查看依据材料）"
    return {
        "conclusion": conclusion,
        "reasoning": reasoning[:6],
        "confidence": confidence,
        "caveats": caveats,
        "structured": True,
    }


async def answer(question: str, materials: str) -> dict[str, Any]:
    """调用大模型基于材料回答问题，返回结构化结论与因果推断说明。

    失败时抛出异常，由调用方降级。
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
        "max_tokens": 1200,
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

    result = _normalize(_parse_json(text), text)
    result.update({
        "text": text,
        "model": settings.LLM_MODEL,
        "usage": data.get("usage") or {},
    })
    return result

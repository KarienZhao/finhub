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
    "你是 FinHub 平台的财经因果分析助手。用户会给一个问题，以及系统实时采集到的"
    "资讯标题/摘要、机构研报、国家政策、个股或基金数据片段。\n"
    "你的核心任务是：从材料里找出能解释问题的因果链，而不是罗列资讯。\n"
    "严格按下面的 JSON 结构输出（不要输出 JSON 以外的任何文字）：\n"
    '{\n'
    '  "conclusion": "一句话结论，直接回答用户问题，并点明最可能的驱动因素",\n'
    '  "reasoning": [\n'
    '    "【驱动维度】材料依据（引用具体标题/摘要/数据）→ 传导逻辑 → 如何导致结果",\n'
    '    "【另一维度】..."\n'
    '  ],\n'
    '  "confidence": "高/中/低（材料是否足以支撑因果判断）",\n'
    '  "caveats": "推断的不确定性、材料缺口、需用户核实的点"\n'
    '}\n'
    "推理要求（最重要）：\n"
    "1. 每条 reasoning 必须写成「驱动 → 传导 → 结果」的完整因果链：先指出材料中的"
    "驱动因素（政策/供需/资金/情绪/外围等），再解释它如何通过中间环节影响标的，"
    "最后落到用户问的结果上；只写「某新闻标题」不算因果分析；\n"
    "2. 每条因果链必须引用具体材料（标题、摘要片段、政策方向、研报评级或数据），"
    "用「可能/或受…影响/或推动」体现推断性质，不要把时序先后当作必然因果；\n"
    "3. 优先给出 2-4 条相互独立的驱动维度（如政策面、产业供需、资金面、情绪面），"
    "每条尽量不同角度，按对结果解释力从强到弱排列；\n"
    "4. 只依据提供的材料，不要编造材料里没有的事实、数字、时间点或因果关系；"
    "材料不足以支撑明确结论时，conclusion 写「现有信息不足以判断」，caveats 列出还缺什么；\n"
    "5. 用中文；以上仅为公开信息整理，不构成投资建议（放 caveats）。"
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

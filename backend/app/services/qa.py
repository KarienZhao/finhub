"""智能问答：用户提问 → 实时采集信息 → 混合方式生成回答。

问题分两类：
1. **标的类**（个股 / 基金）：问题里能解析出明确代码或名称。
   采集资讯 + 研报 + 政策 + 已有的财务快照（若有缓存）。
2. **主题 / 板块类**（如「为啥今天半导体涨停」）：解析不出标的时，
   把整句作为关键词搜财经资讯，并筛出相关政策，作为解释依据。

回答有两档：
- 配置了兼容 OpenAI 的大模型（见 llm.py）：模型基于材料组织自然语言回答；
- 未配置或调用失败：用规则把材料整理成结构化摘要，模块仍可用。

两档都遵循：只基于采到的材料、不编造、附来源与免责声明；没有材料时
明确说「信息不足」，绝不拿演示数据或主观臆测回答。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from ..adapters.eastmoney import EastmoneyAdapter
from ..adapters.registry import registry
from ..core.config import settings
from . import llm, policy, research, resolver, store

logger = logging.getLogger(__name__)

# 问题里这些词出现时，优先按「主题/板块」而非标的解析
_TOPIC_HINTS = (
    "板块", "行业", "概念", "赛道", "大盘", "市场", "涨停", "跌停", "大涨", "大跌",
    "上涨", "下跌", "为什么", "为啥", "原因", "利好", "利空", "行情", "走势",
)
# 常见板块 / 主题关键词，用于从句子里抽取搜索词
_TOPIC_WORDS = (
    "半导体", "芯片", "人工智能", "算力", "新能源", "光伏", "储能", "锂电池",
    "医药", "创新药", "白酒", "消费", "机器人", "低空经济", "军工", "券商",
    "银行", "房地产", "煤炭", "有色", "黄金", "石油", "汽车", "自动驾驶",
    "数据要素", "国企改革", "华为", "苹果", "特斯拉", "英伟达",
)
_CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def _extract_topic(question: str) -> str:
    """从问题里抽取板块 / 主题搜索词。"""
    hits = [word for word in _TOPIC_WORDS if word in question]
    if hits:
        # 保留出现顺序里最长的词，避免「芯片半导体」重复搜索过窄
        return max(hits, key=len)
    # 没有内置词表命中：去掉问句常见词，保留核心短语
    cleaned = re.sub(
        r"(请问|帮我|我想知道|为什么|为啥|什么原因|今天|现在|最近|最近为什么|"
        r"涨停|跌停|大涨|大跌|上涨|下跌|原因|分析|一下|怎么回事|？|\?)",
        " ", question,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，。、！!~ ")
    return cleaned[:24] or question[:24]


async def _classify(question: str) -> dict[str, Any]:
    """判断问题类型并解析标的。"""
    code_match = _CODE_RE.search(question)
    # 6 位代码：先按股票解析，再按基金解析
    if code_match:
        code = code_match.group(1)
        stock = await resolver.resolve(code, "stock")
        if stock and (not stock.name or not stock.name.startswith(code)):
            return {"kind": "stock", "code": stock.code, "name": stock.name}
        fund = await resolver.resolve(code, "fund")
        return {"kind": "fund", "code": code, "name": fund.name if fund else code}

    # 名称解析：整句直接解析通常失败，尝试抽取其中的机构 / 公司名
    # 先整句试一次（如「贵州茅台值得买吗」通常能命中）
    for asset in ("stock", "fund"):
        ref = await resolver.resolve(question[:18], asset)
        if ref and ref.name and ref.name in question:
            return {"kind": asset, "code": ref.code, "name": ref.name}

    topic = _extract_topic(question)
    return {"kind": "topic", "topic": topic}


async def _collect_topic(topic: str) -> dict[str, Any]:
    """主题 / 板块类：采集资讯与政策。"""
    adapter = EastmoneyAdapter()
    news: list[dict[str, Any]] = []
    notes: list[str] = []
    try:
        for keyword in (f"{topic} 涨停 原因", f"{topic} 最新消息"):
            try:
                raw = await adapter._fetch_news(keyword, "", 20)
                for item in raw:
                    news.append(
                        {
                            "title": item.title,
                            "summary": (item.summary or "")[:160],
                            "media": item.media_name,
                            "date": (item.published_at or "")[:16],
                            "url": item.url,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("主题资讯采集失败 %s：%s", keyword, exc)
                notes.append(f"资讯采集失败（{keyword}）：{exc}")
    finally:
        await adapter.close()

    # 去重（按标题）
    seen: set[str] = set()
    news = [n for n in news if not (n["title"] in seen or seen.add(n["title"]))][:14]

    policies: list[dict[str, Any]] = []
    try:
        payload = await policy.collect_policies([], 60)
        for item in payload.get("items", []):
            text = f"{item.get('title','')} {item.get('summary','')}"
            if topic in text or any(w in text for w in _topic_policy_words(topic)):
                policies.append(
                    {
                        "title": item.get("title", ""),
                        "summary": (item.get("summary") or "")[:160],
                        "date": item.get("date", ""),
                        "impact": item.get("impact") or {},
                    }
                )
        policies.sort(key=lambda x: x.get("date") or "", reverse=True)
        policies = policies[:6]
    except Exception as exc:  # noqa: BLE001
        logger.warning("主题政策采集失败：%s", exc)
        notes.append(f"政策采集失败：{exc}")

    return {
        "news": news,
        "news_sentiment": research._sentiment(news),
        "policies": policies,
        "policy_direction": research._policy_direction(policies),
        "notes": notes,
    }


def _topic_policy_words(topic: str) -> list[str]:
    """主题词对应的常见政策措辞，提高政策命中率。"""
    mapping = {
        "半导体": ("芯片", "集成电路", "半导体"),
        "芯片": ("集成电路", "半导体"),
        "人工智能": ("人工智能", "算力", "大模型"),
        "算力": ("算力", "数据中心", "人工智能"),
        "新能源": ("新能源", "光伏", "储能"),
        "光伏": ("光伏", "新能源"),
        "储能": ("储能", "新能源"),
        "医药": ("医药", "生物医药", "创新药"),
        "创新药": ("创新药", "医药"),
        "低空经济": ("低空", "无人机", "通航"),
        "机器人": ("机器人", "智能制造"),
        "白酒": ("消费", "食品饮料"),
    }
    return [w for w in mapping.get(topic, ()) if w != topic]


async def _collect_asset(kind: str, code: str, name: str) -> dict[str, Any]:
    """标的类：复用资讯 / 研报 / 政策采集，并带上已有快照的行情与指标。"""
    info = await research.gather(
        asset_type=kind,
        code=code,
        name=name,
        industry="",
        theme_keys=[],
        theme_map=[],
    )
    # 已有快照里的行情 / 关键指标（有则用，无则跳过，不触发新采集以免问答过慢）
    snapshot: dict[str, Any] = {}
    bundle, _cached = store.load_bundle(kind, code)
    if bundle and "演示" not in (bundle.source_name or ""):
        try:
            snapshot = {"name": bundle.name or name, "quote": bundle.quote or {}}
        except Exception:  # noqa: BLE001
            snapshot = {}
    info["snapshot"] = snapshot
    return info


def _materials_text(question: str, kind: str, info: dict[str, Any]) -> str:
    """把采集结果组织成给模型的材料文本（不含任何臆测）。"""
    lines: list[str] = []
    if kind == "topic":
        lines.append(f"问题主题：{info.get('topic', '')}")
    else:
        lines.append(f"标的：{info.get('name', '')}（{info.get('code', '')}，{kind}）")
    snap = info.get("snapshot") or {}
    quote = snap.get("quote")
    if quote:
        if isinstance(quote, dict):
            qtext = "，".join(f"{k}={v}" for k, v in list(quote.items())[:16])
        else:
            qtext = "，".join(
                f"{k}={getattr(quote, k)}"
                for k in ("price", "change_pct", "pe_ttm", "pb", "total_mv")
                if getattr(quote, k, None) is not None
            )
        if qtext:
            lines.append("行情快照：" + qtext[:600])

    news = info.get("news") or []
    lines.append(f"财经资讯（{len(news)} 条）：")
    for i, n in enumerate(news[:12], 1):
        lines.append(
            f"  {i}. [{n.get('date','')}] {n.get('title','')} — {n.get('summary','')}"
        )
    reports = info.get("reports") or []
    if reports:
        lines.append(f"机构研报（{len(reports)} 篇）：")
        for i, r in enumerate(reports[:8], 1):
            lines.append(
                f"  {i}. [{r.get('date','')}] {r.get('org','')} {r.get('title','')} "
                f"评级 {r.get('rating','')}"
            )
    policies = info.get("policies") or []
    lines.append(f"相关政策（{len(policies)} 条）：")
    for i, p in enumerate(policies[:8], 1):
        lines.append(
            f"  {i}. [{p.get('date','')}] {p.get('title','')} — "
            f"方向 {(p.get('impact') or {}).get('direction','未标注')}"
        )
    notes = info.get("notes") or []
    if notes:
        lines.append("采集备注：" + "；".join(notes[:4]))
    lines.append("采集时间：" + datetime.now().strftime("%Y-%m-%d %H:%M"))
    return "\n".join(lines)


def _rule_answer(question: str, kind: str, info: dict[str, Any]) -> dict[str, Any]:
    """无大模型时的规则回答：结论 + 材料线索梳理（明确标注未作因果推断）。"""
    news = info.get("news") or []
    policies = info.get("policies") or []
    reports = info.get("reports") or []
    sentiment = info.get("news_sentiment") or {}
    direction = info.get("policy_direction") or {}

    if not news and not policies and not reports:
        return {
            "conclusion": "本次未采集到与该问题直接相关的财经资讯、研报或政策信息，暂时无法给出有依据的回答。",
            "reasoning": [],
            "confidence": "低",
            "caveats": "建议换一个更具体的关键词（如公司名、行业名、代码），或稍后再试。",
        }

    subject = f"「{info.get('topic', '')}」" if kind == "topic" else f"{info.get('name','')}（{info.get('code','')}）"
    conclusion = (
        f"围绕{subject}，本次实时采集到 {len(news)} 条资讯、{len(reports)} 篇研报、"
        f"{len(policies)} 条相关政策；资讯情绪{sentiment.get('label','中性')}，"
        f"政策方向{direction.get('label','中性')}。以下为材料要点，供判断参考。"
    )

    reasoning: list[str] = []
    if news:
        titles = "；".join(
            f"[{n.get('date','')}] {n.get('title','')}" for n in news[:4]
        )
        reasoning.append(
            f"财经资讯（情绪{sentiment.get('label','中性')}，正向词{sentiment.get('positive_hits',0)}/"
            f"负向词{sentiment.get('negative_hits',0)}）：{titles}。"
        )
    if policies:
        titles = "；".join(f"[{p.get('date','')}] {p.get('title','')}" for p in policies[:3])
        reasoning.append(f"政策面（整体方向{direction.get('label','中性')}）：{titles}。")
    if reports:
        titles = "；".join(
            f"[{r.get('date','')}] {r.get('org','')} {r.get('title','')}（评级{r.get('rating','')}）"
            for r in reports[:3]
        )
        reasoning.append(f"机构研报：{titles}。")

    caveats = (
        "当前为规则摘要模式，以上仅按材料罗列线索、未作因果推断；新闻标题仅代表媒体观点，"
        "请点击来源核实原文。配置大模型后可生成带因果推断的解读。以上仅为公开信息整理，不构成投资建议。"
    )
    return {
        "conclusion": conclusion,
        "reasoning": reasoning,
        "confidence": "中" if (news and (policies or reports)) else "低",
        "caveats": caveats,
    }

async def answer_question(question: str) -> dict[str, Any]:
    """问答主入口。返回结构化结果供 API 与前端渲染。"""
    question = (question or "").strip()
    if len(question) < 2:
        raise ValueError("问题太短，请至少输入 2 个字")

    classified = await _classify(question)
    kind = classified["kind"]
    if kind == "topic":
        info = await _collect_topic(classified["topic"])
        info["topic"] = classified["topic"]
    else:
        info = await _collect_asset(kind, classified["code"], classified["name"])
        info["code"] = classified["code"]
        info["name"] = classified["name"]

    materials = _materials_text(question, kind, info)
    mode = "rule"
    model = ""
    error = ""
    structured = False
    result: dict[str, Any] = {}

    if llm.is_configured():
        try:
            result = await llm.answer(question, materials)
            mode = "llm"
            model = result.get("model", "")
            structured = result.get("structured", False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("大模型回答失败，降级为规则摘要：%s", exc)
            error = f"大模型调用失败，已降级为规则摘要：{exc}"

    if mode != "llm" or not result.get("conclusion"):
        result = _rule_answer(question, kind, info)

    conclusion = result.get("conclusion", "")
    reasoning = result.get("reasoning") or []
    confidence = result.get("confidence", "")
    caveats = result.get("caveats", "")

    # answer 保留旧的「结论 + 推断要点」纯文本，兼容旧前端；新前端用独立字段。
    answer_parts = [conclusion]
    if reasoning:
        answer_parts.append("")
        answer_parts.append("因果推断说明：")
        answer_parts.extend("· " + r for r in reasoning)
    if caveats:
        answer_parts.append("")
        answer_parts.append(caveats)
    answer_text = "\n".join(answer_parts)

    return {
        "question": question,
        "kind": kind,
        "topic": info.get("topic", ""),
        "code": info.get("code", ""),
        "name": info.get("name", ""),
        "mode": mode,
        "model": model,
        "answer": answer_text,
        "conclusion": conclusion,
        "reasoning": reasoning,
        "confidence": confidence,
        "caveats": caveats,
        "structured": structured,
        "error": error,
        "collected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "evidence": {
            "news": (info.get("news") or [])[:12],
            "reports": (info.get("reports") or [])[:8],
            "policies": (info.get("policies") or [])[:8],
            "notes": info.get("notes") or [],
        },
        "sources": [
            "东方财富财经搜索（资讯）",
            "东方财富研报中心（机构评级）" if kind == "stock" else "—",
            "中国政府网「最新政策」+ 财经新政资讯（政策）",
        ],
        "disclaimer": "本回答基于公开信息自动整理，不构成投资建议；具体决策请核实原始信息并结合自身情况。",
    }

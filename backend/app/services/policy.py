"""政策雷达：实时采集最新政策，并给出对股票 / 基金的影响分析。

数据来源
--------
1. **中国政府网「最新政策」**（``gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json``）——
   中共中央、国务院公开发布的政策文件，权威且更新及时；
2. **东方财富财经搜索** —— 证监会、央行、财政部、金融监管总局、发改委等
   财经新政动态的媒体报道，用于补充政策解读与落地进展。

影响分析方式
------------
* 主题匹配：把标题 / 摘要与 ``policy_themes.json`` 的关键词匹配，得到受影响主题；
* 方向判断：按「支持 / 鼓励 / 减税 / 降准 / 补贴 / 试点」等正向词与
  「监管 / 限制 / 处罚 / 收紧 / 规范」等审慎词做简单打分；
* 标的映射：从「榜单引擎」的主题映射里取该主题下评分靠前的股票与基金。

所有结论都是**规则匹配**的结果，页面会明确标注需要结合原文复核。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any

import httpx

from ..adapters.eastmoney import EastmoneyAdapter, _strip_tags
from ..core.config import settings
from .recommender import load_themes, match_themes

logger = logging.getLogger(__name__)

GOV_POLICY_URL = "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"

# 只保留与资本市场 / 产业 / 财政金融相关的政策
FINANCE_KEYWORDS = (
    "金融", "资本市场", "证券", "基金", "银行", "保险", "债券", "利率", "降准", "降息",
    "货币", "财政", "税", "税收", "上市", "融资", "并购", "重组", "回购", "分红",
    "投资", "产业", "制造", "科技", "新能源", "电力", "能源", "医药", "消费", "房地产",
    "出口", "外贸", "外资", "民营", "国企", "央企", "市值", "监管", "会计", "审计",
    "人工智能", "数据", "算力", "芯片", "半导体", "汽车", "农业", "基建", "物流",
)

POSITIVE_WORDS = (
    "支持", "鼓励", "促进", "推动", "加快", "培育", "壮大", "减税", "降费", "补贴",
    "降准", "降息", "试点", "放宽", "提振", "扩大", "优惠", "扶持", "增量", "突破",
)
CAUTIOUS_WORDS = (
    "监管", "限制", "处罚", "收紧", "规范", "整治", "防范", "风险", "严禁", "整顿",
    "问责", "退市", "违规", "杠杆", "泡沫",
)

SEARCH_KEYWORDS = (
    "证监会 政策",
    "央行 货币政策",
    "财政部 政策",
    "金融监管总局",
    "发改委 产业政策",
    "国务院 金融",
)


def _direction(text: str) -> tuple[str, str]:
    """返回 ``(方向, 说明)``。"""
    positive = sum(1 for word in POSITIVE_WORDS if word in text)
    cautious = sum(1 for word in CAUTIOUS_WORDS if word in text)
    if positive >= cautious + 2:
        return "偏利好", f"文本中正向表述 {positive} 处、审慎表述 {cautious} 处，政策取向偏支持。"
    if cautious >= positive + 2:
        return "偏审慎", f"文本中审慎表述 {cautious} 处、正向表述 {positive} 处，需关注合规与成本变化。"
    return "中性", f"正向表述 {positive} 处、审慎表述 {cautious} 处，整体以规范与完善为主。"


def _is_finance_related(text: str) -> bool:
    return any(word in text for word in FINANCE_KEYWORDS)


def _impact(item: dict[str, Any], theme_map: list[dict[str, Any]]) -> dict[str, Any]:
    """给一条政策生成影响分析。"""
    text = f"{item['title']} {item.get('summary', '')}"
    hits = match_themes(text, load_themes().get("themes", []))
    direction, note = _direction(text)
    by_key = {theme["key"]: theme for theme in theme_map}

    affected = []
    for theme in hits[:3]:
        mapped = by_key.get(theme["key"])
        if not mapped:
            continue
        affected.append(
            {
                "key": theme["key"],
                "name": theme["name"],
                "rationale": theme.get("rationale", ""),
                "stocks": mapped.get("stocks", [])[:5],
                "funds": mapped.get("funds", [])[:3],
            }
        )

    if affected:
        headline = (
            f"主要影响「{'、'.join(a['name'] for a in affected)}」方向，"
            f"对相关行业收入预期与估值中枢形成{direction}导向。"
        )
    else:
        headline = "未命中已配置的政策主题，可能属于普适性制度安排，对单一行业影响有限。"

    return {
        "direction": direction,
        "direction_note": note,
        "headline": headline,
        "themes": affected,
        "stock_note": "下列标的为该主题下评分靠前的样本，不代表政策直接受益顺序。",
    }


async def _fetch_gov_policies(client: httpx.AsyncClient, limit: int) -> list[dict[str, Any]]:
    resp = await client.get(GOV_POLICY_URL, headers={"Referer": "https://www.gov.cn/zhengce/zuixin/"})
    resp.raise_for_status()
    data = json.loads(resp.content.decode("utf-8", errors="ignore"))
    items: list[dict[str, Any]] = []
    for row in data if isinstance(data, list) else []:
        title = _strip_tags(str(row.get("TITLE") or ""))
        if not title or not _is_finance_related(title):
            continue
        items.append(
            {
                "id": f"gov-{row.get('URL') or title}",
                "title": title,
                "date": str(row.get("DOCRELPUBTIME") or "")[:10],
                "url": str(row.get("URL") or ""),
                "source": "中国政府网 · 最新政策",
                "source_type": "official",
                "summary": "",
            }
        )
        if len(items) >= limit:
            break
    return items


async def _fetch_media_policies(adapter: EastmoneyAdapter, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for keyword in SEARCH_KEYWORDS:
        try:
            news = await adapter._fetch_news(keyword, "", 12)
        except Exception as exc:  # noqa: BLE001
            logger.warning("政策资讯检索失败（%s）：%s", keyword, exc)
            continue
        for row in news:
            if row.external_id in seen:
                continue
            seen.add(row.external_id)
            text = f"{row.title} {row.summary}"
            if not _is_finance_related(text):
                continue
            items.append(
                {
                    "id": f"media-{row.external_id}",
                    "title": row.title,
                    "date": (row.published_at or "")[:10],
                    "url": row.url,
                    "source": f"{row.media_name or '财经媒体'}（检索词：{keyword}）",
                    "source_type": "media",
                    "summary": row.summary[:180],
                }
            )
            if len(items) >= limit:
                return items
    return items


async def collect_policies(theme_map: list[dict[str, Any]], limit: int = 40) -> dict[str, Any]:
    """采集政策并生成影响分析。"""
    adapter = EastmoneyAdapter()
    official: list[dict[str, Any]] = []
    media: list[dict[str, Any]] = []
    notes: list[str] = []
    try:
        async with httpx.AsyncClient(
            timeout=settings.EM_TIMEOUT,
            headers={"User-Agent": settings.USER_AGENT},
            follow_redirects=True,
        ) as client:
            try:
                official = await _fetch_gov_policies(client, limit)
            except Exception as exc:  # noqa: BLE001
                logger.warning("中国政府网政策拉取失败：%s", exc)
                notes.append(f"中国政府网政策拉取失败：{exc}")
        try:
            media = await _fetch_media_policies(adapter, limit)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"财经新政资讯拉取失败：{exc}")
    finally:
        await adapter.close()

    items = official + media
    items.sort(key=lambda item: item.get("date") or "", reverse=True)
    for item in items:
        item["impact"] = _impact(item, theme_map)

    finance_new = [item for item in items if _is_finance_new(item["title"])]
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source_name": "中国政府网 + 东方财富财经搜索",
        "counts": {
            "total": len(items),
            "official": len(official),
            "media": len(media),
            "finance_new": len(finance_new),
        },
        "items": items[:limit],
        "finance_new": finance_new[:15],
        "notes": notes,
        "disclaimer": (
            "政策原文以中国政府网与各部委官网发布为准；影响分析为关键词规则匹配结果，"
            "不代表政策制定部门的立场，也不构成投资建议。"
        ),
    }


def _is_finance_new(title: str) -> bool:
    """是否属于「财务 / 金融新政」（对股票与基金有直接影响）。"""
    words = (
        "资本市场", "证券", "基金", "上市", "融资", "并购", "重组", "回购", "分红",
        "利率", "降准", "降息", "货币", "财政", "税", "债券", "银行", "保险", "监管",
        "会计", "审计", "市值",
    )
    return any(word in title for word in words)

"""评估前的信息采集：财经频道内容 + 机构研报 + 国家政策。

「买入评估」在给出结论之前，先把三类公开信息拉齐：

1. **财经频道资讯**：东方财富财经搜索（按标的名称 / 代码），做关键词情绪统计；
2. **机构研报与评级**：东方财富研报接口，统计近一年「买入 / 增持 / 中性 / 减持」
   的分布与最新观点；
3. **国家政策**：中国政府网「最新政策」+ 财经新政资讯，筛出与该标的
   行业 / 主题相关的条目，并给出方向判断。

采集结果全部随评估结论一起返回，页面上逐条展示，方便用户自行复核。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx

from ..adapters.eastmoney import EastmoneyAdapter
from ..core.config import settings
from . import policy as policy_service

logger = logging.getLogger(__name__)

REPORT_URL = "https://reportapi.eastmoney.com/report/list"

POSITIVE_WORDS = (
    "增长", "上涨", "利好", "突破", "超预期", "回购", "分红", "中标", "订单", "扩产",
    "提价", "创新高", "受益", "改善", "回升", "获批", "量产", "签约", "合作", "领涨",
)
NEGATIVE_WORDS = (
    "下滑", "亏损", "减持", "处罚", "调查", "风险", "下跌", "低于预期", "退市", "诉讼",
    "违约", "裁员", "停产", "警示", "问询", "质押", "爆雷", "恶化", "承压", "领跌",
)

RATING_SCORE = {"买入": 100, "强烈推荐": 100, "推荐": 90, "增持": 80, "持有": 60, "中性": 50, "观望": 45, "减持": 20, "卖出": 10}


def _sentiment(items: list[dict[str, Any]]) -> dict[str, Any]:
    positive = negative = 0
    for item in items:
        text = f"{item.get('title', '')} {item.get('summary', '')}"
        positive += sum(1 for word in POSITIVE_WORDS if word in text)
        negative += sum(1 for word in NEGATIVE_WORDS if word in text)
    total = positive + negative
    if total == 0:
        score = 50.0
        label = "中性"
    else:
        score = round(positive / total * 100, 1)
        label = "偏正面" if score >= 60 else ("偏负面" if score <= 40 else "中性")
    return {
        "count": len(items),
        "positive_hits": positive,
        "negative_hits": negative,
        "score": score,
        "label": label,
    }


async def _fetch_reports(client: httpx.AsyncClient, code: str, limit: int = 20) -> list[dict[str, Any]]:
    """拉取近一年机构研报。"""
    end = datetime.now()
    begin = end - timedelta(days=365)
    params = {
        "cb": "",
        "industryCode": "*",
        "pageSize": limit,
        "industry": "*",
        "rating": "*",
        "ratingChange": "*",
        "beginTime": begin.strftime("%Y-%m-%d"),
        "endTime": end.strftime("%Y-%m-%d"),
        "pageNo": 1,
        "fields": "",
        "qType": 0,
        "orgCode": "",
        "code": code,
        "rcode": "",
        "p": 1,
        "pageNum": 1,
    }
    resp = await client.get(REPORT_URL, params=params, headers={"Referer": "https://data.eastmoney.com/report/"})
    resp.raise_for_status()
    text = resp.text.strip()
    if text.startswith("("):
        start = text.find("{")
        end_index = text.rfind("}")
        text = text[start : end_index + 1]
    data = json.loads(text)
    rows = data.get("data") or []
    items = []
    for row in rows:
        items.append(
            {
                "title": str(row.get("title") or ""),
                "org": str(row.get("orgSName") or row.get("orgName") or ""),
                "date": str(row.get("publishDate") or "")[:10],
                "rating": str(row.get("emRatingName") or ""),
                "rating_change": str(row.get("ratingChange") or ""),
                "predict_this_year_eps": row.get("predictThisYearEps"),
                "predict_this_year_pe": row.get("predictThisYearPe"),
                "url": f"https://data.eastmoney.com/report/zw_stock.jshtml?infocode={row.get('infoCode')}",
            }
        )
    return items


def _rating_stats(reports: list[dict[str, Any]]) -> dict[str, Any]:
    distribution: dict[str, int] = {}
    scores: list[float] = []
    for report in reports:
        rating = report.get("rating") or "未评级"
        distribution[rating] = distribution.get(rating, 0) + 1
        if rating in RATING_SCORE:
            scores.append(RATING_SCORE[rating])
    score = round(sum(scores) / len(scores), 1) if scores else 50.0
    return {
        "count": len(reports),
        "distribution": distribution,
        "score": score,
        "latest": reports[0] if reports else None,
    }


def _relevant_policies(
    items: list[dict[str, Any]],
    name: str,
    industry: str,
    theme_keys: list[str],
    themes: list[dict[str, Any]] | None = None,
    extra_keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    """筛出与该标的相关的政策条目。

    匹配口径：政策标题 / 摘要命中该标的所属主题的「政策关键词」，
    或直接提到标的名称 / 所属行业（基金还会加上前十大持仓股及其行业）。
    """
    keywords: list[str] = [word for word in (name, industry) if word]
    for theme in themes or []:
        if theme.get("key") in theme_keys:
            keywords.extend(theme.get("policy_keywords") or [])
            keywords.extend(theme.get("keywords") or [])
    keywords.extend(extra_keywords or [])
    keywords = [word for word in dict.fromkeys(keywords) if word]

    relevant = []
    for item in items:
        text = f"{item.get('title', '')} {item.get('summary', '')}"
        hit = [word for word in keywords if word in text]
        if hit:
            item = {**item, "matched_keywords": hit[:3]}
            relevant.append(item)
    relevant.sort(key=lambda item: item.get("date") or "", reverse=True)
    return relevant[:6]


def _policy_direction(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {"score": 50.0, "label": "无直接相关政策", "count": 0}
    mapping = {"偏利好": 80.0, "中性": 55.0, "偏审慎": 35.0}
    scores = [mapping.get((item.get("impact") or {}).get("direction", "中性"), 55.0) for item in items]
    score = round(sum(scores) / len(scores), 1)
    label = "偏利好" if score >= 65 else ("偏审慎" if score <= 45 else "中性")
    return {"score": score, "label": label, "count": len(items)}


async def gather(
    asset_type: str,
    code: str,
    name: str,
    industry: str = "",
    theme_keys: list[str] | None = None,
    theme_map: list[dict[str, Any]] | None = None,
    extra_keywords: list[str] | None = None,
) -> dict[str, Any]:
    """采集评估所需的三类信息。"""
    theme_keys = theme_keys or []
    adapter = EastmoneyAdapter()
    notes: list[str] = []
    news: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    policies: list[dict[str, Any]] = []

    try:
        try:
            raw_news = await adapter._fetch_news(f"{name} {code}".strip(), "", 20)
            news = [
                {
                    "title": item.title,
                    "summary": item.summary[:140],
                    "media": item.media_name,
                    "date": item.published_at[:16],
                    "url": item.url,
                }
                for item in raw_news
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("资讯采集失败：%s", exc)
            notes.append(f"财经资讯采集失败：{exc}")

        if asset_type == "stock":
            try:
                async with httpx.AsyncClient(
                    timeout=settings.EM_TIMEOUT,
                    headers={"User-Agent": settings.USER_AGENT},
                    follow_redirects=True,
                ) as client:
                    reports = await _fetch_reports(client, code)
            except Exception as exc:  # noqa: BLE001
                logger.warning("研报采集失败：%s", exc)
                notes.append(f"机构研报采集失败：{exc}")

        try:
            payload = await policy_service.collect_policies(theme_map or [], 80)
            policies = _relevant_policies(
                payload.get("items", []),
                name,
                industry,
                theme_keys,
                policy_service.load_themes().get("themes", []),
                extra_keywords,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("政策采集失败：%s", exc)
            notes.append(f"政策采集失败：{exc}")
    finally:
        await adapter.close()

    return {
        "collected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "news": news[:12],
        "news_sentiment": _sentiment(news),
        "reports": reports[:10],
        "rating": _rating_stats(reports),
        "policies": policies,
        "policy_direction": _policy_direction(policies),
        "sources": [
            "东方财富财经搜索（资讯）",
            "东方财富研报中心（机构评级）" if asset_type == "stock" else "—",
            "中国政府网「最新政策」+ 财经新政资讯（政策）",
        ],
        "notes": notes,
    }

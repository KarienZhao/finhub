"""买入评估：输入一个代码，给出「是否值得买」的规则化结论。

结论**不是**预测涨跌，而是把三件事摆在一起打分：

1. ``analyzer`` 的五维财务评分与风险规则（个股）/ 收益风险指标（基金）；
2. 该标的在全市场样本池中的分位位置（来自榜单引擎的缓存）；
3. 政策主题命中与当前市场走向（指数均线 + 涨跌家数）。

输出包含：结论等级、一句话理由、支撑点、风险点、建议入场方式与数据依据。
所有判断都标注了依据来源，页面显著提示「不构成投资建议」。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException

from ..adapters.base import FetchContext
from ..adapters.registry import registry
from ..adapters.tencent import TencentAdapter
from ..core.config import settings
from ..models.schemas import FUND_DATASETS, STOCK_DATASETS
from . import analyzer, recommender, research, store

logger = logging.getLogger(__name__)

PICKS_TTL = 6 * 3600

DEMO_SOURCE_LABEL = "内置演示数据"


def _is_demo(bundle: Any) -> bool:
    """是否为兜底的虚构演示数据。"""
    if bundle is None:
        return False
    if bundle.source_name == DEMO_SOURCE_LABEL:
        return True
    return any("演示数据" in note for note in (bundle.notes or []))

LEVELS = (
    (78, "推荐关注", "is-good"),
    (65, "谨慎看好", "is-ok"),
    (52, "观望等待", "is-wait"),
    (0, "暂不推荐", "is-bad"),
)


def _level(score: float) -> tuple[str, str]:
    for threshold, label, css in LEVELS:
        if score >= threshold:
            return label, css
    return "暂不推荐", "is-bad"


_SUMMARY_TAIL = {
    "推荐关注": "可按分批方式纳入观察并择机布局。",
    "谨慎看好": "建议小仓位分批，或等短板改善后再考虑加仓。",
    "观望等待": "建议先观察，等业绩、评级或政策出现改善再考虑。",
    "暂不推荐": "不建议新增仓位。",
}


def _summary_for(
    label: str, parts: list[tuple[str, float, float, bool]] | None = None
) -> str:
    """结论摘要：点出最强与最弱维度，让结论与实际采集到的依据对得上。"""
    tail = _SUMMARY_TAIL.get(label, "")
    used = [(name, score) for name, _weight, score, ok in (parts or []) if ok]
    if len(used) >= 2:
        strong = max(used, key=lambda item: item[1])
        weak = min(used, key=lambda item: item[1])
        if strong[1] - weak[1] >= 12:
            return (
                f"{strong[0]}偏正面（{strong[1]:.0f} 分），但{weak[0]}只有 {weak[1]:.0f} 分，"
                f"是当前主要短板。{tail}"
            )
        return (
            f"各维度得分接近（{weak[1]:.0f}~{strong[1]:.0f} 分），没有明显短板也没有突出长板。{tail}"
        )
    return tail


def _percentile(values: list[float], value: float | None, invert: bool = False) -> float | None:
    """value 在 values 中的分位（0~100）。"""
    if value is None or not values:
        return None
    below = sum(1 for v in values if v <= value)
    pct = below / len(values) * 100
    return round(100 - pct if invert else pct, 1)


def _find(pool: list[dict[str, Any]], code: str) -> dict[str, Any] | None:
    for item in pool:
        if item.get("code") == code:
            return item
    return None


async def _load_picks() -> dict[str, Any]:
    payload, _ = store.load_market_cache("picks", PICKS_TTL)
    if payload:
        return payload
    payload = await recommender.build_picks()
    store.save_market_cache("picks", payload)
    return payload


def _stock_verdict(
    bundle: Any, analysis: dict[str, Any], pool_item: dict[str, Any] | None, pool: list[dict[str, Any]]
) -> dict[str, Any]:
    scores = analysis.get("scores") or {}
    five = float(scores.get("total") or 0)
    risks = analysis.get("risks") or []
    high_risks = [r for r in risks if r.get("level") in ("high", "medium")]

    supports: list[str] = []
    cautions: list[str] = []
    detail: dict[str, Any] = {"五维财务评分": round(five, 1)}

    if pool_item:
        roe_pct = _percentile(
            [s["roe"] for s in pool if s.get("roe") is not None], pool_item.get("roe")
        )
        growth_pct = _percentile(
            [s["growth_score"] for s in pool], pool_item.get("growth_score")
        )
        quality_pct = _percentile(
            [s["quality_score"] for s in pool], pool_item.get("quality_score")
        )
        pe_pct = _percentile(
            [s["pe_ttm"] for s in pool if s.get("pe_ttm") and s["pe_ttm"] > 0],
            pool_item.get("pe_ttm"),
            invert=True,
        )
        detail["同类质量分位"] = quality_pct
        detail["同类成长分位"] = growth_pct
        detail["估值分位(越低越便宜)"] = pe_pct
        if quality_pct is not None:
            supports.append(
                f"质量综合分 {pool_item['quality_score']}，在 {len(pool)} 只样本中处于前 "
                f"{max(round(100 - quality_pct, 1), 0.1)}%。"
            )
        if growth_pct is not None:
            supports.append(
                f"成长综合分 {pool_item['growth_score']}，在样本中处于前 "
                f"{max(round(100 - growth_pct, 1), 0.1)}%。"
            )
        if pe_pct is not None:
            if pe_pct >= 70:
                supports.append(f"PE(TTM) {pool_item['pe_ttm']:.1f} 倍，估值比 {pe_pct:.0f}% 的样本更便宜。")
            elif pe_pct <= 30:
                cautions.append(f"PE(TTM) {pool_item['pe_ttm']:.1f} 倍，估值高于 {100 - pe_pct:.0f}% 的样本。")
        if pool_item.get("policy_boost"):
            supports.append(f"所属行业「{pool_item['industry']}」命中政策主题，加分 {pool_item['policy_boost']:.0f} 分。")
        rank_score = round(
            0.5 * (quality_pct or 50) + 0.5 * (growth_pct or 50), 1
        )
    else:
        cautions.append("该标的不在全市场样本池内（多为小市值或新股），缺少同类分位对比。")
        rank_score = 50.0

    for risk in high_risks[:3]:
        cautions.append(f"{risk.get('title')}：{risk.get('detail')}")

    total = round(0.55 * five + 0.45 * rank_score, 1)
    if high_risks:
        total = round(total - 4 * len(high_risks), 1)
    if pool_item and pool_item.get("policy_boost"):
        total = round(min(total + 2, 100), 1)

    label, css = _level(total)
    if label == "推荐关注":
        summary = "基本面与同类分位都占优，可按分批方式纳入观察并择机布局。"
    elif label == "谨慎看好":
        summary = "整体不差但存在明显短板，建议小仓位分批或等待更好的价格。"
    elif label == "观望等待":
        summary = "优势不足以覆盖风险，建议先观察，等业绩或价格出现改善再考虑。"
    else:
        summary = "当前性价比与基本面均不占优，不建议新增仓位。"

    return {
        "score": total,
        "level": label,
        "level_class": css,
        "summary": summary,
        "detail": detail,
        "supports": supports[:5],
        "cautions": cautions[:5] or ["规则未触发明显风险项。"],
    }


def _fund_verdict(
    bundle: Any, analysis: dict[str, Any], pool_item: dict[str, Any] | None, pool: list[dict[str, Any]]
) -> dict[str, Any]:
    scores = analysis.get("scores") or {}
    base = float(scores.get("total") or 0)
    supports: list[str] = []
    cautions: list[str] = []
    detail: dict[str, Any] = {"收益风险评分": round(base, 1)}

    annual = analysis.get("annual_return")
    vol = analysis.get("volatility")
    mdd = analysis.get("max_drawdown")
    sharpe = analysis.get("sharpe")

    if annual is not None and vol is not None:
        supports.append(f"样本期年化收益 {annual:.1f}%、年化波动 {vol:.1f}%、夏普 {sharpe or 0:.2f}。")
    if mdd is not None and mdd < -30:
        cautions.append(f"历史最大回撤 {mdd:.1f}%，需要能承受较深回撤。")
    if sharpe is not None and sharpe < 0.3:
        cautions.append(f"夏普比率 {sharpe:.2f} 偏低，单位风险的回报不划算。")

    if pool_item:
        r1y_pct = _percentile([f["r1y"] for f in pool if f.get("r1y") is not None], pool_item.get("r1y"))
        r3y_pct = _percentile([f["r3y"] for f in pool if f.get("r3y") is not None], pool_item.get("r3y"))
        quality_pct = _percentile([f["quality_score"] for f in pool], pool_item.get("quality_score"))
        detail["同类近1年分位"] = r1y_pct
        detail["同类近3年分位"] = r3y_pct
        detail["同类质量分位"] = quality_pct
        supports.append(
            f"近 1 年 {pool_item['r1y']:.1f}%、近 3 年 {pool_item['r3y']:.1f}%，"
            f"在 {len(pool)} 只同类样本中分别处于前 {max(round(100 - (r1y_pct or 50), 1), 0.1)}% / "
            f"{max(round(100 - (r3y_pct or 50), 1), 0.1)}%。"
        )
        if pool_item.get("years", 0) < 3:
            cautions.append(f"成立仅 {pool_item.get('years')} 年，历史业绩参考价值有限。")
        if pool_item.get("policy_boost"):
            supports.append(f"名称命中政策主题，加分 {pool_item['policy_boost']:.0f} 分。")
        rank_score = round(0.5 * (r1y_pct or 50) + 0.5 * (r3y_pct or 50), 1)
    else:
        cautions.append("该基金不在同类样本池内（多为货币 / 债券 / QDII 或新发基金），缺少分位对比。")
        rank_score = 50.0

    total = round(0.5 * base + 0.5 * rank_score, 1)
    if mdd is not None and mdd < -30:
        total = round(total - 5, 1)
    if sharpe is not None and sharpe < 0.3:
        total = round(total - 4, 1)

    label, css = _level(total)
    if label == "推荐关注":
        summary = "收益与风险匹配度较好，适合用定投方式长期参与。"
    elif label == "谨慎看好":
        summary = "业绩尚可但波动或回撤偏大，建议小额定投、控制单一基金占比。"
    elif label == "观望等待":
        summary = "风险收益比一般，建议先观察或选择同类中更稳健的产品。"
    else:
        summary = "当前性价比不占优，不建议新增投入。"

    return {
        "score": total,
        "level": label,
        "level_class": css,
        "summary": summary,
        "detail": detail,
        "supports": supports[:5],
        "cautions": cautions[:5] or ["规则未触发明显风险项。"],
    }


async def build_verdict(asset_type: str, code: str) -> dict[str, Any]:
    """对单个标的做买入评估。"""
    code = code.strip()
    datasets = FUND_DATASETS if asset_type == "fund" else STOCK_DATASETS
    bundle, cached_at = store.load_bundle(asset_type, code)
    from_cache = bundle is not None
    if bundle is not None and _is_demo(bundle):
        # 之前缓存过兜底数据：丢弃，重新按真实数据源采集
        bundle = None
        from_cache = False
    if bundle is None:
        bundle = await registry.collect(
            FetchContext(
                asset_type=asset_type,  # type: ignore[arg-type]
                code=code,
                periods=settings.DEFAULT_PERIODS,
                datasets=datasets,
            )
        )
        if _is_demo(bundle):
            # 买入评估不能用虚构数据给结论：直接拒绝，避免误导
            raise HTTPException(
                status_code=404,
                detail=(
                    f"未获取到 {asset_type == 'fund' and '基金' or '股票'} {code} 的真实数据"
                    "（代码可能不存在，或数据源暂时不可用），为避免误导，本次不给出买入评估。"
                ),
            )
        store.save_bundle(bundle)

    analysis = (
        analyzer.analyze_fund(bundle)
        if asset_type == "fund"
        else analyzer.analyze_stock(bundle)
    )

    try:
        picks = await _load_picks()
    except Exception as exc:  # noqa: BLE001
        logger.warning("榜单缓存不可用，评估将缺少同类分位：%s", exc)
        picks = {}

    pool = (picks.get("pool") or {}).get("funds" if asset_type == "fund" else "stocks") or []
    pool_item = _find(pool, code)

    if asset_type == "fund":
        verdict = _fund_verdict(bundle, analysis, pool_item, pool)
        entry = recommender._fund_entry(pool_item or {"nav_date": ""})
    else:
        verdict = _stock_verdict(bundle, analysis, pool_item, pool)
        entry = {"available": False, "summary": "未获取到日线数据，暂不给出技术面入场参考。"}
        tencent = TencentAdapter()
        try:
            kline = await tencent.fetch_kline(code, 250)
            if kline:
                entry = recommender._stock_entry({"code": code}, kline)
        except Exception as exc:  # noqa: BLE001
            logger.warning("评估取 K 线失败：%s", exc)
        finally:
            await tencent.close()

    market = picks.get("market") or {}
    theme_catalog = {
        theme["key"]: theme for theme in ((picks.get("policy") or {}).get("themes") or [])
    }

    # 基金自身名称常常命中不了政策主题：用前十大持仓股所属行业 / 主题来补全
    theme_keys: list[str] = list((pool_item or {}).get("themes", []))
    extra_keywords: list[str] = []
    holding_note = ""
    if asset_type == "fund":
        stock_pool = {item.get("code"): item for item in ((picks.get("pool") or {}).get("stocks") or [])}
        holding_industries: list[str] = []
        for holding in (bundle.fund_holdings or [])[:10]:
            if holding.name:
                extra_keywords.append(holding.name)
            stock_item = stock_pool.get(holding.code)
            if not stock_item:
                continue
            if stock_item.get("industry"):
                holding_industries.append(stock_item["industry"])
            theme_keys.extend(stock_item.get("themes") or [])
        extra_keywords.extend(holding_industries)
        if holding_industries:
            holding_note = "政策关联已结合前十大持仓股所属行业：" + "、".join(
                dict.fromkeys(holding_industries)
            )
    theme_keys = list(dict.fromkeys(theme_keys))
    extra_keywords = [word for word in dict.fromkeys(extra_keywords) if word]

    matched = [
        {
            "key": key,
            "name": theme_catalog.get(key, {}).get("name", key),
            "rationale": theme_catalog.get(key, {}).get("rationale", ""),
        }
        for key in theme_keys
    ]

    # ---- 先采集财经频道内容、机构研报与国家政策，再把结论与这些依据一起给出
    info = await research.gather(
        asset_type=asset_type,
        code=code,
        name=bundle.name or code,
        industry=(pool_item or {}).get("industry", ""),
        theme_keys=theme_keys,
        theme_map=picks.get("theme_map") or [],
        extra_keywords=extra_keywords,
    )
    if holding_note:
        info.setdefault("notes", []).append(holding_note)

    rating = info.get("rating") or {}
    sentiment = info.get("news_sentiment") or {}
    direction = info.get("policy_direction") or {}
    base_score = verdict["score"]

    # 只用「确实采到数据」的维度参与加权，缺失维度不拖累结论
    parts: list[tuple[str, float, float, bool]] = [
        ("财务与同类分位", 0.45, base_score, True),
        ("机构研报评级分", 0.20, rating.get("score", 50.0), rating.get("count", 0) > 0),
        ("财经资讯情绪分", 0.15, sentiment.get("score", 50.0), sentiment.get("count", 0) > 0),
        ("政策方向分", 0.20, direction.get("score", 50.0), direction.get("count", 0) > 0),
    ]
    weight_sum = sum(weight for _n, weight, _s, ok in parts if ok)
    final = round(
        sum(weight * score for _n, weight, score, ok in parts if ok) / (weight_sum or 1), 1
    )
    label, css = _level(final)
    verdict["base_score"] = base_score
    verdict["score"] = final
    verdict["level"] = label
    verdict["level_class"] = css
    verdict["detail"].update(
        {
            "机构研报评级分": rating.get("score", 50.0) if rating.get("count") else "无研报",
            "财经资讯情绪分": sentiment.get("score", 50.0),
            "政策方向分": direction.get("score", 50.0) if direction.get("count") else "无直接相关政策",
        }
    )
    verdict["weights"] = [
        {"name": name, "weight": round(weight / (weight_sum or 1) * 100), "score": score}
        for name, weight, score, ok in parts
        if ok
    ]
    verdict["summary"] = _summary_for(label, parts)

    if rating.get("count"):
        distribution = "、".join(f"{k} {v} 篇" for k, v in rating["distribution"].items())
        verdict["supports"].insert(
            0, f"近一年 {rating['count']} 篇机构研报：{distribution}，评级折算分 {rating['score']}。"
        )
    if sentiment.get("count"):
        verdict["supports"].append(
            f"采集到 {sentiment['count']} 条财经资讯，正向词 {sentiment['positive_hits']} 次、"
            f"负向词 {sentiment['negative_hits']} 次，情绪{sentiment['label']}。"
        )
    if direction.get("count"):
        verdict["supports"].append(
            f"关联到 {direction['count']} 条国家政策 / 财经新政，整体方向{direction['label']}。"
        )
    else:
        verdict["cautions"].append("未检索到与该标的直接相关的最新政策，需自行关注行业监管变化。")
    verdict["supports"] = verdict["supports"][:6]
    verdict["cautions"] = verdict["cautions"][:6]

    return {
        "asset_type": asset_type,
        "code": code,
        "name": bundle.name or code,
        "source_name": bundle.source_name,
        "from_cache": from_cache,
        "cached_at": cached_at,
        "report_date": (analysis.get("latest") or {}).get("report_date", "") if asset_type == "stock" else "",
        "verdict": verdict,
        "entry": entry,
        "market": market,
        "policy_themes": matched,
        "research": info,
        "analysis": analysis,
        "notes": bundle.notes,
        "disclaimer": recommender.DISCLAIMER,
    }

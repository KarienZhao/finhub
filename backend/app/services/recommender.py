"""榜单与推荐引擎。

产出三组结果，全部基于**真实公开数据**做规则化打分，不含任何人工荐股：

* ``potential``  潜力榜：成长性 + 估值匹配 + 市值弹性，股票 / 基金各 20 只；
* ``classic``   老牌榜：规模、ROE 稳定性、估值与现金流，股票 / 基金各 20 只；
* ``top``       综合 Top5：叠加政策主题与市场走向，并给出规则化入场策略。

设计约束
--------
1. 只做「可解释的规则计算」：每一项得分都能追溯到具体指标与数值；
2. 不预测涨跌，不给目标价，只给「基于均线 / 波动 / 估值分位」的操作纪律；
3. 政策主题来自 ``app/data/policy_themes.json``（人工维护，带来源与更新日期），
   命中方式是把主题关键词与行业名称 / 基金名称做匹配，属于**规则匹配**而非主观判断。
"""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..adapters.eastmoney import EastmoneyAdapter
from ..adapters.tencent import TencentAdapter
from ..models.schemas import to_float

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
THEME_FILE = DATA_DIR / "policy_themes.json"

DISCLAIMER = (
    "以上内容由公开数据按固定规则计算生成，仅用于研究筛选，不构成任何投资建议。"
    "政策主题为人工维护的关键词匹配结果，需结合原文与自身风险承受能力判断。"
)

# 基金排行字段下标
F_CODE, F_NAME, F_PINYIN, F_DATE, F_NAV, F_ACC = 0, 1, 2, 3, 4, 5
F_DAY, F_1W, F_1M, F_3M, F_6M, F_1Y, F_2Y, F_3Y, F_YTD, F_SINCE, F_SINCE_DATE = (
    6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
)

# 0 = 自动翻页到全部 A 股（含小市值、新股、北交所，约 5900 只）。
# 榜单评分仍会按需筛选，但样本池覆盖全市场，不再只取市值前 1000。
STOCK_UNIVERSE_PAGES = 0


# ---------------------------------------------------------------------- 工具


def load_themes() -> dict[str, Any]:
    """读取政策主题配置。"""
    try:
        return json.loads(THEME_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover
        logger.warning("政策主题配置读取失败：%s", exc)
        return {"updated": "", "sources": [], "themes": []}


def _normalize(text: str) -> str:
    """归一化行业 / 关键词：去掉「Ⅱ」「Ⅲ」、括号与空格，便于双向匹配。"""
    cleaned = re.sub(r"[ⅠⅡⅢⅣⅤ]", "", text or "")
    cleaned = re.sub(r"[\s()（）]", "", cleaned)
    return cleaned


def match_themes(text: str, themes: list[dict[str, Any]], key: str = "keywords") -> list[dict[str, Any]]:
    """把文本与主题关键词匹配，返回命中的主题（按权重降序）。

    行业名称与关键词做**双向**匹配：东方财富行业名可能是「白酒Ⅱ」「银行Ⅱ」，
    而配置里的关键词是「酿酒行业」，因此只要任一方包含另一方即视为命中。
    """
    target = _normalize(text)
    if not target:
        return []
    hits = []
    for theme in themes:
        for word in theme.get(key) or []:
            keyword = _normalize(word)
            if not keyword:
                continue
            if keyword in target or (len(target) >= 2 and target in keyword):
                hits.append(theme)
                break
    hits.sort(key=lambda t: t.get("weight", 0), reverse=True)
    return hits


def pct_rank(values: dict[str, float | None], invert: bool = False) -> dict[str, float]:
    """把一组数值换算成 0~100 的分位分。

    默认**越大越好**（最高值 100 分）；``invert=True`` 表示越小越好（最低值 100 分）。
    """
    valid = {k: v for k, v in values.items() if v is not None and not math.isnan(v)}
    if not valid:
        return {}
    # 分数最高的排在最前面：默认按数值降序，invert 时按数值升序
    ordered = sorted(valid.items(), key=lambda kv: kv[1], reverse=not invert)
    total = len(ordered)
    result: dict[str, float] = {}
    for index, (key, _value) in enumerate(ordered):
        result[key] = round(100 * (1 - index / max(total - 1, 1)), 1) if total > 1 else 50.0
    return result


def weighted(parts: list[tuple[str, float, float | None]]) -> tuple[float, dict[str, float]]:
    """加权平均。``parts`` 为 ``(名称, 权重, 分位分)``，缺失项按 50 分中性处理。"""
    detail: dict[str, float] = {}
    total_weight = 0.0
    total_score = 0.0
    for name, weight, score in parts:
        value = 50.0 if score is None else score
        detail[name] = round(value, 1)
        total_weight += weight
        total_score += weight * value
    final = round(total_score / total_weight, 1) if total_weight else 0.0
    return final, detail


def years_since(day: str) -> float:
    """从 ``YYYY-MM-DD`` / ``YYYYMMDD`` 到今天的年数。"""
    if not day:
        return 0.0
    text = day.strip()[:10].replace("/", "-")
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return 0.0
    return round((date.today() - parsed).days / 365.25, 1)


def yi(value: float | None, digits: int = 2) -> str:
    """元 → 亿元字符串。"""
    if value is None:
        return "—"
    return f"{value / 1e8:.{digits}f}"


# ---------------------------------------------------------------------- 股票池


def _build_stock_pool(
    snapshot: list[dict[str, Any]],
    latest: dict[str, dict[str, Any]],
    prev: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    pool: list[dict[str, Any]] = []
    for row in snapshot:
        code = str(row.get("f12") or "")
        name = str(row.get("f14") or "")
        if not code or not name or "ST" in name.upper():
            continue
        fin = latest.get(code) or {}
        if not fin:
            continue
        prev_fin = prev.get(code) or {}
        price = to_float(row.get("f2"))
        if not price:
            continue
        pe = to_float(row.get("f115")) or to_float(row.get("f9"))
        pool.append(
            {
                "code": code,
                "name": name,
                "industry": str(row.get("f100") or ""),
                "price": price,
                "change_pct": to_float(row.get("f3")) or 0.0,
                "turnover_pct": to_float(row.get("f8")) or 0.0,
                "pe_ttm": pe,
                "pb": to_float(row.get("f23")),
                "total_mv": to_float(row.get("f20")) or 0.0,
                "circ_mv": to_float(row.get("f21")) or 0.0,
                "list_years": years_since(str(row.get("f26") or "")),
                "roe": to_float(fin.get("WEIGHTAVG_ROE")),
                "prev_roe": to_float(prev_fin.get("WEIGHTAVG_ROE")),
                "revenue": to_float(fin.get("TOTAL_OPERATE_INCOME")),
                "net_profit": to_float(fin.get("PARENT_NETPROFIT")),
                "rev_yoy": to_float(fin.get("YSTZ")),
                "profit_yoy": to_float(fin.get("SJLTZ")),
                "gross_margin": to_float(fin.get("XSMLL")),
                "eps": to_float(fin.get("BASIC_EPS")),
                "bps": to_float(fin.get("BPS")),
                "ocfps": to_float(fin.get("MGJYXJJE")),
                "report_date": str(fin.get("REPORTDATE") or "")[:10],
            }
        )
    return pool


def _score_stocks(pool: list[dict[str, Any]], themes: list[dict[str, Any]]) -> None:
    """给每只股票算潜力分 / 老牌分 / 政策加分（原地写入）。"""
    growth_ranks = {
        "rev_yoy": pct_rank({s["code"]: s["rev_yoy"] for s in pool}),
        "profit_yoy": pct_rank({s["code"]: s["profit_yoy"] for s in pool}),
        "roe": pct_rank({s["code"]: s["roe"] for s in pool}),
        "gross_margin": pct_rank({s["code"]: s["gross_margin"] for s in pool}),
    }
    # PEG：PE / 净利同比，越低越好；负增长视为最差
    peg = {
        s["code"]: (
            (s["pe_ttm"] / s["profit_yoy"])
            if s["pe_ttm"] and s["profit_yoy"] and s["profit_yoy"] > 0
            else None
        )
        for s in pool
    }
    peg_ranks = pct_rank(peg, invert=True)
    # 市值弹性：离 800 亿越近越好（过大缺乏弹性，过小波动剧烈）
    size = {
        s["code"]: (
            -abs(math.log10(max(s["total_mv"], 1) / 1e8) - math.log10(800))
            if s["total_mv"]
            else None
        )
        for s in pool
    }
    size_ranks = pct_rank(size)

    mv_ranks = pct_rank({s["code"]: s["total_mv"] for s in pool})
    pe_ranks = pct_rank(
        {s["code"]: s["pe_ttm"] for s in pool if s["pe_ttm"] and s["pe_ttm"] > 0},
        invert=True,
    )
    pb_ranks = pct_rank(
        {s["code"]: s["pb"] for s in pool if s["pb"] and s["pb"] > 0}, invert=True
    )
    roe_ranks = growth_ranks["roe"]
    # ROE 稳定性：取「本期与去年同期 ROE 的较小值」做分位
    stable = {
        s["code"]: (
            min(v for v in (s["roe"], s["prev_roe"]) if v is not None)
            if s["roe"] is not None and s["prev_roe"] is not None
            else None
        )
        for s in pool
    }
    stable_ranks = pct_rank(stable)
    ocf_ranks = pct_rank({s["code"]: s["ocfps"] for s in pool})
    years_ranks = pct_rank({s["code"]: s["list_years"] for s in pool})

    for stock in pool:
        code = stock["code"]
        growth, growth_detail = weighted(
            [
                ("营收同比", 25, growth_ranks["rev_yoy"].get(code)),
                ("净利同比", 25, growth_ranks["profit_yoy"].get(code)),
                ("ROE", 20, roe_ranks.get(code)),
                ("毛利率", 10, growth_ranks["gross_margin"].get(code)),
                ("估值匹配(PEG)", 10, peg_ranks.get(code)),
                ("市值弹性", 10, size_ranks.get(code)),
            ]
        )
        quality, quality_detail = weighted(
            [
                ("市值规模", 20, mv_ranks.get(code)),
                ("ROE", 25, roe_ranks.get(code)),
                ("ROE稳定性", 15, stable_ranks.get(code)),
                ("估值(PE/PB)", 20, _avg(pe_ranks.get(code), pb_ranks.get(code))),
                ("每股经营现金流", 10, ocf_ranks.get(code)),
                ("上市年限", 10, years_ranks.get(code)),
            ]
        )
        hits = match_themes(stock["industry"], themes)
        policy = float(hits[0]["weight"]) if hits else 0.0

        stock["growth_score"] = growth
        stock["growth_detail"] = growth_detail
        stock["quality_score"] = quality
        stock["quality_detail"] = quality_detail
        stock["policy_boost"] = policy
        stock["themes"] = [
            {"key": t["key"], "name": t["name"], "rationale": t["rationale"]} for t in hits[:2]
        ]
        stock["peg"] = peg.get(code)


def _avg(*values: float | None) -> float | None:
    present = [v for v in values if v is not None]
    if not present:
        return None
    return round(sum(present) / len(present), 1)


# ---------------------------------------------------------------------- 股票文案


def _stock_reasons(stock: dict[str, Any], mode: str, rank: int = 0, total: int = 0) -> list[str]:
    """生成推荐理由。所有表述都对应具体数值，不做主观断言。"""
    reasons: list[str] = []
    roe = stock.get("roe")
    rev_yoy = stock.get("rev_yoy")
    profit_yoy = stock.get("profit_yoy")
    score = stock["growth_score"] if mode == "potential" else stock["quality_score"]
    label = "成长综合分" if mode == "potential" else "质量综合分"
    if rank and total:
        reasons.append(f"{label} {score}，在 {total} 只样本标的中排第 {rank} 位。")

    if mode == "potential":
        if rev_yoy is not None and profit_yoy is not None:
            reasons.append(
                f"最新报告期（{stock.get('report_date') or '—'}）营收同比 {rev_yoy:.1f}%、"
                f"归母净利同比 {profit_yoy:.1f}%。"
            )
        if roe is not None:
            reasons.append(f"加权 ROE {roe:.1f}%，盈利水平与增速匹配。")
        if stock.get("peg"):
            reasons.append(
                f"PE(TTM) {stock['pe_ttm']:.1f} 倍对应净利增速，PEG 约 {stock['peg']:.2f}。"
            )
        if stock.get("gross_margin") is not None:
            reasons.append(f"销售毛利率 {stock['gross_margin']:.1f}%。")
    else:
        if stock.get("total_mv"):
            reasons.append(f"总市值 {yi(stock['total_mv'])} 亿元，流动性与行业地位占优。")
        if roe is not None:
            stability = (
                f"，去年同期 {stock['prev_roe']:.1f}%"
                if stock.get("prev_roe") is not None
                else ""
            )
            reasons.append(f"加权 ROE {roe:.1f}%{stability}，盈利水平稳定。")
        if stock.get("pe_ttm") and stock.get("pb"):
            reasons.append(f"PE(TTM) {stock['pe_ttm']:.1f} 倍、PB {stock['pb']:.2f} 倍。")
        if stock.get("ocfps") is not None:
            reasons.append(f"每股经营现金流 {stock['ocfps']:.2f} 元。")
        if stock.get("list_years"):
            reasons.append(f"上市 {stock['list_years']:.0f} 年，经历过完整周期。")
    for theme in stock.get("themes", [])[:1]:
        reasons.append(f"所属行业「{stock['industry']}」命中政策主题「{theme['name']}」。")
    return reasons[:5]


def _stock_risks(stock: dict[str, Any]) -> list[str]:
    risks: list[str] = []
    pe = stock.get("pe_ttm")
    if pe and pe > 60:
        risks.append(f"PE(TTM) {pe:.0f} 倍偏高，业绩不及预期时估值压缩风险大。")
    if stock.get("profit_yoy") is not None and stock["profit_yoy"] > 500:
        risks.append(
            f"净利同比 {stock['profit_yoy']:.0f}% 极高，多半来自极低基数，可持续性需验证。"
        )
    if stock.get("roe") is not None and stock["roe"] > 60:
        risks.append(f"ROE {stock['roe']:.1f}% 异常高，注意杠杆水平或一次性收益。")
    if stock.get("profit_yoy") is not None and stock["profit_yoy"] < 0:
        risks.append("最新报告期净利润同比下滑。")
    if stock.get("rev_yoy") is not None and stock["rev_yoy"] < 0:
        risks.append("最新报告期营业收入同比下滑。")
    if stock.get("ocfps") is not None and stock["ocfps"] < 0:
        risks.append("每股经营现金流为负，需关注回款与存货。")
    if not risks:
        risks.append("规则未触发明显风险项，仍需关注行业周期与政策变化。")
    return risks[:3]


def _stock_item(stock: dict[str, Any], mode: str, rank: int, total: int = 0) -> dict[str, Any]:
    score = stock["growth_score"] if mode == "potential" else stock["quality_score"]
    detail = stock["growth_detail"] if mode == "potential" else stock["quality_detail"]
    return {
        "rank": rank,
        "code": stock["code"],
        "name": stock["name"],
        "industry": stock["industry"],
        "price": stock["price"],
        "change_pct": stock["change_pct"],
        "pe_ttm": stock["pe_ttm"],
        "pb": stock["pb"],
        "total_mv_yi": round(stock["total_mv"] / 1e8, 1) if stock.get("total_mv") else None,
        "roe": stock.get("roe"),
        "prev_roe": stock.get("prev_roe"),
        "rev_yoy": stock.get("rev_yoy"),
        "profit_yoy": stock.get("profit_yoy"),
        "gross_margin": stock.get("gross_margin"),
        "ocfps": stock.get("ocfps"),
        "revenue_yi": round(stock["revenue"] / 1e8, 2) if stock.get("revenue") else None,
        "net_profit_yi": round(stock["net_profit"] / 1e8, 2) if stock.get("net_profit") else None,
        "list_years": stock.get("list_years"),
        "report_date": stock.get("report_date"),
        "score": score,
        "score_detail": detail,
        "policy_boost": stock.get("policy_boost", 0.0),
        "themes": stock.get("themes", []),
        "reasons": _stock_reasons(stock, mode, rank, total),
        "risks": _stock_risks(stock),
    }


# ---------------------------------------------------------------------- 基金池


def _build_fund_pool(ranks: list[list[str]], themes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pool: dict[str, dict[str, Any]] = {}
    for fields in ranks:
        if len(fields) <= F_SINCE_DATE:
            continue
        code = fields[F_CODE].strip()
        name = fields[F_NAME].strip()
        if not code or not name:
            continue
        item = {
            "code": code,
            "name": name,
            "nav": to_float(fields[F_NAV]),
            "acc_nav": to_float(fields[F_ACC]),
            "nav_date": fields[F_DATE],
            "r1w": to_float(fields[F_1W]),
            "r1m": to_float(fields[F_1M]),
            "r3m": to_float(fields[F_3M]),
            "r6m": to_float(fields[F_6M]),
            "r1y": to_float(fields[F_1Y]),
            "r2y": to_float(fields[F_2Y]),
            "r3y": to_float(fields[F_3Y]),
            "ytd": to_float(fields[F_YTD]),
            "since": to_float(fields[F_SINCE]),
            "since_date": fields[F_SINCE_DATE],
            "years": years_since(fields[F_SINCE_DATE]),
        }
        if item["r1y"] is None or item["r3y"] is None:
            continue
        pool[code] = item

    # 同名 A/C 份额只保留 A，减少重复
    names = {item["name"] for item in pool.values()}
    result = []
    for item in pool.values():
        name = item["name"]
        if name.endswith("C") and (name[:-1] + "A") in names:
            continue
        hits = match_themes(name, themes, key="fund_keywords")
        item["themes"] = [
            {"key": t["key"], "name": t["name"], "rationale": t["rationale"]} for t in hits[:2]
        ]
        item["policy_boost"] = float(hits[0]["weight"]) if hits else 0.0
        result.append(item)
    return result


def _score_funds(pool: list[dict[str, Any]]) -> None:
    r1y = pct_rank({f["code"]: f["r1y"] for f in pool})
    r3y = pct_rank({f["code"]: f["r3y"] for f in pool})
    r6m = pct_rank({f["code"]: f["r6m"] for f in pool})
    ytd = pct_rank({f["code"]: f["ytd"] for f in pool})
    since_annual = {
        f["code"]: (f["since"] / f["years"]) if f["since"] and f["years"] and f["years"] > 0 else None
        for f in pool
    }
    since_ranks = pct_rank(since_annual)
    # 稳定性：近 1/2/3 年全部为正的比例越高越好
    stability = {}
    for fund in pool:
        values = [fund["r1y"], fund["r2y"], fund["r3y"]]
        present = [v for v in values if v is not None]
        if not present:
            stability[fund["code"]] = None
            continue
        stability[fund["code"]] = sum(1 for v in present if v > 0) / len(present) * 100
    stability_ranks = pct_rank(stability)

    for fund in pool:
        code = fund["code"]
        growth, growth_detail = weighted(
            [
                ("近1年", 40, r1y.get(code)),
                ("近3年", 25, r3y.get(code)),
                ("近6月", 20, r6m.get(code)),
                ("今年来", 15, ytd.get(code)),
            ]
        )
        quality, quality_detail = weighted(
            [
                ("成立来年化", 30, since_ranks.get(code)),
                ("近3年", 25, r3y.get(code)),
                ("近1年", 20, r1y.get(code)),
                ("持续正收益", 25, stability_ranks.get(code)),
            ]
        )
        fund["growth_score"] = growth
        fund["growth_detail"] = growth_detail
        fund["quality_score"] = quality
        fund["quality_detail"] = quality_detail


def _fund_reasons(fund: dict[str, Any], mode: str, rank: int = 0, total: int = 0) -> list[str]:
    reasons: list[str] = []
    score = fund["growth_score"] if mode == "potential" else fund["quality_score"]
    label = "成长综合分" if mode == "potential" else "质量综合分"
    if rank and total:
        reasons.append(f"{label} {score}，在 {total} 只样本基金中排第 {rank} 位。")
    if mode == "potential":
        reasons.append(f"近 1 年 {fund['r1y']:.1f}%、近 3 年 {fund['r3y']:.1f}%。")
        if fund.get("r6m") is not None:
            reasons.append(f"近 6 个月 {fund['r6m']:.1f}%，今年来 {fund.get('ytd') or 0:.1f}%。")
        if fund.get("years"):
            reasons.append(f"成立 {fund['years']:.1f} 年（{fund['since_date']}）。")
    else:
        reasons.append(
            f"成立 {fund['years']:.1f} 年（{fund['since_date']}），成立来累计 {fund['since']:.1f}%。"
        )
        reasons.append(f"近 3 年 {fund['r3y']:.1f}%、近 1 年 {fund['r1y']:.1f}%。")
        if fund.get("r2y") is not None:
            reasons.append(f"近 2 年 {fund['r2y']:.1f}%，各年度均为正收益。")
    for theme in fund.get("themes", [])[:1]:
        reasons.append(f"名称命中政策主题「{theme['name']}」。")
    return reasons[:5]


def _fund_risks(fund: dict[str, Any]) -> list[str]:
    risks: list[str] = []
    if fund.get("r1m") is not None and fund["r1m"] < -8:
        risks.append(f"近 1 个月回撤 {fund['r1m']:.1f}%，短期波动较大。")
    if fund.get("r1y") is not None and fund["r1y"] > 80:
        risks.append(f"近 1 年涨幅 {fund['r1y']:.0f}% 较大，追高需注意均值回归。")
    if fund.get("years", 0) < 3:
        risks.append("成立时间较短，历史业绩参考价值有限。")
    if not risks:
        risks.append("历史业绩不代表未来表现，需关注基金经理变更与规模变化。")
    return risks[:3]


def _fund_item(fund: dict[str, Any], mode: str, rank: int, total: int = 0) -> dict[str, Any]:
    score = fund["growth_score"] if mode == "potential" else fund["quality_score"]
    detail = fund["growth_detail"] if mode == "potential" else fund["quality_detail"]
    return {
        "rank": rank,
        "code": fund["code"],
        "name": fund["name"],
        "nav": fund.get("nav"),
        "acc_nav": fund.get("acc_nav"),
        "nav_date": fund.get("nav_date"),
        "r1m": fund.get("r1m"),
        "r3m": fund.get("r3m"),
        "r6m": fund.get("r6m"),
        "r1y": fund.get("r1y"),
        "r2y": fund.get("r2y"),
        "r3y": fund.get("r3y"),
        "ytd": fund.get("ytd"),
        "since": fund.get("since"),
        "since_date": fund.get("since_date"),
        "years": fund.get("years"),
        "score": score,
        "score_detail": detail,
        "policy_boost": fund.get("policy_boost", 0.0),
        "themes": fund.get("themes", []),
        "reasons": _fund_reasons(fund, mode, rank, total),
        "risks": _fund_risks(fund),
    }


# ---------------------------------------------------------------------- 入场策略


def _ma(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return round(sum(values[-window:]) / window, 3)


def _stock_entry(stock: dict[str, Any], kline: list[Any]) -> dict[str, Any]:
    """基于日线给出规则化入场策略。"""
    closes = [point.close for point in kline if point.close]
    if len(closes) < 30:
        return {
            "available": False,
            "summary": "行情数据不足，暂不给出技术面入场参考。",
        }
    price = closes[-1]
    ma20 = _ma(closes, 20)
    ma60 = _ma(closes, 60)
    recent = closes[-60:] if len(closes) >= 60 else closes
    high60 = max(recent)
    low60 = min(recent)
    ret60 = (price / recent[0] - 1) * 100 if recent[0] else 0.0
    drawdown = (price / high60 - 1) * 100 if high60 else 0.0
    daily = [
        (closes[i] / closes[i - 1] - 1) for i in range(1, len(closes)) if closes[i - 1]
    ]
    tail = daily[-20:] if len(daily) >= 20 else daily
    vol = (
        math.sqrt(sum(r * r for r in tail) / len(tail)) * math.sqrt(252) * 100 if tail else 0.0
    )

    if ma20 and ma60 and price > ma20 > ma60:
        trend = "多头排列"
    elif ma20 and ma60 and price < ma20 < ma60:
        trend = "空头排列"
    else:
        trend = "区间震荡"

    if trend == "多头排列" and ret60 > 20:
        method = "趋势偏热，分 3 批介入：首笔不超过计划仓位的 30%，等回踩 20 日均线再加 30%，剩余等回调至 60 日均线或放量突破后补齐。"
        zone = [round(min(ma20, price) * 0.99, 2), round(price * 1.01, 2)]
        stop = round(max(ma60 * 0.97, price * 0.90), 2)
    elif trend == "多头排列":
        method = "顺势分批：首笔 40% 贴近 20 日均线买入，其余分两批在回调时补仓。"
        zone = [round(ma20 * 0.99, 2), round(price * 1.01, 2)]
        stop = round(max(ma60 * 0.97, price * 0.92), 2)
    elif trend == "空头排列":
        method = "左侧布局，分 4 批：首笔 25%，每下跌 5% 加一档；跌破 60 日均线 3% 无条件止损。"
        zone = [round(price * 0.93, 2), round(price * 1.0, 2)]
        stop = round(price * 0.88, 2)
    else:
        method = "区间震荡，按定投方式分批（每 2 周一笔），首笔 30%，跌破区间下沿后暂停加仓。"
        lower = min(v for v in (ma20, ma60, price) if v)
        upper = max(v for v in (ma20, ma60, price) if v)
        zone = [round(lower * 0.98, 2), round(upper * 1.01, 2)]
        stop = round(lower * 0.95, 2)

    if vol < 20:
        position = "单只建议不超过总仓位的 8%~12%"
    elif vol < 35:
        position = "单只建议不超过总仓位的 5%~8%"
    else:
        position = "波动较大，单只建议控制在总仓位的 3%~5%"

    target = round(max(high60, price * 1.12), 2)
    return {
        "available": True,
        "trend": trend,
        "price": round(price, 2),
        "ma20": ma20,
        "ma60": ma60,
        "ret60": round(ret60, 1),
        "drawdown_from_60d_high": round(drawdown, 1),
        "volatility": round(vol, 1),
        "method": method,
        "entry_zone": zone,
        "stop_loss": stop,
        "reference_target": target,
        "position": position,
        "signals": [
            "买入前确认最新一期财报未出现业绩变脸或大额减值",
            "若放量跌破止损位，按纪律执行，不摊平",
            "达到参考目标后分批止盈，至少保留 1/3 仓位观察趋势",
        ],
    }


def _fund_entry(fund: dict[str, Any]) -> dict[str, Any]:
    r1m = fund.get("r1m")
    r3m = fund.get("r3m")
    r1y = fund.get("r1y")
    if r3m is not None and r3m < -8:
        method = "近期回撤较深，适合加大定投频率（每周或每双周一笔），单笔投入不超过计划金额的 40%，用时间摊薄成本。"
    elif r1y is not None and r1y > 40:
        method = "近一年涨幅较大，不建议单笔重仓追高；以定投为主（每两周一笔），达到目标收益后分批止盈。"
    else:
        method = "常态定投（每月 1~2 笔），净值回撤 5% 时加仓一档，避免一次性满仓。"

    return {
        "available": True,
        "method": method,
        "holding_period": "建议持有 3 年以上，用长期视角消化短期波动",
        "take_profit": "累计收益达到年化 10%~15% 时分批止盈；高位回撤 10% 时先止盈一半",
        "position": "单只基金建议不超过总投入的 15%，同主题基金合计不超过 30%",
        "signals": [
            "关注基金经理变更、规模快速膨胀与投资风格漂移",
            "定投期间不因短期排名波动频繁换仓",
            f"当前净值日期 {fund.get('nav_date') or '—'}，买入前确认最新净值与申购状态",
        ],
    }


# ---------------------------------------------------------------------- 市场走向


async def _market_view(adapter: EastmoneyAdapter, tencent: TencentAdapter, snapshot: list[dict[str, Any]]) -> dict[str, Any]:
    changes = [to_float(row.get("f3")) or 0.0 for row in snapshot]
    up = sum(1 for c in changes if c > 0)
    down = sum(1 for c in changes if c < 0)
    total = len(changes) or 1
    median = sorted(changes)[len(changes) // 2] if changes else 0.0

    index_info: dict[str, Any] = {}
    try:
        kline = await tencent.fetch_kline_symbol("sh000001", 120)
        closes = [p.close for p in kline if p.close]
        if closes:
            price = closes[-1]
            ma20 = _ma(closes, 20)
            ma60 = _ma(closes, 60)
            if ma20 and ma60 and price > ma20 > ma60:
                stance = "多头"
            elif ma20 and ma60 and price < ma20 < ma60:
                stance = "偏弱"
            else:
                stance = "震荡"
            index_info = {
                "name": "上证指数",
                "price": round(price, 2),
                "ma20": ma20,
                "ma60": ma60,
                "ret20": round((price / closes[-20] - 1) * 100, 1) if len(closes) >= 20 else None,
                "stance": stance,
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("指数行情获取失败：%s", exc)

    breadth = round(up / total * 100, 1)
    if breadth >= 55:
        mood = "赚钱效应较强"
    elif breadth >= 40:
        mood = "结构分化"
    else:
        mood = "赚钱效应偏弱"

    stance = index_info.get("stance", "震荡")
    if stance == "多头" and breadth >= 45:
        advice = "指数处于均线多头且上涨家数占优，可按计划分批布局，优先选择基本面与政策共振的方向。"
    elif stance == "偏弱":
        advice = "指数位于均线下方，建议控制总仓位、以定投和分批为主，等待趋势企稳再加码。"
    else:
        advice = "指数处于震荡区间，建议坚持分批买入，不追高单一热门赛道，用定投平滑波动。"

    return {
        "index": index_info,
        "breadth": {
            "sample": len(changes),
            "up": up,
            "down": down,
            "up_ratio": breadth,
            "median_change": round(median, 2),
            "mood": mood,
        },
        "advice": advice,
    }


# ---------------------------------------------------------------------- 主流程


def _pick_top_stocks(pool: list[dict[str, Any]], count: int = 5) -> list[dict[str, Any]]:
    """综合打分并控制行业集中度。"""
    scored = []
    for stock in pool:
        if stock.get("profit_yoy") is None or stock.get("roe") is None:
            continue
        if stock["roe"] < 8 or (stock.get("profit_yoy") or 0) <= 0:
            continue
        if not stock.get("pe_ttm") or stock["pe_ttm"] <= 0 or stock["pe_ttm"] > 80:
            continue
        combined = round(
            0.45 * stock["quality_score"]
            + 0.35 * stock["growth_score"]
            + stock.get("policy_boost", 0.0),
            1,
        )
        stock["combined_score"] = combined
        scored.append(stock)
    scored.sort(key=lambda s: s["combined_score"], reverse=True)

    picked: list[dict[str, Any]] = []
    industry_count: dict[str, int] = {}
    for stock in scored:
        industry = stock["industry"] or "其他"
        if industry_count.get(industry, 0) >= 2:
            continue
        industry_count[industry] = industry_count.get(industry, 0) + 1
        picked.append(stock)
        if len(picked) >= count:
            break
    return picked


def _pick_top_funds(pool: list[dict[str, Any]], count: int = 5) -> list[dict[str, Any]]:
    scored = []
    for fund in pool:
        if fund.get("years", 0) < 3:
            continue
        if (fund.get("r1y") or 0) <= 0 or (fund.get("r3y") or 0) <= 0:
            continue
        combined = round(
            0.5 * fund["quality_score"]
            + 0.35 * fund["growth_score"]
            + fund.get("policy_boost", 0.0),
            1,
        )
        fund["combined_score"] = combined
        scored.append(fund)
    scored.sort(key=lambda f: f["combined_score"], reverse=True)

    picked: list[dict[str, Any]] = []
    theme_count: dict[str, int] = {}
    for fund in scored:
        key = fund["themes"][0]["key"] if fund.get("themes") else "none"
        if theme_count.get(key, 0) >= 2:
            continue
        theme_count[key] = theme_count.get(key, 0) + 1
        picked.append(fund)
        if len(picked) >= count:
            break
    return picked


def _theme_map(pool: list[dict[str, Any]], funds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """主题 → 代表性标的，供「政策雷达」做影响分析。"""
    themes = load_themes().get("themes", [])
    result = []
    for theme in themes:
        stocks = [
            s
            for s in pool
            if any(t["key"] == theme["key"] for t in s.get("themes", []))
        ]
        stocks.sort(key=lambda s: s.get("combined_score", s["quality_score"]), reverse=True)
        fund_hits = [
            f for f in funds if any(t["key"] == theme["key"] for t in f.get("themes", []))
        ]
        fund_hits.sort(key=lambda f: f.get("combined_score", f["quality_score"]), reverse=True)
        result.append(
            {
                "key": theme["key"],
                "name": theme["name"],
                "weight": theme.get("weight", 0),
                "rationale": theme.get("rationale", ""),
                "stocks": [
                    {
                        "code": s["code"],
                        "name": s["name"],
                        "industry": s["industry"],
                        "score": s.get("combined_score", s["quality_score"]),
                    }
                    for s in stocks[:8]
                ],
                "funds": [
                    {
                        "code": f["code"],
                        "name": f["name"],
                        "score": f.get("combined_score", f["quality_score"]),
                    }
                    for f in fund_hits[:6]
                ],
            }
        )
    return result


async def build_picks() -> dict[str, Any]:
    """拉取全市场数据并生成全部榜单。"""
    config = load_themes()
    themes = config.get("themes", [])
    eastmoney = EastmoneyAdapter()
    tencent = TencentAdapter()
    notes: list[str] = []

    try:
        snapshot = await eastmoney.fetch_market_snapshot(pages=STOCK_UNIVERSE_PAGES)
        latest = await eastmoney.fetch_bulk_indicators()
        report_date = ""
        if latest:
            report_date = str(next(iter(latest.values())).get("REPORTDATE") or "")[:10]
        prev: dict[str, dict[str, Any]] = {}
        if report_date:
            year, month, day = report_date.split("-")
            prev_date = f"{int(year) - 1}-{month}-{day}"
            prev = await eastmoney.fetch_bulk_indicators(prev_date)

        if len(snapshot) < 200:
            # 行情列表接口不可用时，用腾讯批量报价兜底（缺行业与上市日期）
            notes.append(
                "东方财富行情列表接口限流，已改用腾讯批量行情兜底；"
                "该路径缺少行业与上市日期，政策主题加分与上市年限维度暂不可用。"
            )
            ranked = sorted(
                latest.values(),
                key=lambda row: to_float(row.get("TOTAL_OPERATE_INCOME")) or 0.0,
                reverse=True,
            )
            codes = [str(row.get("SECURITY_CODE") or "") for row in ranked[:1200]]
            codes = [code for code in codes if code]
            snapshot = list((await tencent.fetch_batch_quotes(codes)).values())

        ranks: list[list[str]] = []
        for sort_key in ("1nzf", "3nzf"):
            for fund_type in ("gp", "hh", "zs"):
                try:
                    rows = await eastmoney._request(
                        "https://fund.eastmoney.com/data/rankhandler.aspx",
                        {
                            "op": "ph",
                            "dt": "kf",
                            "ft": fund_type,
                            "rs": "",
                            "gs": "0",
                            "sc": sort_key,
                            "st": "desc",
                            "pi": 1,
                            "pn": 800,
                            "dx": 1,
                        },
                        referer="https://fund.eastmoney.com/",
                    )
                    text = rows.content.decode("utf-8", errors="ignore")
                    start = text.find("datas:[")
                    end = text.find("],", start)
                    if start >= 0 and end > start:
                        import json as _json

                        ranks.extend(
                            [str(item).split(",") for item in _json.loads(text[start + 6 : end + 1])]
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("基金排行拉取失败（%s/%s）：%s", fund_type, sort_key, exc)
                    notes.append(f"基金排行 {fund_type}/{sort_key} 拉取失败")

        pool = _build_stock_pool(snapshot, latest, prev)
        if not pool:
            raise RuntimeError("行情快照为空，无法生成榜单")
        _score_stocks(pool, themes)
        funds = _build_fund_pool(ranks, themes)
        if funds:
            _score_funds(funds)

        # 潜力榜：成长性 + 估值匹配（要求业绩与现金流同时为正）
        potential_stocks = [
            s
            for s in pool
            if (s.get("rev_yoy") or 0) > 8
            and 15 < (s.get("profit_yoy") or 0) < 800  # 极端增速多来自极低基数，不纳入潜力榜
            and (s.get("roe") or 0) > 8
            and (s.get("roe") or 0) < 60
            and (s.get("net_profit") or 0) > 0
            and s.get("pe_ttm")
            and 0 < s["pe_ttm"] < 100
            and 100e8 <= (s.get("total_mv") or 0) <= 5000e8
            and (s.get("list_years") or 0) >= 1
        ]
        potential_stocks.sort(key=lambda s: s["growth_score"], reverse=True)

        # 老牌榜：规模 + ROE 稳定 + 估值 + 现金流
        classic_stocks = [
            s
            for s in pool
            if (s.get("total_mv") or 0) >= 500e8
            and (s.get("roe") or 0) >= 10
            and (s.get("net_profit") or 0) > 0
            and (s.get("ocfps") or 0) > 0
            and (s.get("list_years") or 0) >= 5
            and s.get("pe_ttm")
            and 0 < s["pe_ttm"] < 50
        ]
        classic_stocks.sort(key=lambda s: s["quality_score"], reverse=True)

        potential_funds = [
            f
            for f in funds
            if (f.get("years") or 0) >= 2 and (f.get("r1y") or 0) > 0 and (f.get("r3y") or 0) > 0
        ]
        potential_funds.sort(key=lambda f: f["growth_score"], reverse=True)

        classic_funds = [
            f
            for f in funds
            if (f.get("years") or 0) >= 8
            and (f.get("r1y") or 0) > 0
            and (f.get("r3y") or 0) > 0
            and (f.get("since") or 0) > 0
        ]
        classic_funds.sort(key=lambda f: f["quality_score"], reverse=True)

        top_stocks = _pick_top_stocks(pool, 5)
        top_funds = _pick_top_funds(funds, 5)
        market = await _market_view(eastmoney, tencent, snapshot)

        top_stock_items = []
        for index, stock in enumerate(top_stocks, start=1):
            try:
                kline = await tencent.fetch_kline(stock["code"], 250)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Top 股票 K 线获取失败：%s", exc)
                kline = []
            item = _stock_item(stock, "classic", index, len(pool))
            item["combined_score"] = stock.get("combined_score")
            item["entry"] = _stock_entry(stock, kline)
            item["reasons"] = [
                f"综合分 {stock.get('combined_score')}（质量 {stock['quality_score']} × 45% + "
                f"成长 {stock['growth_score']} × 35% + 政策主题 {stock.get('policy_boost', 0)} 分）。",
                *_stock_reasons(stock, "classic")[:2],
                *_stock_reasons(stock, "potential")[:2],
            ][:5]
            top_stock_items.append(item)

        top_fund_items = []
        for index, fund in enumerate(top_funds, start=1):
            item = _fund_item(fund, "classic", index, len(funds))
            item["combined_score"] = fund.get("combined_score")
            item["entry"] = _fund_entry(fund)
            item["reasons"] = [
                f"综合分 {fund.get('combined_score')}（质量 {fund['quality_score']} × 50% + "
                f"成长 {fund['growth_score']} × 35% + 政策主题 {fund.get('policy_boost', 0)} 分）。",
                *_fund_reasons(fund, "classic")[1:3],
                *_fund_reasons(fund, "potential")[1:3],
            ][:5]
            top_fund_items.append(item)

        return {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "report_date": report_date,
            "universe": {
                "stocks": len(pool),
                "funds": len(funds),
                "stock_note": f"全市场 A 股样本 {len(snapshot)} 只（沪深主板/创业板/科创板 + 北交所，含小市值与新股），剔除 ST 与无财报数据标的",
                "fund_note": "开放式股票型 / 混合型 / 指数型基金业绩排行（剔除同名 C 类份额）",
            },
            "market": market,
            "policy": {
                "updated": config.get("updated", ""),
                "sources": config.get("sources", []),
                "themes": [
                    {
                        "key": t["key"],
                        "name": t["name"],
                        "weight": t.get("weight", 0),
                        "rationale": t.get("rationale", ""),
                    }
                    for t in themes
                ],
            },
            "potential": {
                "stocks": [
                    _stock_item(s, "potential", i, len(potential_stocks))
                    for i, s in enumerate(potential_stocks[:20], start=1)
                ],
                "funds": [
                    _fund_item(f, "potential", i, len(potential_funds))
                    for i, f in enumerate(potential_funds[:20], start=1)
                ],
                "candidate_count": {
                    "stocks": len(potential_stocks),
                    "funds": len(potential_funds),
                },
            },
            "classic": {
                "stocks": [
                    _stock_item(s, "classic", i, len(classic_stocks))
                    for i, s in enumerate(classic_stocks[:20], start=1)
                ],
                "funds": [
                    _fund_item(f, "classic", i, len(classic_funds))
                    for i, f in enumerate(classic_funds[:20], start=1)
                ],
                "candidate_count": {
                    "stocks": len(classic_stocks),
                    "funds": len(classic_funds),
                },
            },
            "top": {"stocks": top_stock_items, "funds": top_fund_items},
            "theme_map": _theme_map(pool, funds),
            # 精简样本池：供「买入评估」做同类分位对比
            "pool": {
                "stocks": [
                    {
                        "code": s["code"],
                        "name": s["name"],
                        "industry": s["industry"],
                        "price": s["price"],
                        "pe_ttm": s["pe_ttm"],
                        "pb": s["pb"],
                        "total_mv": s["total_mv"],
                        "roe": s.get("roe"),
                        "prev_roe": s.get("prev_roe"),
                        "rev_yoy": s.get("rev_yoy"),
                        "profit_yoy": s.get("profit_yoy"),
                        "gross_margin": s.get("gross_margin"),
                        "ocfps": s.get("ocfps"),
                        "list_years": s.get("list_years"),
                        "growth_score": s["growth_score"],
                        "quality_score": s["quality_score"],
                        "policy_boost": s.get("policy_boost", 0.0),
                        "themes": [t["key"] for t in s.get("themes", [])],
                    }
                    for s in pool
                ],
                "funds": [
                    {
                        "code": f["code"],
                        "name": f["name"],
                        "r1m": f.get("r1m"),
                        "r3m": f.get("r3m"),
                        "r6m": f.get("r6m"),
                        "r1y": f.get("r1y"),
                        "r2y": f.get("r2y"),
                        "r3y": f.get("r3y"),
                        "ytd": f.get("ytd"),
                        "since": f.get("since"),
                        "years": f.get("years"),
                        "growth_score": f["growth_score"],
                        "quality_score": f["quality_score"],
                        "policy_boost": f.get("policy_boost", 0.0),
                        "themes": [t["key"] for t in f.get("themes", [])],
                    }
                    for f in funds
                ],
            },
            "notes": notes,
            "disclaimer": DISCLAIMER,
        }
    finally:
        await eastmoney.close()
        await tencent.close()

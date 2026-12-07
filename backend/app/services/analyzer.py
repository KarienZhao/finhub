"""分析引擎。

把归一化后的财务数据变成可读的结论：

* **财务比率**：盈利、成长、偿债、营运、现金流五个维度；
* **杜邦分析**：ROE = 净利率 × 总资产周转率 × 权益乘数；
* **五维评分**：每个维度 0-100，加权得出综合分与评级；
* **风险提示**：按规则命中，如净现比过低、资产负债率过高、营收连续下滑；
* **基金分析**：阶段收益、年化波动、最大回撤、夏普比率、持仓集中度。

本模块只做纯计算，不访问网络也不写库，方便单元测试。
"""
from __future__ import annotations

import math
from typing import Any

from ..models.schemas import DatasetBundle, IndicatorRow, StatementRow

RISK_FREE_RATE = 0.02  # 无风险利率假设，用于夏普比率

# 三大报表里用到的原始科目
BALANCE_KEYS = (
    "TOTAL_ASSETS",
    "TOTAL_LIABILITIES",
    "TOTAL_EQUITY",
    "MONETARYFUNDS",
    "ACCOUNTS_RECE",
    "INVENTORY",
    "ACCOUNTS_PAYABLE",
    "CURRENT_RATIO",
    "DEBT_ASSET_RATIO",
)
INCOME_KEYS = (
    "TOTAL_OPERATE_INCOME",
    "OPERATE_COST",
    "PARENT_NETPROFIT",
    "DEDUCT_PARENT_NETPROFIT",
    "SALE_EXPENSE",
    "MANAGE_EXPENSE",
    "FINANCE_EXPENSE",
)
CASHFLOW_KEYS = (
    "NETCASH_OPERATE",
    "NETCASH_INVEST",
    "NETCASH_FINANCE",
    "CONSTRUCT_LONG_ASSET",
    "SALES_SERVICES",
)


# ---------------------------------------------------------------------- 工具


def _get(row: StatementRow | None, key: str) -> float | None:
    if row is None:
        return None
    value = row.items.get(key)
    return value if isinstance(value, (int, float)) else None


def _safe_div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    try:
        return numerator / denominator
    except ZeroDivisionError:
        return None


def _round(value: float | None, digits: int = 2) -> float | None:
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    return round(value, digits)


def _index_by_date(rows: list[StatementRow]) -> dict[str, StatementRow]:
    return {row.report_date: row for row in rows if row.report_date}


def _pick_periods(bundle: DatasetBundle, prefer_annual: bool = True) -> list[str]:
    """选出用于分析的报告期（优先年报）。"""
    dates = {row.report_date for row in bundle.income if row.report_date}
    dates |= {row.report_date for row in bundle.balance if row.report_date}
    dates |= {row.report_date for row in bundle.cashflow if row.report_date}
    ordered = sorted(dates, reverse=True)
    if prefer_annual:
        annual = [d for d in ordered if d[5:10] == "12-31"]
        if len(annual) >= 2:
            return annual
    return ordered


def _indicator_by_date(rows: list[IndicatorRow]) -> dict[str, IndicatorRow]:
    return {row.report_date: row for row in rows if row.report_date}


# ---------------------------------------------------------------------- 股票


def analyze_stock(bundle: DatasetBundle) -> dict[str, Any]:
    """对一只股票做完整财务分析。"""
    periods = _pick_periods(bundle)
    income_map = _index_by_date(bundle.income)
    balance_map = _index_by_date(bundle.balance)
    cash_map = _index_by_date(bundle.cashflow)
    indicator_map = _indicator_by_date(bundle.indicators)

    series: list[dict[str, Any]] = []
    for index, date in enumerate(periods):
        income = income_map.get(date)
        balance = balance_map.get(date)
        cash = cash_map.get(date)
        indicator = indicator_map.get(date)

        # 取上一期（更早）用于计算平均值类指标
        prev_date = periods[index + 1] if index + 1 < len(periods) else None
        prev_balance = balance_map.get(prev_date) if prev_date else None
        prev_income = income_map.get(prev_date) if prev_date else None

        revenue = _get(income, "TOTAL_OPERATE_INCOME")
        cost = _get(income, "OPERATE_COST")
        net_profit = _get(income, "PARENT_NETPROFIT")
        deduct_profit = _get(income, "DEDUCT_PARENT_NETPROFIT")
        assets = _get(balance, "TOTAL_ASSETS")
        liabilities = _get(balance, "TOTAL_LIABILITIES")
        equity = _get(balance, "TOTAL_EQUITY")
        inventory = _get(balance, "INVENTORY")
        receivable = _get(balance, "ACCOUNTS_RECE")
        ocf = _get(cash, "NETCASH_OPERATE")
        capex = _get(cash, "CONSTRUCT_LONG_ASSET")
        sales_cash = _get(cash, "SALES_SERVICES")

        avg_assets = _avg(assets, _get(prev_balance, "TOTAL_ASSETS"))
        avg_equity = _avg(equity, _get(prev_balance, "TOTAL_EQUITY"))
        avg_inventory = _avg(inventory, _get(prev_balance, "INVENTORY"))
        avg_receivable = _avg(receivable, _get(prev_balance, "ACCOUNTS_RECE"))

        gross_margin = _safe_div(None if revenue is None or cost is None else revenue - cost, revenue)
        net_margin = _safe_div(net_profit, revenue)
        roe = (
            indicator.roe
            if indicator and indicator.roe is not None
            else _safe_div(net_profit, avg_equity)
        )
        roa = _safe_div(net_profit, avg_assets)
        asset_turnover = _safe_div(revenue, avg_assets)
        equity_multiplier = _safe_div(assets, equity)
        debt_ratio = (
            _get(balance, "DEBT_ASSET_RATIO")
            or _safe_div(liabilities, assets)
        )
        if debt_ratio is not None and debt_ratio <= 1:
            debt_ratio = debt_ratio * 100
        current_ratio = _get(balance, "CURRENT_RATIO")
        fcf = None if ocf is None or capex is None else ocf - capex
        ocf_to_profit = _safe_div(ocf, net_profit)
        cash_to_revenue = _safe_div(sales_cash, revenue)
        inventory_days = _safe_div(None if avg_inventory is None else avg_inventory * 365, cost)
        receivable_days = _safe_div(
            None if avg_receivable is None else avg_receivable * 365, revenue
        )
        expense_ratio = _safe_div(
            _sum(
                _get(income, "SALE_EXPENSE"),
                _get(income, "MANAGE_EXPENSE"),
                _get(income, "FINANCE_EXPENSE"),
            ),
            revenue,
        )

        prev_revenue = _get(prev_income, "TOTAL_OPERATE_INCOME")
        prev_profit = _get(prev_income, "PARENT_NETPROFIT")
        revenue_yoy = (
            indicator.revenue_yoy
            if indicator and indicator.revenue_yoy is not None
            else _pct_change(revenue, prev_revenue)
        )
        profit_yoy = (
            indicator.profit_yoy
            if indicator and indicator.profit_yoy is not None
            else _pct_change(net_profit, prev_profit)
        )

        series.append(
            {
                "report_date": date,
                "period_label": _label_of(date, bundle),
                "is_annual": date[5:10] == "12-31",
                "revenue": _round(revenue, 0),
                "net_profit": _round(net_profit, 0),
                "deduct_net_profit": _round(deduct_profit, 0),
                "gross_margin": _round(_pct(gross_margin)),
                "net_margin": _round(_pct(net_margin)),
                "roe": _round(roe),
                "roa": _round(_pct(roa)),
                "asset_turnover": _round(asset_turnover),
                "equity_multiplier": _round(equity_multiplier),
                "debt_ratio": _round(debt_ratio),
                "current_ratio": _round(current_ratio),
                "ocf": _round(ocf, 0),
                "fcf": _round(fcf, 0),
                "ocf_to_profit": _round(ocf_to_profit),
                "cash_to_revenue": _round(cash_to_revenue),
                "inventory_days": _round(inventory_days, 1),
                "receivable_days": _round(receivable_days, 1),
                "expense_ratio": _round(_pct(expense_ratio)),
                "revenue_yoy": _round(revenue_yoy),
                "profit_yoy": _round(profit_yoy),
                "eps": indicator.eps if indicator else None,
                "bps": indicator.bps if indicator else None,
                "dividend": indicator.dividend if indicator else "",
            }
        )

    latest = series[0] if series else {}
    oldest = series[-1] if len(series) > 1 else {}
    annual_series = [row for row in series if row["is_annual"]]

    growth = _growth_summary(annual_series or series)
    dupont = _dupont(latest)
    scores = _score_stock(series, latest, growth)
    risks = _stock_risks(series, latest, growth)
    highlights = _stock_highlights(latest, growth, scores)

    return {
        "asset_type": "stock",
        "periods": len(series),
        "period_basis": "年报" if annual_series and len(annual_series) >= 2 else "最近报告期",
        "latest": latest,
        "series": series,
        "growth": growth,
        "dupont": dupont,
        "scores": scores,
        "risks": risks,
        "highlights": highlights,
    }


def _label_of(date: str, bundle: DatasetBundle) -> str:
    for row in bundle.indicators:
        if row.report_date == date and row.period_label:
            return row.period_label
    from ..models.schemas import period_label

    return period_label(date)


def _avg(current: float | None, previous: float | None) -> float | None:
    if current is None:
        return None
    if previous is None:
        return current
    return (current + previous) / 2


def _sum(*values: float | None) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _pct(value: float | None) -> float | None:
    return None if value is None else value * 100


def _pct_change(current: float | None, previous: float | None) -> float | None:
    ratio = _safe_div(
        None if current is None or previous is None else current - previous, previous
    )
    return _pct(ratio)


def _growth_summary(series: list[dict[str, Any]]) -> dict[str, Any]:
    """计算营收 / 净利润的复合增速与趋势。"""
    if len(series) < 2:
        return {"years": len(series), "revenue_cagr": None, "profit_cagr": None}

    newest, oldest = series[0], series[-1]
    years = max(1, len(series) - 1)
    return {
        "years": years,
        "from": oldest.get("period_label"),
        "to": newest.get("period_label"),
        "revenue_cagr": _round(_cagr(oldest.get("revenue"), newest.get("revenue"), years)),
        "profit_cagr": _round(_cagr(oldest.get("net_profit"), newest.get("net_profit"), years)),
        "revenue_trend": _trend([row.get("revenue") for row in reversed(series)]),
        "profit_trend": _trend([row.get("net_profit") for row in reversed(series)]),
    }


def _cagr(start: float | None, end: float | None, years: int) -> float | None:
    if not start or not end or start <= 0 or end <= 0 or years <= 0:
        return None
    return ((end / start) ** (1 / years) - 1) * 100


def _trend(values: list[float | None]) -> str:
    """判断序列整体走向。"""
    clean = [v for v in values if v is not None]
    if len(clean) < 3:
        return "数据不足"
    ups = sum(1 for i in range(1, len(clean)) if clean[i] > clean[i - 1])
    downs = sum(1 for i in range(1, len(clean)) if clean[i] < clean[i - 1])
    if ups >= len(clean) - 2:
        return "持续上行"
    if downs >= len(clean) - 2:
        return "持续下行"
    return "震荡"


def _dupont(latest: dict[str, Any]) -> dict[str, Any]:
    """杜邦分解：ROE = 净利率 × 总资产周转率 × 权益乘数。"""
    net_margin = latest.get("net_margin")
    turnover = latest.get("asset_turnover")
    multiplier = latest.get("equity_multiplier")
    implied = None
    if None not in (net_margin, turnover, multiplier):
        implied = round(net_margin / 100 * turnover * multiplier * 100, 2)
    return {
        "net_margin": net_margin,
        "asset_turnover": turnover,
        "equity_multiplier": multiplier,
        "implied_roe": implied,
        "reported_roe": latest.get("roe"),
        "formula": "ROE = 销售净利率 × 总资产周转率 × 权益乘数",
    }


# ---------------------------------------------------------------------- 评分


def _score_stock(
    series: list[dict[str, Any]], latest: dict[str, Any], growth: dict[str, Any]
) -> dict[str, Any]:
    """五维打分。每项 0-100，综合分加权。"""
    profitability = _score_band(
        [
            (latest.get("roe"), [(30, 100), (20, 85), (15, 70), (10, 55), (5, 40), (0, 25)], False),
            (latest.get("net_margin"), [(25, 100), (15, 85), (10, 70), (5, 55), (0, 35)], False),
            (latest.get("gross_margin"), [(60, 100), (40, 85), (25, 70), (15, 55), (0, 35)], False),
        ]
    )
    growth_score = _score_band(
        [
            (latest.get("revenue_yoy"), [(25, 100), (15, 85), (8, 70), (0, 55), (-10, 35)], False),
            (latest.get("profit_yoy"), [(25, 100), (15, 85), (8, 70), (0, 55), (-10, 35)], False),
            (growth.get("revenue_cagr"), [(20, 100), (12, 85), (6, 70), (0, 55), (-5, 35)], False),
        ]
    )
    solvency = _score_band(
        [
            (latest.get("debt_ratio"), [(0, 100), (30, 90), (50, 75), (60, 60), (70, 40), (80, 20)], True),
            (latest.get("current_ratio"), [(3, 100), (2, 90), (1.5, 75), (1.0, 55), (0.7, 30)], False),
        ]
    )
    operation = _score_band(
        [
            (latest.get("inventory_days"), [(0, 100), (60, 90), (120, 75), (240, 55), (365, 30)], True),
            (latest.get("receivable_days"), [(0, 100), (30, 90), (60, 75), (120, 55), (180, 30)], True),
            (latest.get("asset_turnover"), [(1.5, 100), (1.0, 85), (0.6, 70), (0.3, 50), (0, 30)], False),
        ]
    )
    cashflow = _score_band(
        [
            (latest.get("ocf_to_profit"), [(1.2, 100), (1.0, 88), (0.8, 72), (0.5, 50), (0, 25)], False),
            (latest.get("cash_to_revenue"), [(1.1, 100), (1.0, 88), (0.9, 72), (0.7, 50), (0, 25)], False),
            (1 if (latest.get("fcf") or 0) > 0 else 0, [(1, 100), (0, 40)], False),
        ]
    )

    dimensions = {
        "profitability": {"label": "盈利能力", "score": profitability},
        "growth": {"label": "成长能力", "score": growth_score},
        "solvency": {"label": "偿债能力", "score": solvency},
        "operation": {"label": "营运效率", "score": operation},
        "cashflow": {"label": "现金流质量", "score": cashflow},
    }
    weights = {
        "profitability": 0.3,
        "growth": 0.2,
        "solvency": 0.15,
        "operation": 0.15,
        "cashflow": 0.2,
    }
    available = {k: v["score"] for k, v in dimensions.items() if v["score"] is not None}
    if not available:
        total = None
    else:
        weight_sum = sum(weights[k] for k in available)
        total = round(
            sum(available[k] * weights[k] for k in available) / weight_sum, 1
        )

    return {
        "dimensions": dimensions,
        "weights": weights,
        "total": total,
        "rating": _rating(total),
        "rating_label": _rating_label(total),
    }


def _score_band(
    items: list[tuple[float | None, list[tuple[float, float]], bool]],
) -> float | None:
    """按阈值表打分。

    每项为 ``(数值, [(阈值, 得分), ...], 是否越小越好)``。
    数值缺失时该项不参与平均；全部缺失返回 None。
    """
    scores: list[float] = []
    for value, bands, invert in items:
        if value is None:
            continue
        score = None
        for threshold, points in bands:
            if invert:
                if value <= threshold:
                    score = points
                    break
            elif value >= threshold:
                score = points
                break
        if score is None:
            score = bands[-1][1]
        scores.append(score)
    if not scores:
        return None
    return round(sum(scores) / len(scores), 1)


def _rating(total: float | None) -> str:
    if total is None:
        return "NA"
    if total >= 85:
        return "A+"
    if total >= 75:
        return "A"
    if total >= 65:
        return "B"
    if total >= 50:
        return "C"
    return "D"


def _rating_label(total: float | None) -> str:
    mapping = {
        "A+": "优质",
        "A": "良好",
        "B": "中等",
        "C": "偏弱",
        "D": "承压",
        "NA": "数据不足",
    }
    return mapping[_rating(total)]


# ---------------------------------------------------------------------- 风险与亮点


def _stock_risks(
    series: list[dict[str, Any]], latest: dict[str, Any], growth: dict[str, Any]
) -> list[dict[str, str]]:
    risks: list[dict[str, str]] = []

    def add(level: str, title: str, detail: str) -> None:
        risks.append({"level": level, "title": title, "detail": detail})

    if (latest.get("ocf_to_profit") or 1) < 0.7:
        add(
            "high",
            "净现比偏低",
            f"经营现金流仅为净利润的 {latest.get('ocf_to_profit')} 倍，利润含金量不足。",
        )
    if (latest.get("debt_ratio") or 0) > 70:
        add(
            "high",
            "资产负债率偏高",
            f"资产负债率 {latest.get('debt_ratio')}%，杠杆压力较大。",
        )
    if (latest.get("current_ratio") or 9) < 1:
        add(
            "medium",
            "流动比率不足",
            f"流动比率 {latest.get('current_ratio')}，短期偿债能力偏弱。",
        )
    if growth.get("profit_trend") == "持续下行":
        add("high", "净利润持续下滑", "近几个报告期净利润连续下降。")
    if growth.get("revenue_trend") == "持续下行":
        add("medium", "营收持续下滑", "近几个报告期营业收入连续下降。")
    if latest.get("profit_yoy") is not None and latest["profit_yoy"] < -20:
        add(
            "high",
            "当期利润大幅下滑",
            f"最新报告期净利润同比 {latest['profit_yoy']}%。",
        )
    if latest.get("inventory_days") and latest["inventory_days"] > 365:
        add(
            "medium",
            "存货周转偏慢",
            f"存货周转天数约 {latest['inventory_days']} 天，占用资金较多（白酒、中药等长周期行业可结合行业特性判断）。",
        )
    if latest.get("receivable_days") and latest["receivable_days"] > 120:
        add(
            "medium",
            "应收账款回收慢",
            f"应收账款周转天数约 {latest['receivable_days']} 天。",
        )
    if (latest.get("fcf") or 0) < 0:
        add("medium", "自由现金流为负", "经营现金流不足以覆盖资本开支。")
    if not risks:
        add("low", "未触发明显风险规则", "当前财务指标未命中预设的风险阈值。")
    return risks


def _stock_highlights(
    latest: dict[str, Any], growth: dict[str, Any], scores: dict[str, Any]
) -> list[str]:
    items: list[str] = []
    if latest.get("roe") is not None:
        items.append(f"ROE {latest['roe']}%，销售净利率 {latest.get('net_margin')}%。")
    if growth.get("revenue_cagr") is not None:
        items.append(
            f"{growth.get('from')} → {growth.get('to')} 营收复合增速 "
            f"{growth['revenue_cagr']}%，净利润复合增速 {growth.get('profit_cagr')}%。"
        )
    if latest.get("ocf_to_profit") is not None:
        items.append(f"净现比 {latest['ocf_to_profit']}，现金流对利润的覆盖情况见「现金流质量」。")
    if scores.get("total") is not None:
        items.append(
            f"五维综合评分 {scores['total']}（{scores['rating']}·{scores['rating_label']}）。"
        )
    return items


# ---------------------------------------------------------------------- 基金


def analyze_fund(bundle: DatasetBundle) -> dict[str, Any]:
    """对一只基金做收益与风险分析。"""
    nav = [p for p in bundle.fund_nav if p.nav > 0]
    nav.sort(key=lambda p: p.date)
    returns = [p.daily_return / 100 for p in nav if p.daily_return]

    stage = _stage_returns(nav)
    volatility = _annualized_volatility(returns)
    max_drawdown = _max_drawdown([p.nav for p in nav])
    total_return = _total_return(nav)
    years = _span_years(nav)
    annual_return = _annualized_return(total_return, years)
    sharpe = _sharpe(annual_return, volatility)
    calmar = (
        None
        if annual_return is None or not max_drawdown
        else round(annual_return / abs(max_drawdown), 2)
    )

    holdings = bundle.fund_holdings
    concentration = round(sum(h.ratio for h in holdings), 2) if holdings else None
    top_holding = holdings[0].name if holdings else ""

    scores = _score_fund(annual_return, volatility, max_drawdown, concentration, stage)
    risks = _fund_risks(volatility, max_drawdown, concentration, stage)

    profile = bundle.fund_profile
    highlights = [
        f"区间年化收益 {annual_return}%，年化波动 {volatility}%，最大回撤 {max_drawdown}%。"
        if annual_return is not None
        else "净值数据不足，无法计算收益指标。",
    ]
    if concentration is not None:
        highlights.append(
            f"前十大持仓合计占净值 {concentration}%，第一大持仓为 {top_holding}。"
        )
    if profile and profile.fund_type:
        highlights.append(f"基金类型：{profile.fund_type}；基金经理：{profile.fund_manager}。")

    return {
        "asset_type": "fund",
        "nav_points": len(nav),
        "nav_range": {"from": nav[0].date if nav else "", "to": nav[-1].date if nav else ""},
        "stage_returns": stage,
        "total_return": total_return,
        "annual_return": annual_return,
        "volatility": volatility,
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "calmar": calmar,
        "concentration": concentration,
        "top_holding": top_holding,
        "holdings_report": bundle.holdings_report,
        "scores": scores,
        "risks": risks,
        "highlights": highlights,
    }


def _stage_returns(nav: list[Any]) -> dict[str, float | None]:
    """按自然日回溯计算阶段收益。"""
    if len(nav) < 2:
        return {}
    from datetime import date, timedelta

    latest_date = date.fromisoformat(nav[-1].date)
    result: dict[str, float | None] = {}
    for key, days in (
        ("1m", 30),
        ("3m", 90),
        ("6m", 180),
        ("1y", 365),
        ("2y", 730),
        ("3y", 1095),
    ):
        target = (latest_date - timedelta(days=days)).isoformat()
        base = None
        for point in nav:
            if point.date <= target:
                base = point
            else:
                break
        if base is None or base.nav <= 0:
            result[key] = None
            continue
        result[key] = round((nav[-1].nav / base.nav - 1) * 100, 2)
    return result


def _total_return(nav: list[Any]) -> float | None:
    if len(nav) < 2 or nav[0].nav <= 0:
        return None
    return round((nav[-1].nav / nav[0].nav - 1) * 100, 2)


def _span_years(nav: list[Any]) -> float:
    if len(nav) < 2:
        return 0.0
    from datetime import date

    start = date.fromisoformat(nav[0].date)
    end = date.fromisoformat(nav[-1].date)
    return max((end - start).days / 365, 0.0)


def _annualized_return(total_return: float | None, years: float) -> float | None:
    if total_return is None or years <= 0:
        return None
    base = 1 + total_return / 100
    if base <= 0:
        return None
    return round((base ** (1 / years) - 1) * 100, 2)


def _annualized_volatility(returns: list[float]) -> float | None:
    if len(returns) < 20:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return round(math.sqrt(variance) * math.sqrt(252) * 100, 2)


def _max_drawdown(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    peak = values[0]
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1)
    return round(worst * 100, 2)


def _sharpe(annual_return: float | None, volatility: float | None) -> float | None:
    if annual_return is None or not volatility:
        return None
    return round((annual_return / 100 - RISK_FREE_RATE) / (volatility / 100), 2)


def _score_fund(
    annual_return: float | None,
    volatility: float | None,
    max_drawdown: float | None,
    concentration: float | None,
    stage: dict[str, float | None],
) -> dict[str, Any]:
    return_score = _score_band(
        [
            (annual_return, [(20, 100), (12, 85), (6, 70), (0, 55), (-5, 35)], False),
            (stage.get("1y"), [(20, 100), (10, 85), (0, 70), (-10, 50), (-20, 30)], False),
        ]
    )
    risk_score = _score_band(
        [
            (volatility, [(0, 100), (10, 90), (18, 75), (25, 55), (35, 30)], True),
            (
                abs(max_drawdown) if max_drawdown is not None else None,
                [(0, 100), (10, 90), (20, 75), (35, 55), (50, 30)],
                True,
            ),
        ]
    )
    stability_score = _score_band(
        [
            (concentration, [(0, 100), (30, 90), (50, 75), (65, 55), (80, 35)], True),
        ]
    )

    dimensions = {
        "return": {"label": "收益能力", "score": return_score},
        "risk": {"label": "风险控制", "score": risk_score},
        "stability": {"label": "持仓分散度", "score": stability_score},
    }
    weights = {"return": 0.4, "risk": 0.4, "stability": 0.2}
    available = {k: v["score"] for k, v in dimensions.items() if v["score"] is not None}
    total = None
    if available:
        weight_sum = sum(weights[k] for k in available)
        total = round(sum(available[k] * weights[k] for k in available) / weight_sum, 1)

    return {
        "dimensions": dimensions,
        "weights": weights,
        "total": total,
        "rating": _rating(total),
        "rating_label": _rating_label(total),
    }


def _fund_risks(
    volatility: float | None,
    max_drawdown: float | None,
    concentration: float | None,
    stage: dict[str, float | None],
) -> list[dict[str, str]]:
    risks: list[dict[str, str]] = []

    def add(level: str, title: str, detail: str) -> None:
        risks.append({"level": level, "title": title, "detail": detail})

    if volatility is not None and volatility > 25:
        add("high", "波动率偏高", f"年化波动 {volatility}%，净值起伏较大。")
    if max_drawdown is not None and abs(max_drawdown) > 30:
        add("high", "历史回撤较大", f"区间最大回撤 {max_drawdown}%。")
    if concentration is not None and concentration > 60:
        add(
            "medium",
            "持仓集中",
            f"前十大持仓合计占净值 {concentration}%，单一行业波动影响放大。",
        )
    if stage.get("1y") is not None and stage["1y"] < 0:
        add("medium", "近一年收益为负", f"近一年净值增长 {stage['1y']}%。")
    if not risks:
        add("low", "未触发明显风险规则", "当前指标未命中预设的风险阈值。")
    return risks

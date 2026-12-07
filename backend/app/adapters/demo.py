"""内置演示数据源。

真实数据源不可用（网络不通 / 上游故障）时的兜底。所有数据均为**虚构示例**，
界面上会显著标注「演示数据」，避免被误认为真实财报。

演示数据按「模块」组织，字段与真实适配器完全一致，因此前端无需区分。
"""
from __future__ import annotations

import math
from datetime import date, timedelta

from ..models.schemas import (
    FUND_DATASETS,
    STOCK_DATASETS,
    DatasetBundle,
    FundHolding,
    FundNavPoint,
    FundProfile,
    IndicatorRow,
    KlinePoint,
    NewsItem,
    Quote,
    ReportItem,
    SecurityRef,
    StatementRow,
    is_annual,
    period_label,
)
from .base import Capability, FetchContext, SourceAdapter

DEMO_STOCKS: dict[str, str] = {
    "600519": "示例酒业",
    "000001": "示例银行",
    "300750": "示例动力",
}

DEMO_FUNDS: dict[str, str] = {
    "000001": "示例成长混合",
    "110011": "示例价值精选",
}


class DemoAdapter(SourceAdapter):
    """演示数据源。"""

    capability = Capability(
        name="demo",
        label="内置演示数据",
        asset_types=("stock", "fund"),
        datasets=tuple(dict.fromkeys(STOCK_DATASETS + FUND_DATASETS)),
        supports_search=True,
        requires_credential=False,
        description="虚构示例数据，用于体验交互与在真实数据源不可用时兜底。",
        priority=10,
        is_demo=True,
    )

    async def search(self, keyword: str, asset_type: str) -> list[SecurityRef]:
        table = DEMO_FUNDS if asset_type == "fund" else DEMO_STOCKS
        keyword = keyword.strip()
        return [
            SecurityRef(asset_type=asset_type, code=code, name=name, market="demo")
            for code, name in table.items()
            if not keyword or keyword in code or keyword in name
        ]

    async def fetch(self, ctx: FetchContext) -> DatasetBundle:
        if ctx.asset_type == "fund":
            return self._fund_bundle(ctx)
        return self._stock_bundle(ctx)

    # ------------------------------------------------------------------ 股票

    def _stock_bundle(self, ctx: FetchContext) -> DatasetBundle:
        code = ctx.code
        name = DEMO_STOCKS.get(code, f"示例公司{code[-4:]}")
        seed = sum(ord(ch) for ch in code)
        base_price = 20 + (seed % 180)
        bundle = DatasetBundle(
            asset_type="stock",
            code=code,
            name=name,
            source_name=self.capability.label,
            notes=["当前展示的是内置演示数据，并非真实财报。"],
        )
        bundle.quote = Quote(
            code=code,
            name=name,
            price=round(base_price * 1.012, 2),
            change=round(base_price * 0.012, 2),
            change_pct=1.2,
            open=round(base_price * 0.995, 2),
            high=round(base_price * 1.02, 2),
            low=round(base_price * 0.99, 2),
            prev_close=base_price,
            volume=128_000,
            amount=1_280_000_000,
            turnover_pct=1.35,
            pe_ttm=round(12 + seed % 20, 2),
            pb=round(1.2 + (seed % 30) / 10, 2),
            total_mv=base_price * 1_200_000_000,
            circ_mv=base_price * 900_000_000,
            amplitude_pct=3.1,
            source_name=self.capability.label,
        )
        bundle.kline = self._kline(base_price, seed)
        bundle.indicators = self._indicators(seed)
        bundle.balance = self._statements(seed, "balance")
        bundle.income = self._statements(seed, "income")
        bundle.cashflow = self._statements(seed, "cashflow")
        bundle.reports = self._reports(name)
        bundle.news = self._news(name)
        return bundle

    def _kline(self, base: float, seed: int) -> list[KlinePoint]:
        points: list[KlinePoint] = []
        price = base * 0.8
        today = date.today()
        for index in range(180):
            day = today - timedelta(days=180 - index)
            drift = math.sin((index + seed) / 9) * 0.012 + 0.0008
            price = max(1.0, price * (1 + drift))
            open_price = price * (1 - 0.004)
            points.append(
                KlinePoint(
                    date=day.isoformat(),
                    open=round(open_price, 2),
                    close=round(price, 2),
                    high=round(max(price, open_price) * 1.008, 2),
                    low=round(min(price, open_price) * 0.992, 2),
                    volume=round(80_000 + (index % 40) * 1500, 0),
                    amount=round(price * 100_000, 0),
                    change_pct=round(drift * 100, 2),
                )
            )
        return points

    def _periods(self, count: int) -> list[str]:
        """生成最近若干个报告期（年报 + 季报交替）。"""
        today = date.today()
        year = today.year
        quarter_ends = ["12-31", "09-30", "06-30", "03-31"]
        result: list[str] = []
        for offset in range(0, count):
            q = offset % 4
            y = year - (offset // 4)
            candidate = f"{y}-{quarter_ends[q]}"
            if candidate > today.isoformat():
                y -= 1
                candidate = f"{y}-{quarter_ends[q]}"
            result.append(candidate)
        return result

    def _indicators(self, seed: int) -> list[IndicatorRow]:
        rows: list[IndicatorRow] = []
        for index, report_date in enumerate(self._periods(16)):
            growth = 1 + 0.08 * (16 - index) / 16
            revenue = 8_000_000_000 * growth
            profit = revenue * (0.18 + (seed % 7) / 100)
            rows.append(
                IndicatorRow(
                    report_date=report_date,
                    period_label=period_label(report_date),
                    is_annual=is_annual(report_date),
                    eps=round(profit / 1_200_000_000, 2),
                    bps=round(6.5 + index * 0.35, 2),
                    revenue=revenue,
                    net_profit=profit,
                    deduct_net_profit=profit * 0.95,
                    roe=round(14 + (seed % 9) - index * 0.2, 2),
                    gross_margin=round(38 + (seed % 11), 2),
                    net_margin=round(18 + (seed % 6), 2),
                    debt_ratio=round(42 + (seed % 15), 2),
                    ocfps=round(1.2 + index * 0.05, 2),
                    revenue_yoy=round(12 - index * 0.3, 2),
                    profit_yoy=round(15 - index * 0.4, 2),
                    industry="示例行业",
                    dividend="10派8.00元(含税)" if is_annual(report_date) else "",
                    notice_date=report_date,
                )
            )
        return rows

    def _statements(self, seed: int, kind: str) -> list[StatementRow]:
        rows: list[StatementRow] = []
        for index, report_date in enumerate(self._periods(16)):
            scale = 1 + 0.07 * (16 - index) / 16
            if kind == "balance":
                items = {
                    "TOTAL_ASSETS": 30_000_000_000 * scale,
                    "TOTAL_LIABILITIES": 12_000_000_000 * scale,
                    "TOTAL_EQUITY": 18_000_000_000 * scale,
                    "MONETARYFUNDS": 4_000_000_000 * scale,
                    "ACCOUNTS_RECE": 900_000_000 * scale,
                    "INVENTORY": 2_600_000_000 * scale,
                    "ACCOUNTS_PAYABLE": 1_100_000_000 * scale,
                    "FIXED_ASSET": 5_200_000_000 * scale,
                    "SHORT_LOAN": 800_000_000 * scale,
                    "DEBT_ASSET_RATIO": round(40 + (seed % 15), 2),
                    "CURRENT_RATIO": round(1.8 + (seed % 5) / 10, 2),
                }
            elif kind == "income":
                revenue = 8_000_000_000 * scale
                cost = revenue * 0.55
                items = {
                    "TOTAL_OPERATE_INCOME": revenue,
                    "OPERATE_COST": cost,
                    "TOTAL_OPERATE_COST": revenue * 0.72,
                    "SALE_EXPENSE": revenue * 0.08,
                    "MANAGE_EXPENSE": revenue * 0.05,
                    "FINANCE_EXPENSE": revenue * 0.01,
                    "OPERATE_TAX_ADD": revenue * 0.02,
                    "INVEST_INCOME": revenue * 0.01,
                    "OPERATE_PROFIT": revenue * 0.28,
                    "TOTAL_PROFIT": revenue * 0.28,
                    "INCOME_TAX": revenue * 0.07,
                    "PARENT_NETPROFIT": revenue * 0.21,
                    "DEDUCT_PARENT_NETPROFIT": revenue * 0.2,
                }
            else:
                items = {
                    "NETCASH_OPERATE": 8_000_000_000 * scale * 0.24,
                    "NETCASH_INVEST": -8_000_000_000 * scale * 0.06,
                    "NETCASH_FINANCE": -8_000_000_000 * scale * 0.08,
                    "CONSTRUCT_LONG_ASSET": 8_000_000_000 * scale * 0.05,
                    "SALES_SERVICES": 8_000_000_000 * scale * 1.05,
                    "PAY_STAFF_CASH": 8_000_000_000 * scale * 0.09,
                    "END_CCE": 4_000_000_000 * scale,
                }
            rows.append(
                StatementRow(
                    report_date=report_date,
                    period_label=period_label(report_date),
                    is_annual=is_annual(report_date),
                    notice_date=report_date,
                    items=items,
                )
            )
        return rows

    def _reports(self, name: str) -> list[ReportItem]:
        today = date.today()
        items: list[ReportItem] = []
        for offset, (title, category) in enumerate(
            [
                (f"{name}：{today.year - 1}年年度报告", "年报"),
                (f"{name}：{today.year - 1}年年度报告摘要", "年报摘要"),
                (f"{name}：{today.year}年半年度报告", "半年报"),
                (f"{name}：{today.year}年第三季度报告", "季报"),
                (f"{name}：关于年度利润分配的公告", "分红"),
            ]
        ):
            day = today - timedelta(days=offset * 45)
            items.append(
                ReportItem(
                    title=title,
                    date=day.isoformat(),
                    art_code=f"DEMO{offset:04d}",
                    category=category,
                    is_annual=category == "年报",
                    url="",
                )
            )
        return items

    def _news(self, name: str) -> list[NewsItem]:
        today = date.today()
        templates = [
            f"{name}发布年度报告，营收与净利润双增长",
            f"机构调研纪要：{name}产能爬坡进度超预期",
            f"{name}所在行业景气度回升，估值处于历史低位",
            f"{name}公告现金分红方案，拟每10股派8元",
        ]
        return [
            NewsItem(
                external_id=f"demo-{index}",
                title=title,
                summary=f"（演示数据）{title}。该条目由内置演示数据源生成，用于在真实数据源不可用时保持界面可用。",
                media_name="演示财经",
                url="",
                published_at=(today - timedelta(days=index)).isoformat(),
                source_name=self.capability.label,
            )
            for index, title in enumerate(templates)
        ]

    # ------------------------------------------------------------------ 基金

    def _fund_bundle(self, ctx: FetchContext) -> DatasetBundle:
        code = ctx.code
        name = DEMO_FUNDS.get(code, f"示例基金{code[-4:]}")
        seed = sum(ord(ch) for ch in code)
        bundle = DatasetBundle(
            asset_type="fund",
            code=code,
            name=name,
            source_name=self.capability.label,
            notes=["当前展示的是内置演示数据，并非真实基金数据。"],
        )
        bundle.fund_profile = FundProfile(
            code=code,
            name=name,
            full_name=f"{name}证券投资基金",
            fund_type="混合型-偏股",
            manager="示例基金管理有限公司",
            custodian="示例银行",
            fund_manager="张示例、李演示",
            establish_date="2015-06-18",
            establish_scale="20.00亿份",
            net_asset="35.60亿元（截止至：2026-09-30）",
            share_scale="28.10亿份（截止至：2026-09-30）",
            benchmark="沪深300指数收益率*70%+中债综合指数收益率*30%",
            tracking="该基金无跟踪标的",
            manage_fee="1.20%（每年）",
            custody_fee="0.20%（每年）",
            dividend="每份累计1.20元（8次）",
            source_name=self.capability.label,
        )

        nav_points: list[FundNavPoint] = []
        nav = 1.0
        today = date.today()
        for index in range(500):
            day = today - timedelta(days=500 - index)
            drift = math.sin((index + seed) / 14) * 0.006 + 0.0004
            nav = max(0.2, nav * (1 + drift))
            nav_points.append(
                FundNavPoint(
                    date=day.isoformat(),
                    nav=round(nav, 4),
                    acc_nav=round(nav * 1.8, 4),
                    daily_return=round(drift * 100, 2),
                    purchase_status="开放申购",
                    redeem_status="开放赎回",
                )
            )
        bundle.fund_nav = nav_points

        bundle.fund_holdings = [
            FundHolding(
                rank=index + 1,
                code=f"60{1000 + index * 37:04d}",
                name=f"示例持仓{index + 1}",
                ratio=round(8.5 - index * 0.6, 2),
                shares=round(1200 - index * 80, 2),
                market_value=round(18000 - index * 1200, 2),
            )
            for index in range(10)
        ]
        bundle.holdings_report = "2026-09-30"
        bundle.news = self._news(name)
        return bundle

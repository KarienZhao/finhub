"""统一数据模型。

所有数据源适配器都必须把上游原始数据归一化为这里定义的模型，
这是「可插拔数据源」架构的核心契约 —— 上层业务（存储、分析、评分、
自选库）只依赖这些模型，不关心数据来自东方财富、Tushare 还是内置演示数据。

模块划分（与前端侧边栏一一对应）：

    quote        实时行情与估值
    kline        日线走势
    indicators   业绩指标（每股收益 / ROE / 毛利率 / 分红 …）
    balance      资产负债表
    income       利润表
    cashflow     现金流量表
    reports      定期报告与公告（含年报 PDF）
    news         网页财经资讯
    fund_profile 基金概况
    fund_nav     基金净值
    fund_holdings 基金持仓
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

AssetType = Literal["stock", "fund"]

# 数据模块
DATASET_LABELS: dict[str, str] = {
    "quote": "实时行情",
    "kline": "日线走势",
    "indicators": "业绩指标",
    "balance": "资产负债表",
    "income": "利润表",
    "cashflow": "现金流量表",
    "reports": "定期报告与公告",
    "news": "财经资讯",
    "fund_profile": "基金概况",
    "fund_nav": "基金净值",
    "fund_holdings": "基金持仓",
}

STOCK_DATASETS: tuple[str, ...] = (
    "quote",
    "kline",
    "indicators",
    "balance",
    "income",
    "cashflow",
    "reports",
    "news",
)

FUND_DATASETS: tuple[str, ...] = (
    "fund_profile",
    "fund_nav",
    "fund_holdings",
    "news",
)

ASSET_LABELS: dict[str, str] = {"stock": "股票", "fund": "基金"}

# 自选库状态流转
WATCH_STATUS_LABELS: dict[str, str] = {
    "watching": "观察中",
    "research": "研究中",
    "holding": "已持有",
    "dropped": "已放弃",
}

# 报告期类型
PERIOD_LABELS: dict[str, str] = {
    "all": "全部报告期",
    "annual": "年报",
    "interim": "中报",
    "quarter": "季报",
}


class SecurityRef(BaseModel):
    """标的引用。"""

    asset_type: AssetType = "stock"
    code: str
    name: str = ""
    market: str = ""  # sh / sz / bj / fund
    secid: str = ""  # 上游行情 ID，如 1.600519


class Quote(BaseModel):
    """实时行情与估值。"""

    code: str
    name: str = ""
    price: float = 0.0
    change: float = 0.0
    change_pct: float = 0.0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    prev_close: float = 0.0
    volume: float = 0.0  # 手
    amount: float = 0.0  # 元
    turnover_pct: float = 0.0
    pe_ttm: float = 0.0
    pb: float = 0.0
    total_mv: float = 0.0  # 总市值（元）
    circ_mv: float = 0.0  # 流通市值（元）
    amplitude_pct: float = 0.0
    source_name: str = ""


class KlinePoint(BaseModel):
    """一根 K 线。"""

    date: str
    open: float = 0.0
    close: float = 0.0
    high: float = 0.0
    low: float = 0.0
    volume: float = 0.0
    amount: float = 0.0
    change_pct: float = 0.0


class IndicatorRow(BaseModel):
    """一期业绩指标。"""

    report_date: str = ""
    period_label: str = ""  # 2025年报 / 2026三季报
    is_annual: bool = False
    eps: float | None = None
    bps: float | None = None
    revenue: float | None = None  # 营业总收入（元）
    net_profit: float | None = None  # 归母净利润（元）
    deduct_net_profit: float | None = None  # 扣非归母净利润
    roe: float | None = None  # 加权 ROE（%）
    gross_margin: float | None = None  # 销售毛利率（%）
    net_margin: float | None = None  # 销售净利率（%）
    debt_ratio: float | None = None  # 资产负债率（%）
    ocfps: float | None = None  # 每股经营现金流（元）
    revenue_yoy: float | None = None  # 营收同比（%）
    profit_yoy: float | None = None  # 净利同比（%）
    industry: str = ""
    dividend: str = ""  # 分红方案描述
    notice_date: str = ""


class StatementRow(BaseModel):
    """三大报表的一行（按报告期）。"""

    report_date: str = ""
    period_label: str = ""
    is_annual: bool = False
    notice_date: str = ""
    items: dict[str, float | None] = Field(default_factory=dict)


class ReportItem(BaseModel):
    """一条定期报告 / 公告。"""

    title: str
    date: str = ""
    art_code: str = ""
    category: str = ""  # 年报 / 半年报 / 季报 / 公告
    is_annual: bool = False
    pdf_url: str = ""
    url: str = ""


class NewsItem(BaseModel):
    """一条财经资讯。"""

    external_id: str
    title: str = ""
    summary: str = ""
    media_name: str = ""
    url: str = ""
    published_at: str = ""
    source_name: str = ""


class FundProfile(BaseModel):
    """基金概况。"""

    code: str
    name: str = ""
    full_name: str = ""
    fund_type: str = ""
    manager: str = ""  # 基金管理人
    custodian: str = ""  # 托管人
    fund_manager: str = ""  # 基金经理
    establish_date: str = ""
    establish_scale: str = ""
    net_asset: str = ""  # 净资产规模
    share_scale: str = ""  # 份额规模
    benchmark: str = ""  # 业绩比较基准
    tracking: str = ""  # 跟踪标的
    manage_fee: str = ""
    custody_fee: str = ""
    dividend: str = ""
    source_name: str = ""

    @property
    def has_core(self) -> bool:
        """概况核心字段是否有效（名称 + 至少一项规模数据）。

        页面结构变化或临时拉取失败时会得到一个字段大面积为空的概况对象，
        这类「残缺概况」不应被缓存长期命中，上层据此触发按模块补采。
        """
        scale_fields = (
            self.establish_scale,
            self.net_asset,
            self.share_scale,
        )
        return bool(self.name) and any(scale_fields)


class FundNavPoint(BaseModel):
    """一个净值点。"""

    date: str
    nav: float = 0.0  # 单位净值
    acc_nav: float = 0.0  # 累计净值
    daily_return: float = 0.0  # 日涨跌幅（%）
    purchase_status: str = ""
    redeem_status: str = ""


class FundHolding(BaseModel):
    """一只持仓股票。"""

    rank: int = 0
    code: str = ""
    name: str = ""
    ratio: float = 0.0  # 占净值比（%）
    shares: float = 0.0  # 持股数（万股）
    market_value: float = 0.0  # 持仓市值（万元）


class DatasetBundle(BaseModel):
    """一次分析请求归一化后的数据包。

    适配器契约：``fetch()`` 必须返回这个模型，缺失的模块留空即可，
    由 Registry 与上层决定如何降级与展示。
    """

    asset_type: AssetType
    code: str
    name: str = ""
    source_name: str = ""
    quote: Quote | None = None
    kline: list[KlinePoint] = Field(default_factory=list)
    indicators: list[IndicatorRow] = Field(default_factory=list)
    balance: list[StatementRow] = Field(default_factory=list)
    income: list[StatementRow] = Field(default_factory=list)
    cashflow: list[StatementRow] = Field(default_factory=list)
    reports: list[ReportItem] = Field(default_factory=list)
    news: list[NewsItem] = Field(default_factory=list)
    fund_profile: FundProfile | None = None
    fund_nav: list[FundNavPoint] = Field(default_factory=list)
    fund_holdings: list[FundHolding] = Field(default_factory=list)
    holdings_report: str = ""  # 持仓报告期
    module_sources: dict[str, str] = Field(default_factory=dict)  # 模块 -> 数据源
    notes: list[str] = Field(default_factory=list)  # 降级 / 缺失说明


class AnalyzeRequest(BaseModel):
    """一次分析请求。"""

    asset_type: AssetType = "stock"
    code: str = Field(..., min_length=1, max_length=20)
    periods: int = Field(default=24, ge=4, le=60)
    refresh: bool = False


class ReportDownloadItem(BaseModel):
    """批量下载中的一条公告。"""

    art_code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(default="", max_length=200)


class ReportBatchDownload(BaseModel):
    """批量下载公告 PDF 的请求。"""

    items: list[ReportDownloadItem] = Field(..., max_length=60)


class WatchCreate(BaseModel):
    """加入自选。"""

    asset_type: AssetType = "stock"
    code: str = Field(..., min_length=1, max_length=20)
    name: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=2000)
    rating: str = Field(default="", max_length=10)
    score: float = 0.0


class WatchUpdate(BaseModel):
    """更新自选条目。"""

    note: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, max_length=30)
    rating: str | None = Field(default=None, max_length=10)
    score: float | None = None


class WatchImport(BaseModel):
    """从快照导入自选（保留 status 等状态字段）。"""

    items: list[dict[str, Any]] = Field(..., max_length=10000)


def period_label(report_date: str) -> str:
    """把报告期日期转成「2025年报 / 2026三季报」这类标签。"""
    if not report_date or len(report_date) < 10:
        return report_date or ""
    year = report_date[:4]
    month_day = report_date[5:10]
    mapping = {
        "12-31": "年报",
        "06-30": "中报",
        "03-31": "一季报",
        "09-30": "三季报",
    }
    return f"{year}{mapping.get(month_day, month_day)}"


def is_annual(report_date: str) -> bool:
    """是否为年报（12-31 报告期）。"""
    return bool(report_date) and report_date[5:10] == "12-31"


def to_float(value: Any) -> float | None:
    """宽松地把上游数值转成 float，失败返回 None。"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

"""东方财富公开数据适配器。

覆盖模块：实时行情、日线、业绩指标、三大报表、定期报告与公告、财经资讯、
基金概况 / 净值 / 持仓。全部使用东方财富网对外公开的网页数据接口，
无需任何凭据，不涉及逆向签名或绕过风控。

上游字段命名晦涩（如 ``f43`` 是最新价、``XSMLL`` 是销售毛利率），
本模块负责把它们归一化成 ``models.schemas`` 里的模型。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

import httpx

from ..core.config import DATA_DIR, settings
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
    to_float,
)
from .base import Capability, FetchContext, SourceAdapter

logger = logging.getLogger(__name__)

SUGGEST_TOKEN = "D43BF722C8E33BDC906FB84D85E326E8"

# 行情主机：push2* 对并发与连接复用非常敏感，经常直接断开连接，
# 因此单只行情 / 日线都按「多主机轮换 + 主机级熔断」访问，失败后尽快交给备用数据源。
QUOTE_HOSTS = (
    "https://push2.eastmoney.com",
    "https://82.push2.eastmoney.com",
    "https://push2delay.eastmoney.com",
)
KLINE_HOSTS = (
    "https://push2his.eastmoney.com",
    "https://push2.eastmoney.com",
)
# 某个行情主机连续失败后的冷却时间（秒），冷却期内直接跳过该主机
HOST_COOLDOWN = 90.0
# 行情接口单主机重试次数（多主机轮换，不需要在单主机上死磕）
QUOTE_ATTEMPTS = 1
# 行情主机超时（秒）：上游要么秒回要么直接断开，不需要等 20 秒
QUOTE_TIMEOUT = 8.0

# 行情字段：值都按 10**f59 缩放
QUOTE_FIELDS = (
    "f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f168,f169,f170,f171,f116,f117,f162,f167"
)

# 业绩指标（RPT_LICO_FN_CPD）
INDICATOR_COLUMNS = (
    "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,BASIC_EPS,DEDUCT_BASIC_EPS,"
    "TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,WEIGHTAVG_ROE,YSTZ,SJLTZ,BPS,MGJYXJJE,"
    "XSMLL,YSHZ,SJLHZ,ASSIGNDSCRPT,PUBLISHNAME,NOTICE_DATE"
)

# 批量筛选用的精简列（必须都是 CPD 表里真实存在的字段）
BULK_INDICATOR_COLUMNS = (
    "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,BASIC_EPS,TOTAL_OPERATE_INCOME,"
    "PARENT_NETPROFIT,WEIGHTAVG_ROE,YSTZ,SJLTZ,BPS,MGJYXJJE,XSMLL"
)

# 资产负债表
BALANCE_COLUMNS = (
    "SECUCODE,REPORT_DATE,NOTICE_DATE,TOTAL_ASSETS,TOTAL_LIABILITIES,TOTAL_EQUITY,"
    "MONETARYFUNDS,ACCOUNTS_RECE,INVENTORY,ACCOUNTS_PAYABLE,FIXED_ASSET,SHORT_LOAN,"
    "DEBT_ASSET_RATIO,CURRENT_RATIO"
)

# 利润表
INCOME_COLUMNS = (
    "SECUCODE,REPORT_DATE,NOTICE_DATE,TOTAL_OPERATE_INCOME,OPERATE_COST,"
    "TOTAL_OPERATE_COST,SALE_EXPENSE,MANAGE_EXPENSE,FINANCE_EXPENSE,OPERATE_TAX_ADD,"
    "INVEST_INCOME,OPERATE_PROFIT,TOTAL_PROFIT,INCOME_TAX,PARENT_NETPROFIT,"
    "DEDUCT_PARENT_NETPROFIT"
)

# 现金流量表
# 注：东财 RPT_DMSK_FN_CASHFLOW 中 END_CCE / BEGIN_CCE / 各项 PAY_* 多数个股返回 null，
# 直接用会整行显示「—」。这里只保留实际稳定有值的 8 个字段。
CASHFLOW_COLUMNS = (
    "SECUCODE,REPORT_DATE,NOTICE_DATE,NETCASH_OPERATE,NETCASH_INVEST,NETCASH_FINANCE,"
    "CONSTRUCT_LONG_ASSET,SALES_SERVICES,PAY_STAFF_CASH,RECEIVE_INVEST_INCOME,CCE_ADD"
)

# 三大报表的中文科目名（前端直接展示）
STATEMENT_LABELS: dict[str, str] = {
    # 资产负债表
    "TOTAL_ASSETS": "资产总计",
    "TOTAL_LIABILITIES": "负债合计",
    "TOTAL_EQUITY": "股东权益合计",
    "MONETARYFUNDS": "货币资金",
    "ACCOUNTS_RECE": "应收账款",
    "INVENTORY": "存货",
    "ACCOUNTS_PAYABLE": "应付账款",
    "FIXED_ASSET": "固定资产",
    "SHORT_LOAN": "短期借款",
    "DEBT_ASSET_RATIO": "资产负债率(%)",
    "CURRENT_RATIO": "流动比率",
    # 利润表
    "TOTAL_OPERATE_INCOME": "营业总收入",
    "OPERATE_COST": "营业成本",
    "TOTAL_OPERATE_COST": "营业总成本",
    "SALE_EXPENSE": "销售费用",
    "MANAGE_EXPENSE": "管理费用",
    "FINANCE_EXPENSE": "财务费用",
    "OPERATE_TAX_ADD": "税金及附加",
    "INVEST_INCOME": "投资收益",
    "OPERATE_PROFIT": "营业利润",
    "TOTAL_PROFIT": "利润总额",
    "INCOME_TAX": "所得税费用",
    "PARENT_NETPROFIT": "归母净利润",
    "DEDUCT_PARENT_NETPROFIT": "扣非归母净利润",
    # 现金流量表
    "NETCASH_OPERATE": "经营活动现金流净额",
    "NETCASH_INVEST": "投资活动现金流净额",
    "NETCASH_FINANCE": "筹资活动现金流净额",
    "CONSTRUCT_LONG_ASSET": "购建固定资产等支出",
    "SALES_SERVICES": "销售商品收到的现金",
    "PAY_STAFF_CASH": "支付给职工的现金",
    "RECEIVE_INVEST_INCOME": "取得投资收益收到的现金",
    "CCE_ADD": "现金及等价物净增加额",
    "END_CCE": "期末现金及等价物",
}


def market_of(code: str) -> str:
    """按代码前缀推断市场。"""
    if code.startswith(("60", "68", "90", "51", "58", "56")):
        return "sh"
    if code.startswith(("00", "30", "20", "15", "16", "18")):
        return "sz"
    if code.startswith(("43", "83", "87", "88", "92")):
        return "bj"
    return "sh"


def secid_of(code: str) -> str:
    """东方财富行情 ID：沪市 1.，深市 / 北交所 0.。"""
    return f"{'1' if market_of(code) == 'sh' else '0'}.{code}"


def secucode_of(code: str) -> str:
    """财报接口使用的 SECUCODE，如 600519.SH。"""
    return f"{code}.{market_of(code).upper()}"


class EastmoneyAdapter(SourceAdapter):
    """东方财富公开数据源。"""

    capability = Capability(
        name="eastmoney",
        label="东方财富公开数据",
        asset_types=("stock", "fund"),
        datasets=tuple(dict.fromkeys(STOCK_DATASETS + FUND_DATASETS)),
        supports_search=True,
        requires_credential=False,
        description=(
            "东方财富网公开数据接口：实时行情、日线、业绩指标、三大报表、"
            "定期报告与公告、财经资讯、基金概况 / 净值 / 持仓。无需凭据。"
        ),
        priority=100,
    )

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        # 行情接口（push2*）对连接复用非常敏感，单独用一个禁用 keepalive 的客户端
        self._quote_client: httpx.AsyncClient | None = None
        # 上游对并发连接比较敏感，并发过高会直接断开连接或返回 502
        self._semaphore = asyncio.Semaphore(2)
        # push2* 行情主机在并发请求下必定断开连接，必须串行访问
        self._quote_lock = asyncio.Lock()
        # 主机级熔断：{主机: 冷却截止时间戳}
        self._host_cooldown: dict[str, float] = {}

    # ------------------------------------------------------------------ 基础设施

    def _new_client(self, keepalive: bool) -> httpx.AsyncClient:
        limits = httpx.Limits(
            max_keepalive_connections=4 if keepalive else 0,
            max_connections=10,
            keepalive_expiry=15.0 if keepalive else 0.0,
        )
        return httpx.AsyncClient(
            timeout=QUOTE_TIMEOUT if not keepalive else settings.EM_TIMEOUT,
            headers={"User-Agent": settings.USER_AGENT},
            follow_redirects=True,
            limits=limits,
        )

    async def _get_client(self, url: str = "") -> httpx.AsyncClient:
        if "push2" in url:
            if self._quote_client is None:
                self._quote_client = self._new_client(keepalive=False)
            return self._quote_client
        if self._client is None:
            self._client = self._new_client(keepalive=True)
        return self._client

    async def close(self) -> None:
        for name in ("_client", "_quote_client"):
            client = getattr(self, name)
            if client is not None:
                await client.aclose()
                setattr(self, name, None)

    def _host_available(self, host: str) -> bool:
        """该主机是否不在熔断冷却期内。"""
        return self._host_cooldown.get(host, 0.0) <= time.monotonic()

    def _mark_host_failed(self, host: str) -> None:
        self._host_cooldown[host] = time.monotonic() + HOST_COOLDOWN
        logger.warning("行情主机 %s 熔断 %.0f 秒", host, HOST_COOLDOWN)

    def _mark_host_ok(self, host: str) -> None:
        self._host_cooldown.pop(host, None)

    async def _request(
        self, url: str, params: dict[str, Any], referer: str = "", attempts: int = 5
    ) -> httpx.Response:
        """带限流与重试的 GET。

        上游在并发较高或复用连接时会直接断开连接（``Server disconnected``），
        这里做最多 ``attempts`` 次退避重试，单次失败不影响其它模块。
        """
        client = await self._get_client(url)
        headers = {"Referer": referer} if referer else None
        is_quote = "push2" in url
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                if is_quote:
                    # 行情主机串行，避免被上游判定为异常并发而断开
                    async with self._quote_lock:
                        await asyncio.sleep(0.15 * attempt)
                        resp = await client.get(url, params=params, headers=headers)
                else:
                    async with self._semaphore:
                        resp = await client.get(url, params=params, headers=headers)
                resp.raise_for_status()
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt < attempts - 1:
                    await asyncio.sleep(0.5 * (attempt + 1))
        raise last_error if last_error else RuntimeError("请求失败")

    async def _get_json(
        self, url: str, params: dict[str, Any], referer: str = "", attempts: int = 5
    ) -> dict[str, Any]:
        resp = await self._request(url, params, referer, attempts)
        text = resp.text.strip()
        # 部分接口返回 jsonp 包裹
        if text.startswith("(") or "callback" in text[:30]:
            match = re.search(r"\{.*\}", text, re.S)
            text = match.group(0) if match else text
        return json.loads(text)

    async def _get_text(
        self, url: str, params: dict[str, Any] | None = None, referer: str = ""
    ) -> str:
        resp = await self._request(url, params or {}, referer)
        return resp.text

    async def _quote_json(
        self,
        path: str,
        params: dict[str, Any],
        hosts: tuple[str, ...],
        referer: str = "https://quote.eastmoney.com/",
    ) -> dict[str, Any]:
        """行情接口专用：多主机轮换 + 主机级熔断。

        全部主机都不可用时立刻抛错，让 Registry 尽快用备用数据源按模块补齐，
        而不是在这里把时间耗在重试上。
        """
        errors: list[str] = []
        for host in hosts:
            if not self._host_available(host):
                errors.append(f"{host} 熔断中")
                continue
            try:
                data = await self._get_json(f"{host}{path}", params, referer, QUOTE_ATTEMPTS)
            except Exception as exc:  # noqa: BLE001
                self._mark_host_failed(host)
                errors.append(f"{host}：{exc}")
                continue
            self._mark_host_ok(host)
            return data
        if len(errors) == 1:
            raise RuntimeError(f"行情主机不可用：{errors[0]}")
        raise RuntimeError(f"行情主机不可用（{len(errors)} 个主机均失败）")

    async def _report_data(
        self, report_name: str, columns: str, filter_expr: str, page_size: int
    ) -> list[dict[str, Any]]:
        """调用 datacenter-web 的通用报表接口。"""
        params = {
            "reportName": report_name,
            "columns": columns,
            "filter": filter_expr,
            "pageNumber": 1,
            "pageSize": page_size,
            "sortColumns": "REPORTDATE" if "CPD" in report_name else "REPORT_DATE",
            "sortTypes": -1,
            "source": "WEB",
            "client": "WEB",
        }
        data = await self._get_json(
            f"{settings.EM_DATA_URL}/api/data/v1/get",
            params,
            referer="https://data.eastmoney.com/",
        )
        result = data.get("result") or {}
        return result.get("data") or []

    # ------------------------------------------------------------------ 检索

    async def search(self, keyword: str, asset_type: str) -> list[SecurityRef]:
        keyword = keyword.strip()
        if not keyword:
            return []
        if asset_type == "fund":
            return await self._search_fund(keyword)
        return await self._search_stock(keyword)

    async def _search_stock(self, keyword: str) -> list[SecurityRef]:
        data = await self._get_json(
            "https://searchadapter.eastmoney.com/api/suggest/get",
            {"input": keyword, "type": 14, "token": SUGGEST_TOKEN, "count": 10},
            referer="https://www.eastmoney.com/",
        )
        rows = (data.get("QuotationCodeTable") or {}).get("Data") or []
        refs: list[SecurityRef] = []
        for row in rows:
            classify = str(row.get("Classify") or "")
            if classify not in ("AStock", "Index", "Fund"):
                continue
            code = str(row.get("Code") or "")
            if not code:
                continue
            refs.append(
                SecurityRef(
                    asset_type="fund" if classify == "Fund" else "stock",
                    code=code,
                    name=str(row.get("Name") or ""),
                    market=market_of(code),
                    secid=str(row.get("QuoteID") or secid_of(code)),
                )
            )
        return refs

    async def _search_fund(self, keyword: str) -> list[SecurityRef]:
        data = await self._get_json(
            "https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx",
            {"m": 1, "key": keyword},
            referer="https://fund.eastmoney.com/",
        )
        rows = data.get("Datas") or []
        refs: list[SecurityRef] = []
        for row in rows:
            if str(row.get("CATEGORY")) != "700":  # 700 = 基金
                continue
            code = str(row.get("CODE") or "")
            if not code:
                continue
            refs.append(
                SecurityRef(
                    asset_type="fund",
                    code=code,
                    name=str(row.get("NAME") or ""),
                    market="fund",
                )
            )
        return refs

    # ------------------------------------------------------------------ 主流程

    async def fetch(self, ctx: FetchContext) -> DatasetBundle:
        bundle = DatasetBundle(
            asset_type=ctx.asset_type,
            code=ctx.code,
            source_name=self.capability.label,
        )
        if ctx.asset_type == "fund":
            await self._fetch_fund(ctx, bundle)
        else:
            await self._fetch_stock(ctx, bundle)
        return bundle

    async def _fetch_stock(self, ctx: FetchContext, bundle: DatasetBundle) -> None:
        code = ctx.code
        builders = {
            "quote": lambda: self._fetch_quote(code),
            "kline": lambda: self._fetch_kline(code),
            "indicators": lambda: self._fetch_indicators(code, ctx.periods),
            "balance": lambda: self._fetch_statement(
                "RPT_DMSK_FN_BALANCE", BALANCE_COLUMNS, code, ctx.periods
            ),
            "income": lambda: self._fetch_statement(
                "RPT_DMSK_FN_INCOME", INCOME_COLUMNS, code, ctx.periods
            ),
            "cashflow": lambda: self._fetch_statement(
                "RPT_DMSK_FN_CASHFLOW", CASHFLOW_COLUMNS, code, ctx.periods
            ),
            "reports": lambda: self._fetch_reports(code),
            "news": lambda: self._fetch_news(code, bundle.name),
        }
        wanted = set(ctx.datasets) or set(builders)
        keys = [k for k in builders if k in wanted]
        results = await asyncio.gather(
            *[builders[k]() for k in keys], return_exceptions=True
        )
        for key, result in zip(keys, results):
            if isinstance(result, Exception):
                logger.warning("模块 %s 拉取失败：%s", key, result)
                bundle.notes.append(f"{key} 模块拉取失败：{result}")
                continue
            setattr(bundle, key, result)

        if bundle.quote and bundle.quote.name:
            bundle.name = bundle.quote.name
        elif not bundle.name:
            # 行情缺失时用检索接口补一次名称，避免前端只显示代码
            try:
                refs = await self._search_stock(code)
                for ref in refs:
                    if ref.code == code:
                        bundle.name = ref.name
                        break
            except Exception as exc:  # noqa: BLE001
                logger.debug("名称解析失败：%s", exc)

    async def _fetch_fund(self, ctx: FetchContext, bundle: DatasetBundle) -> None:
        code = ctx.code
        builders = {
            "fund_profile": lambda: self._fetch_fund_profile(code),
            "fund_nav": lambda: self._fetch_fund_nav(code),
            "fund_holdings": lambda: self._fetch_fund_holdings(code),
            "news": lambda: self._fetch_news(code, ""),
        }
        wanted = set(ctx.datasets) or set(builders)
        keys = [k for k in builders if k in wanted]
        results = await asyncio.gather(*[builders[k]() for k in keys], return_exceptions=True)
        for key, result in zip(keys, results):
            if isinstance(result, Exception):
                logger.warning("模块 %s 拉取失败：%s", key, result)
                bundle.notes.append(f"{key} 模块拉取失败：{result}")
                continue
            if key == "fund_holdings":
                holdings, report = result
                bundle.fund_holdings = holdings
                bundle.holdings_report = report
            elif key == "news":
                bundle.news = result
            else:
                setattr(bundle, key, result)

        if bundle.fund_profile and bundle.fund_profile.name:
            bundle.name = bundle.fund_profile.name
            # 拿到基金名后再补一次资讯检索
            if "news" in wanted and not bundle.news:
                try:
                    bundle.news = await self._fetch_news(code, bundle.name)
                except Exception as exc:  # noqa: BLE001
                    bundle.notes.append(f"news 模块拉取失败：{exc}")

    # ------------------------------------------------------------------ 行情

    async def _fetch_quote(self, code: str) -> Quote | None:
        data = await self._quote_json(
            "/api/qt/stock/get",
            {"secid": secid_of(code), "fields": QUOTE_FIELDS},
            QUOTE_HOSTS,
        )
        raw = data.get("data")
        if not raw:
            return None
        decimal = int(raw.get("f59") or 2)
        scale = 10**decimal

        def num(field: str) -> float:
            value = to_float(raw.get(field))
            return round(value / scale, 4) if value is not None else 0.0

        return Quote(
            code=code,
            name=str(raw.get("f58") or ""),
            price=num("f43"),
            high=num("f44"),
            low=num("f45"),
            open=num("f46"),
            prev_close=num("f60"),
            volume=to_float(raw.get("f47")) or 0.0,
            amount=to_float(raw.get("f48")) or 0.0,
            turnover_pct=num("f168"),
            change=num("f169"),
            change_pct=num("f170"),
            amplitude_pct=num("f171"),
            total_mv=to_float(raw.get("f116")) or 0.0,
            circ_mv=to_float(raw.get("f117")) or 0.0,
            pe_ttm=num("f162"),
            pb=num("f167"),
            source_name=self.capability.label,
        )

    async def _fetch_kline(self, code: str, limit: int = 250) -> list[KlinePoint]:
        data = await self._quote_json(
            "/api/qt/stock/kline/get",
            {
                "secid": secid_of(code),
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
                "klt": 101,
                "fqt": 1,
                "end": "20500101",
                "lmt": limit,
            },
            KLINE_HOSTS,
        )
        payload = data.get("data") or {}
        points: list[KlinePoint] = []
        for line in payload.get("klines") or []:
            parts = line.split(",")
            if len(parts) < 8:
                continue
            points.append(
                KlinePoint(
                    date=parts[0],
                    open=to_float(parts[1]) or 0.0,
                    close=to_float(parts[2]) or 0.0,
                    high=to_float(parts[3]) or 0.0,
                    low=to_float(parts[4]) or 0.0,
                    volume=to_float(parts[5]) or 0.0,
                    amount=to_float(parts[6]) or 0.0,
                    change_pct=to_float(parts[7]) or 0.0,
                )
            )
        return points

    # ------------------------------------------------------------------ 财报

    async def _fetch_indicators(self, code: str, periods: int) -> list[IndicatorRow]:
        rows = await self._report_data(
            "RPT_LICO_FN_CPD",
            INDICATOR_COLUMNS,
            f'(SECURITY_CODE="{code}")',
            periods,
        )
        result: list[IndicatorRow] = []
        for row in rows:
            report_date = str(row.get("REPORTDATE") or "")[:10]
            result.append(
                IndicatorRow(
                    report_date=report_date,
                    period_label=period_label(report_date),
                    is_annual=is_annual(report_date),
                    eps=to_float(row.get("BASIC_EPS")),
                    revenue=to_float(row.get("TOTAL_OPERATE_INCOME")),
                    net_profit=to_float(row.get("PARENT_NETPROFIT")),
                    roe=to_float(row.get("WEIGHTAVG_ROE")),
                    gross_margin=to_float(row.get("XSMLL")),
                    net_margin=to_float(row.get("SJLHZ")),
                    debt_ratio=to_float(row.get("YSHZ")),
                    ocfps=to_float(row.get("MGJYXJJE")),
                    revenue_yoy=to_float(row.get("YSTZ")),
                    profit_yoy=to_float(row.get("SJLTZ")),
                    bps=to_float(row.get("BPS")),
                    industry=str(row.get("PUBLISHNAME") or ""),
                    dividend=str(row.get("ASSIGNDSCRPT") or ""),
                    notice_date=str(row.get("NOTICE_DATE") or "")[:10],
                )
            )
        return result

    async def _fetch_statement(
        self, report_name: str, columns: str, code: str, periods: int
    ) -> list[StatementRow]:
        rows = await self._report_data(
            report_name, columns, f'(SECUCODE="{secucode_of(code)}")', periods
        )
        result: list[StatementRow] = []
        for row in rows:
            report_date = str(row.get("REPORT_DATE") or "")[:10]
            items: dict[str, float | None] = {}
            for key in columns.split(","):
                if key in ("SECUCODE", "REPORT_DATE", "NOTICE_DATE"):
                    continue
                items[key] = to_float(row.get(key))
            result.append(
                StatementRow(
                    report_date=report_date,
                    period_label=period_label(report_date),
                    is_annual=is_annual(report_date),
                    notice_date=str(row.get("NOTICE_DATE") or "")[:10],
                    items=items,
                )
            )
        return result

    # ------------------------------------------------------------------ 公告与资讯

    async def _fetch_reports(self, code: str, limit: int = 60) -> list[ReportItem]:
        data = await self._get_json(
            "https://np-anotice-stock.eastmoney.com/api/security/ann",
            {
                "page_size": limit,
                "page_index": 1,
                "ann_type": "A",
                "client_source": "web",
                "stock_list": code,
            },
            referer="https://data.eastmoney.com/",
        )
        items: list[ReportItem] = []
        for row in (data.get("data") or {}).get("list") or []:
            title = str(row.get("title") or "")
            art_code = str(row.get("art_code") or "")
            category = _classify_report(title)
            items.append(
                ReportItem(
                    title=title,
                    date=str(row.get("notice_date") or "")[:10],
                    art_code=art_code,
                    category=category,
                    is_annual=category == "年报",
                    pdf_url=(
                        f"https://pdf.dfcfw.com/pdf/H2_{art_code}_1.pdf"
                        if art_code
                        else ""
                    ),
                    url=(
                        f"https://data.eastmoney.com/notices/detail/{code}/{art_code}.html"
                        if art_code
                        else ""
                    ),
                )
            )
        return items

    async def _fetch_news(self, code: str, name: str, limit: int = 20) -> list[NewsItem]:
        keyword = f"{name} {code}".strip() if name else code
        param = {
            "uid": "",
            "keyword": keyword,
            "type": ["cmsArticleWebOld"],
            "client": "web",
            "clientType": "web",
            "clientVersion": "curr",
            "param": {
                "cmsArticleWebOld": {
                    "searchScope": "default",
                    "sort": "default",
                    "pageIndex": 1,
                    "pageSize": limit * 2,  # 过滤掉行情异动类自动生成内容后仍能凑满 limit 条
                    "preTag": "",
                    "postTag": "",
                }
            },
        }
        data = await self._get_json(
            "https://search-api-web.eastmoney.com/search/jsonp",
            {"cb": "", "param": json.dumps(param, ensure_ascii=False)},
            referer="https://so.eastmoney.com/",
        )
        rows = (data.get("result") or {}).get("cmsArticleWebOld") or []
        items: list[NewsItem] = []
        for row in rows:
            title = _strip_tags(str(row.get("title") or ""))
            summary = _strip_tags(str(row.get("content") or ""))
            if not title or _is_quote_dump(title, summary):
                continue
            items.append(
                NewsItem(
                    external_id=str(row.get("code") or row.get("url") or ""),
                    title=title,
                    summary=summary,
                    media_name=str(row.get("mediaName") or ""),
                    url=str(row.get("url") or ""),
                    published_at=str(row.get("date") or ""),
                    source_name=self.capability.label,
                )
            )
            if len(items) >= limit:
                break
        return items

    # ------------------------------------------------------------------ 批量筛选

    # 覆盖全部 A 股：沪深主板/创业板/科创板约 5567 只 + 北交所约 370 只。
    MARKET_FS = (
        "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",  # 沪深主板 + 创业板 + 科创板
        "m:0+t:81+s:2048",                       # 北交所
    )

    @staticmethod
    def _all_stocks_cache_path():
        from pathlib import Path

        return Path(DATA_DIR) / "all_stocks.json"

    async def fetch_all_stocks(self, use_cache: bool = True) -> list[dict[str, Any]]:
        """从 datacenter-web 拉取**全部 A 股**基础列表（含小市值、新股、北交所、ST）。

        使用 ``RPT_F10_BASIC_ORGINFO``（与财报同源的通用报表接口），
        相比 push2 行情列表限流宽松，一次分页即可覆盖全部 5000+ 标的。
        结果落盘缓存（7 天），避免重复请求。
        返回字段：code / name / market / list_date / security_type。
        """
        cache_path = self._all_stocks_cache_path()
        if use_cache and cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                items = cached.get("items") or []
                if items:
                    return items
            except Exception as exc:  # noqa: BLE001
                logger.debug("读取全量 A 股缓存失败：%s", exc)

        rows: list[dict[str, Any]] = []
        page = 1
        page_size = 500
        while True:
            params = {
                "reportName": "RPT_F10_BASIC_ORGINFO",
                "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,SECURITY_TYPE,SECUCODE,LISTING_DATE",
                "pageNumber": page,
                "pageSize": page_size,
                "source": "WEB",
                "client": "WEB",
                "sortColumns": "SECURITY_CODE",
                "sortTypes": 1,
            }
            try:
                data = await self._get_json(
                    f"{settings.EM_DATA_URL}/api/data/v1/get",
                    params,
                    referer="https://data.eastmoney.com/",
                    attempts=3,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("全量股票列表第 %s 页拉取失败：%s", page, exc)
                break
            result = data.get("result") or {}
            batch = result.get("data") or []
            if not batch:
                break
            for row in batch:
                code = str(row.get("SECURITY_CODE") or "").strip()
                name = str(row.get("SECURITY_NAME_ABBR") or "").strip()
                if not code or len(code) != 6 or not code.isdigit() or not name:
                    continue
                # 只保留沪深北 A 股（含风险警示板 / ST），剔除新三板 / 老三板 / B 股 / CDR
                security_type = str(row.get("SECURITY_TYPE") or "")
                if "A股" not in security_type or "存托凭证" in security_type:
                    continue
                # 剔除退市 / 退市整理期标的（名称带「退」，或早年退市的 PT 股）
                if "退" in name or name.upper().startswith("PT"):
                    continue
                secucode = str(row.get("SECUCODE") or "")
                if "." in secucode:
                    exch = secucode.split(".")[-1]
                elif code.startswith(("60", "68")):
                    exch = "SH"
                elif code.startswith(("00", "30")):
                    exch = "SZ"
                else:
                    exch = "BJ"
                rows.append(
                    {
                        "code": code,
                        "name": name,
                        "market": exch,
                        "list_date": str(row.get("LISTING_DATE") or "")[:10],
                        "security_type": str(row.get("SECURITY_TYPE") or ""),
                    }
                )
            total = int(result.get("count") or 0)
            if page * page_size >= total or page > 60:
                break
            page += 1
            await asyncio.sleep(0.15)
        logger.info("全量 A 股列表拉取完成：%s 只", len(rows))
        if rows:
            try:
                from datetime import datetime

                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps(
                        {
                            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "count": len(rows),
                            "items": rows,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("写入全量 A 股缓存失败：%s", exc)
        return rows

    @staticmethod
    def _snapshot_cache_path():
        from pathlib import Path

        return Path(DATA_DIR) / "market_snapshot.json"

    def _read_snapshot_cache(self, max_age: int = 6 * 3600) -> list[dict[str, Any]]:
        """读取磁盘上的全市场快照缓存（避免每次拉 60 页触发限流）。"""
        path = self._snapshot_cache_path()
        if not path.exists():
            return []
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            fetched = cached.get("fetched_at", "")
            rows = cached.get("items") or []
            if not rows:
                return []
            from datetime import datetime

            age = (datetime.now() - datetime.strptime(fetched, "%Y-%m-%d %H:%M:%S")).total_seconds()
            if age <= max_age:
                return rows
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取全市场快照缓存失败：%s", exc)
        return []

    def _write_snapshot_cache(self, rows: list[dict[str, Any]]) -> None:
        path = self._snapshot_cache_path()
        try:
            from datetime import datetime

            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "count": len(rows),
                        "items": rows,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("写入全市场快照缓存失败：%s", exc)

    async def fetch_market_snapshot(
        self, pages: int = 0, page_size: int = 100, use_cache: bool = True
    ) -> list[dict[str, Any]]:
        """按总市值从大到小拉取**全部** A 股行情快照（含小市值、新股、北交所）。

        ``pages=0`` 表示自动翻到所有页（以接口返回的 ``total`` 为准），
        完整覆盖约 5900 只标的。用于「榜单筛选」与全市场样本池。
        结果缓存到磁盘 6 小时，避免频繁翻页触发 push2 限流。
        """
        if use_cache:
            cached = self._read_snapshot_cache()
            if cached:
                logger.info("使用全市场快照磁盘缓存：%s 只", len(cached))
                return cached

        hosts = list(QUOTE_HOSTS)
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()

        for fs in self.MARKET_FS:
            page = 1
            total_pages = pages if pages > 0 else 1
            while page <= total_pages:
                params = {
                    "pn": page,
                    "pz": page_size,
                    "po": 1,
                    "np": 1,
                    "fltt": 2,
                    "invt": 2,
                    "fs": fs,
                    "fields": "f2,f3,f8,f9,f12,f14,f20,f21,f23,f26,f100,f115",
                    "fid": "f20",
                }
                diff: list[dict[str, Any]] = []
                page_total = 0
                for attempt in range(6):
                    host = hosts[attempt % len(hosts)]
                    if not self._host_available(host):
                        continue
                    try:
                        data = await self._get_json(
                            f"{host}/api/qt/clist/get",
                            params,
                            referer="https://quote.eastmoney.com/",
                            attempts=QUOTE_ATTEMPTS,
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._mark_host_failed(host)
                        logger.debug("行情列表第 %s 页第 %s 次失败：%s", page, attempt + 1, exc)
                        await asyncio.sleep(0.6 * (attempt + 1))
                        continue
                    self._mark_host_ok(host)
                    payload = data.get("data") or {}
                    diff = payload.get("diff") or []
                    page_total = int(payload.get("total") or 0)
                    if diff:
                        break
                    await asyncio.sleep(0.4)
                if not diff:
                    logger.warning("行情列表 %s 第 %s 页获取失败，已跳过", fs, page)
                    # 已知 total 时别在中间页失败后无限重试；翻到下一页
                    if pages <= 0 and page_total and page >= (page_total + page_size - 1) // page_size:
                        break
                    page += 1
                    if pages <= 0 and page_total == 0:
                        break
                    continue
                # 自动分页：第一次成功时根据 total 计算总页数
                if pages <= 0 and page_total:
                    total_pages = max(1, (page_total + page_size - 1) // page_size)
                for item in diff:
                    code = str(item.get("f12") or "")
                    if code and code not in seen:
                        seen.add(code)
                        rows.append(item)
                page += 1
                # push2 对高频翻页敏感，页间稍作停顿，避免触发限流熔断
                await asyncio.sleep(0.35)
        logger.info("全市场快照拉取完成：%s 只（含沪深/北交所）", len(rows))
        if len(rows) >= 50:
            self._write_snapshot_cache(rows)
        return rows

    async def fetch_bulk_indicators(
        self, report_date: str = "", page_size: int = 500
    ) -> dict[str, dict[str, Any]]:
        """拉取全市场某一报告期的业绩指标，返回 ``{代码: 指标}``。

        ``report_date`` 为空时自动取最新报告期。
        """
        if not report_date:
            probe = await self._get_json(
                f"{settings.EM_DATA_URL}/api/data/v1/get",
                {
                    "reportName": "RPT_LICO_FN_CPD",
                    "columns": "SECURITY_CODE,REPORTDATE",
                    "pageNumber": 1,
                    "pageSize": 1,
                    "sortColumns": "REPORTDATE",
                    "sortTypes": -1,
                    "source": "WEB",
                    "client": "WEB",
                },
                referer="https://data.eastmoney.com/",
            )
            rows = (probe.get("result") or {}).get("data") or []
            if not rows:
                return {}
            report_date = str(rows[0].get("REPORTDATE") or "")[:10]

        result: dict[str, dict[str, Any]] = {}
        page = 1
        while True:
            data = await self._get_json(
                f"{settings.EM_DATA_URL}/api/data/v1/get",
                {
                    "reportName": "RPT_LICO_FN_CPD",
                    "columns": BULK_INDICATOR_COLUMNS,
                    "filter": f"(REPORTDATE='{report_date}')",
                    "pageNumber": page,
                    "pageSize": page_size,
                    "source": "WEB",
                    "client": "WEB",
                },
                referer="https://data.eastmoney.com/",
            )
            payload = data.get("result") or {}
            rows = payload.get("data") or []
            for row in rows:
                code = str(row.get("SECURITY_CODE") or "")
                if code:
                    result[code] = row
            if page >= int(payload.get("pages") or 1) or not rows:
                break
            page += 1
        return result

    async def fetch_fund_rank(self, sort_key: str = "1nzf", page_size: int = 2000) -> list[list[str]]:
        """拉取开放式基金业绩排行原始行。

        字段顺序：代码、简称、拼音、净值日期、单位净值、累计净值、日增长率、
        近1周、近1月、近3月、近6月、近1年、近2年、近3年、今年来、成立来、成立日期。
        """
        resp = await self._request(
            "https://fund.eastmoney.com/data/rankhandler.aspx",
            {
                "op": "ph",
                "dt": "kf",
                "ft": "all",
                "rs": "",
                "gs": "0",
                "sc": sort_key,
                "st": "desc",
                "pi": 1,
                "pn": page_size,
                "dx": 1,
            },
            referer="https://fund.eastmoney.com/",
        )
        text = resp.content.decode("utf-8", errors="ignore")
        start = text.find("datas:[")
        if start < 0:
            return []
        end = text.find("],", start)
        if end < 0:
            return []
        try:
            rows = json.loads(text[start + 6 : end + 1])
        except json.JSONDecodeError:
            return []
        return [str(row).split(",") for row in rows]

    # ------------------------------------------------------------------ 基金

    async def _fetch_fund_profile(self, code: str) -> FundProfile | None:
        html = await self._get_text(
            f"https://fundf10.eastmoney.com/jbgk_{code}.html",
            referer="https://fundf10.eastmoney.com/",
        )
        pairs = _parse_table_pairs(html)
        if not pairs:
            return None

        def pick(*keys: str) -> str:
            for key in keys:
                if key in pairs:
                    return pairs[key]
            return ""

        profile = FundProfile(
            code=code,
            name=pick("基金简称"),
            full_name=pick("基金全称"),
            fund_type=pick("基金类型"),
            establish_date=pick("发行日期", "成立日期/规模").split(" / ")[0],
            establish_scale=(
                pick("成立日期/规模").split(" / ")[-1]
                if " / " in pick("成立日期/规模")
                else ""
            ),
            net_asset=pick("净资产规模"),
            share_scale=pick("份额规模"),
            manager=pick("基金管理人"),
            custodian=pick("基金托管人"),
            fund_manager=pick("基金经理人"),
            dividend=pick("成立来分红"),
            manage_fee=pick("管理费率"),
            custody_fee=pick("托管费率"),
            benchmark=pick("业绩比较基准"),
            tracking=pick("跟踪标的"),
            source_name=self.capability.label,
        )
        if not profile.has_core:
            # 页面结构变化或临时异常导致解析不到核心字段：返回 None，
            # 让 Registry 判定该模块未填充并交给备用数据源 / 下次重试
            return None
        return profile

    async def _fetch_fund_nav(self, code: str, pages: int = 25) -> list[FundNavPoint]:
        """拉取基金净值。

        上游每页固定只返回 20 条，因此并发翻页取最近约 500 个交易日。
        """
        url = f"{settings.EM_FUND_URL}/f10/lsjz"
        semaphore = asyncio.Semaphore(5)

        async def fetch_page(page_index: int) -> list[dict[str, Any]]:
            async with semaphore:
                data = await self._get_json(
                    url,
                    {"fundCode": code, "pageIndex": page_index, "pageSize": 20},
                    referer="https://fundf10.eastmoney.com/",
                )
                return (data.get("Data") or {}).get("LSJZList") or []

        pages_result = await asyncio.gather(
            *[fetch_page(index) for index in range(1, pages + 1)],
            return_exceptions=True,
        )

        points: list[FundNavPoint] = []
        seen: set[str] = set()
        for rows in pages_result:
            if isinstance(rows, Exception):
                logger.debug("净值分页拉取失败：%s", rows)
                continue
            for row in rows:
                day = str(row.get("FSRQ") or "")
                if not day or day in seen:
                    continue
                seen.add(day)
                points.append(
                    FundNavPoint(
                        date=day,
                        nav=to_float(row.get("DWJZ")) or 0.0,
                        acc_nav=to_float(row.get("LJJZ")) or 0.0,
                        daily_return=to_float(row.get("JZZZL")) or 0.0,
                        purchase_status=str(row.get("SGZT") or ""),
                        redeem_status=str(row.get("SHZT") or ""),
                    )
                )
        points.sort(key=lambda p: p.date)
        return points

    async def _fetch_fund_holdings(
        self, code: str, top: int = 10
    ) -> tuple[list[FundHolding], str]:
        text = await self._get_text(
            "https://fundf10.eastmoney.com/FundArchivesDatas.aspx",
            {"type": "jjcc", "code": code, "topline": top, "year": "", "month": ""},
            referer="https://fundf10.eastmoney.com/",
        )
        report_match = re.search(r"截止至：<font[^>]*>([\d-]+)</font>", text)
        report = report_match.group(1) if report_match else ""

        holdings: list[FundHolding] = []
        for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S):
            cells = [cell.replace("\xa0", " ").strip() for cell in _row_cells(row_html)]
            if len(cells) < 8 or not cells[0].isdigit():
                continue
            holdings.append(
                FundHolding(
                    rank=int(cells[0]),
                    code=cells[1],
                    name=cells[2],
                    ratio=to_float(cells[6].rstrip("%")) or 0.0,
                    shares=to_float(cells[7].replace(",", "")) or 0.0,
                    market_value=to_float(cells[8].replace(",", "")) or 0.0
                    if len(cells) > 8
                    else 0.0,
                )
            )
        return holdings[:top], report


# ---------------------------------------------------------------------- 工具函数


def _strip_tags(text: str) -> str:
    """去掉 HTML 标签与多余空白。"""
    cleaned = re.sub(r"<[^>]+>", "", text)
    cleaned = cleaned.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", cleaned).strip()


# 行情异动 / 资金流向类页面由上游自动生成，正文是一串数字，对研判没有价值
_QUOTE_DUMP_TITLES = ("异动", "资金流向", "龙虎榜", "大宗交易", "盘口", "涨停", "跌停")


def _is_quote_dump(title: str, summary: str) -> bool:
    """判断一条资讯是否是行情数据堆砌的自动生成内容。"""
    if any(word in title for word in _QUOTE_DUMP_TITLES):
        return True
    if len(summary) < 40:
        return False
    numeric = sum(1 for ch in summary if ch.isdigit() or ch in ".-% ")
    return numeric / len(summary) > 0.6


def _row_cells(row_html: str) -> list[str]:
    """把一行 <tr> 拆成单元格文本。

    上游表格存在未闭合的 ``<td>``（下一个 ``<th>`` 直接嵌在单元格内容里），
    因此不能简单地用 ``<td>(.*?)</td>`` 匹配 —— 那样会把相邻表头吞进上一个单元格。
    这里按「开标签」切分：一个单元格的内容 = 本标签之后到下一个 th/td 开标签之前。
    """
    opens = [
        (match.start(), match.group(0))
        for match in re.finditer(r"<t[hd][^>]*>", row_html)
    ]
    cells: list[str] = []
    for index, (pos, tag) in enumerate(opens):
        end = opens[index + 1][0] if index + 1 < len(opens) else len(row_html)
        cells.append(_strip_tags(row_html[pos + len(tag) : end]))
    return cells


def _parse_table_pairs(html: str) -> dict[str, str]:
    """把「<th>标签</th><td>值</td>」形式的表格解析成字典。"""
    pairs: dict[str, str] = {}
    for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = _row_cells(row_html)
        index = 0
        while index < len(cells) - 1:
            key, value = cells[index], cells[index + 1]
            if key and key not in pairs:
                pairs[key] = value
            index += 2
    return pairs


def _classify_report(title: str) -> str:
    """按标题给公告分类。"""
    if "年度报告" in title and "摘要" not in title:
        return "年报"
    if "年度报告摘要" in title:
        return "年报摘要"
    if "半年度报告" in title:
        return "半年报"
    if "季度报告" in title:
        return "季报"
    if "业绩预告" in title or "业绩快报" in title:
        return "业绩预告"
    if "利润分配" in title or "权益分派" in title:
        return "分红"
    return "公告"

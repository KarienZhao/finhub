"""Tushare 授权数据源（可选）。

配置 ``TUSHARE_TOKEN`` 后启用，作为东方财富公开接口之外的备份数据源。
仅覆盖股票标的的财务与行情模块；基金模块仍由东方财富或演示数据源提供。

未配置 token 时 ``is_configured()`` 返回不可用，Registry 会自动跳过，
不会影响主流程。
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ..core.config import DATA_DIR, settings
from ..models.schemas import (
    DatasetBundle,
    IndicatorRow,
    KlinePoint,
    Quote,
    StatementRow,
    is_annual,
    period_label,
    to_float,
)
from .base import Capability, FetchContext, SourceAdapter

logger = logging.getLogger(__name__)


class TushareAdapter(SourceAdapter):
    """Tushare Pro 授权数据源。"""

    capability = Capability(
        name="tushare",
        label="Tushare 授权数据源",
        asset_types=("stock",),
        datasets=("quote", "kline", "indicators", "balance", "income", "cashflow"),
        supports_search=False,
        requires_credential=True,
        credential_env="TUSHARE_TOKEN",
        description=(
            "Tushare Pro 官方 API，需自行申请 token。覆盖行情与三大报表，"
            "作为公开数据源不可用时的备份。"
        ),
        priority=50,
    )

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._universe_cache: list[dict[str, Any]] | None = None

    def is_configured(self) -> tuple[bool, str]:
        if not settings.TUSHARE_TOKEN:
            return False, f"未配置 {self.capability.credential_env}"
        return True, ""

    def _universe_cache_path(self):
        from pathlib import Path

        return Path(DATA_DIR) / "universe.json"

    async def fetch_stock_universe(self, force: bool = False) -> list[dict[str, Any]]:
        """拉取全量 A 股列表（含小市值、新股、北交所），作为权威样本池。

        Tushare ``stock_basic`` 一次可返回全部上市股票（约 5500+ 只），但该接口
        有频率限制（约 1 次/分钟），因此结果同时缓存到内存与磁盘 JSON：
        - 内存缓存命中直接返回；
        - 磁盘缓存存在时直接读取（重启后仍可用）；
        - 仅当两者都没有时才请求接口，避免频繁调用触发限流。
        返回字段：code / name / area / industry / list_date / market。
        """
        if self._universe_cache is not None and not force:
            return self._universe_cache

        cache_path = self._universe_cache_path()
        if not force and cache_path.exists():
            try:
                import json

                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                items = cached.get("items") or []
                if items:
                    self._universe_cache = items
                    logger.info("从磁盘缓存加载全市场列表：%s 只", len(items))
                    return items
            except Exception as exc:  # noqa: BLE001
                logger.warning("读取全市场缓存失败：%s", exc)

        try:
            rows = await self._call(
                "stock_basic",
                {"exchange": "", "list_status": "L", "market": ""},
                "ts_code,symbol,name,area,industry,list_date,market",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Tushare 全市场列表拉取失败：%s", exc)
            return []

        universe: list[dict[str, Any]] = []
        for row in rows:
            ts_code = str(row.get("ts_code") or "")
            code = str(row.get("symbol") or ts_code.split(".")[0])
            if not code or len(code) != 6 or not code.isdigit():
                continue
            if "." in ts_code:
                exch = ts_code.split(".")[-1]
            elif code.startswith(("60", "68")):
                exch = "SH"
            elif code.startswith(("00", "30")):
                exch = "SZ"
            else:
                exch = "BJ"
            universe.append(
                {
                    "code": code,
                    "ts_code": ts_code,
                    "name": str(row.get("name") or ""),
                    "area": str(row.get("area") or ""),
                    "industry": str(row.get("industry") or ""),
                    "list_date": str(row.get("list_date") or ""),
                    "market": exch,
                }
            )
        if not universe:
            return []
        self._universe_cache = universe
        # 写盘缓存，供后续请求与重启复用
        try:
            import json
            from datetime import datetime

            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(
                    {
                        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "count": len(universe),
                        "items": universe,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入全市场缓存失败：%s", exc)
        logger.info("Tushare 全市场列表加载完成：%s 只", len(universe))
        return universe

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _call(
        self, api_name: str, params: dict[str, Any], fields: str = ""
    ) -> list[dict[str, Any]]:
        """调用一次 Tushare 接口，返回字段字典列表。"""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=settings.EM_TIMEOUT)
        payload = {
            "api_name": api_name,
            "token": settings.TUSHARE_TOKEN,
            "params": params,
            "fields": fields,
        }
        resp = await self._client.post(settings.TUSHARE_API_URL, json=payload)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Tushare 返回错误：{data.get('msg')}")
        result = data.get("data") or {}
        columns = result.get("fields") or []
        rows = result.get("items") or []
        return [dict(zip(columns, row)) for row in rows]

    async def fetch(self, ctx: FetchContext) -> DatasetBundle:
        bundle = DatasetBundle(
            asset_type=ctx.asset_type,
            code=ctx.code,
            source_name=self.capability.label,
        )
        ts_code = _ts_code(ctx.code)

        try:
            daily = await self._call(
                "daily", {"ts_code": ts_code}, "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount"
            )
        except Exception as exc:  # noqa: BLE001
            bundle.notes.append(f"行情拉取失败：{exc}")
            daily = []

        if daily:
            latest = daily[0]
            bundle.quote = Quote(
                code=ctx.code,
                price=to_float(latest.get("close")) or 0.0,
                open=to_float(latest.get("open")) or 0.0,
                high=to_float(latest.get("high")) or 0.0,
                low=to_float(latest.get("low")) or 0.0,
                prev_close=to_float(latest.get("pre_close")) or 0.0,
                change=to_float(latest.get("change")) or 0.0,
                change_pct=to_float(latest.get("pct_chg")) or 0.0,
                volume=(to_float(latest.get("vol")) or 0.0) * 100,
                amount=(to_float(latest.get("amount")) or 0.0) * 1000,
                source_name=self.capability.label,
            )
            bundle.kline = [
                KlinePoint(
                    date=_fmt_date(str(row.get("trade_date") or "")),
                    open=to_float(row.get("open")) or 0.0,
                    close=to_float(row.get("close")) or 0.0,
                    high=to_float(row.get("high")) or 0.0,
                    low=to_float(row.get("low")) or 0.0,
                    volume=(to_float(row.get("vol")) or 0.0) * 100,
                    amount=(to_float(row.get("amount")) or 0.0) * 1000,
                    change_pct=to_float(row.get("pct_chg")) or 0.0,
                )
                for row in reversed(daily[:250])
            ]

        try:
            fina = await self._call(
                "fina_indicator",
                {"ts_code": ts_code, "period": ""},
                "ts_code,end_date,ann_date,eps,bps,roe,grossprofit_margin,netprofit_margin,"
                "debt_to_assets,ocfps,or_yoy,netprofit_yoy,total_revenue,netprofit",
            )
        except Exception as exc:  # noqa: BLE001
            bundle.notes.append(f"财务指标拉取失败：{exc}")
            fina = []

        for row in fina[: ctx.periods]:
            report_date = _fmt_date(str(row.get("end_date") or ""))
            bundle.indicators.append(
                IndicatorRow(
                    report_date=report_date,
                    period_label=period_label(report_date),
                    is_annual=is_annual(report_date),
                    eps=to_float(row.get("eps")),
                    bps=to_float(row.get("bps")),
                    revenue=to_float(row.get("total_revenue")),
                    net_profit=to_float(row.get("netprofit")),
                    roe=to_float(row.get("roe")),
                    gross_margin=to_float(row.get("grossprofit_margin")),
                    net_margin=to_float(row.get("netprofit_margin")),
                    debt_ratio=to_float(row.get("debt_to_assets")),
                    ocfps=to_float(row.get("ocfps")),
                    revenue_yoy=to_float(row.get("or_yoy")),
                    profit_yoy=to_float(row.get("netprofit_yoy")),
                    notice_date=_fmt_date(str(row.get("ann_date") or "")),
                )
            )

        for attr, api_name, fields in (
            ("balance", "balancesheet", "ts_code,end_date,ann_date,total_assets,total_liab,total_hldr_eqy_exc_min_int,inventories,accounts_receiv"),
            ("income", "income", "ts_code,end_date,ann_date,total_revenue,operate_cost,operate_profit,total_profit,n_income,n_income_attr_p"),
            ("cashflow", "cashflow", "ts_code,end_date,ann_date,n_cashflow_act,n_cashflow_inv_act,n_cashflow_fin_act,c_pay_acq_const_fiolta"),
        ):
            try:
                rows = await self._call(api_name, {"ts_code": ts_code}, fields)
            except Exception as exc:  # noqa: BLE001
                bundle.notes.append(f"{attr} 拉取失败：{exc}")
                continue
            statement_rows: list[StatementRow] = []
            for row in rows[: ctx.periods]:
                report_date = _fmt_date(str(row.get("end_date") or ""))
                items = {
                    key: to_float(row.get(key))
                    for key in fields.split(",")
                    if key not in ("ts_code", "end_date", "ann_date")
                }
                statement_rows.append(
                    StatementRow(
                        report_date=report_date,
                        period_label=period_label(report_date),
                        is_annual=is_annual(report_date),
                        notice_date=_fmt_date(str(row.get("ann_date") or "")),
                        items=items,
                    )
                )
            setattr(bundle, attr, statement_rows)

        return bundle


def _ts_code(code: str) -> str:
    """把 6 位代码转成 Tushare 的 ts_code。"""
    if "." in code:
        return code
    if code.startswith(("60", "68", "90")):
        return f"{code}.SH"
    if code.startswith(("00", "30", "20")):
        return f"{code}.SZ"
    return f"{code}.BJ"


def _fmt_date(value: str) -> str:
    """20260930 → 2026-09-30。"""
    if len(value) == 8 and value.isdigit():
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return value[:10]

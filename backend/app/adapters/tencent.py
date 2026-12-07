"""腾讯证券公开行情适配器。

定位：**行情 / K 线的备用数据源**。东方财富的 ``push2*`` 行情主机在并发或
高频访问下会直接断开连接（``Server disconnected``），因此本适配器只负责
``quote`` 与 ``kline`` 两个模块，财报、公告、资讯、基金净值等仍由东方财富
适配器提供，由 ``AdapterRegistry`` 按模块补齐。

使用的都是腾讯证券对外公开的网页数据接口，无需任何凭据：
* 实时行情：``https://qt.gtimg.cn/q=sh600519``（GBK 编码、``~`` 分隔）
* 日 K 线：``https://web.ifzq.gtimg.cn/appstock/app/fqkline/get``（前复权）
* 标的检索：``https://smartbox.gtimg.cn/s3/``
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx

from ..core.config import settings
from ..models.schemas import (
    KlinePoint,
    Quote,
    SecurityRef,
    to_float,
)
from .base import Capability, FetchContext, SourceAdapter

logger = logging.getLogger(__name__)

QUOTE_URL = "https://qt.gtimg.cn/q="
KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
SMARTBOX_URL = "https://smartbox.gtimg.cn/s3/"
REFERER = "https://gu.qq.com/"


def market_of(code: str) -> str:
    """按代码前缀推断交易所前缀。"""
    if code.startswith(("60", "68", "51", "58", "56", "50", "90")):
        return "sh"
    if code.startswith(("43", "83", "87", "88", "92")):
        return "bj"
    return "sz"


def symbol_of(code: str) -> str:
    """带市场前缀的腾讯标的代码。"""
    return f"{market_of(code)}{code}"


class TencentAdapter(SourceAdapter):
    """腾讯证券公开行情数据源。"""

    capability = Capability(
        name="tencent",
        label="腾讯证券公开行情",
        asset_types=("stock", "fund"),
        datasets=("quote", "kline"),
        supports_search=True,
        requires_credential=False,
        description="腾讯证券公开网页接口，提供实时行情、前复权日线与标的检索，"
        "作为东方财富行情模块的备用源。",
        priority=80,
    )

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        # 行情接口对并发敏感，串行访问
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ 基础设施

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=settings.EM_TIMEOUT,
                headers={"User-Agent": settings.USER_AGENT, "Referer": REFERER},
                follow_redirects=True,
                limits=httpx.Limits(max_keepalive_connections=0, max_connections=6),
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        client = await self._get_client()
        last_error: Exception | None = None
        for attempt in range(4):
            try:
                async with self._lock:
                    resp = await client.get(url, params=params or {})
                resp.raise_for_status()
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt < 3:
                    await asyncio.sleep(0.4 * (attempt + 1))
        raise last_error if last_error else RuntimeError("请求失败")

    # ------------------------------------------------------------------ 行情

    async def fetch_quote(self, code: str) -> Quote | None:
        """拉取实时行情。"""
        resp = await self._get(f"{QUOTE_URL}{symbol_of(code)}")
        text = resp.content.decode("gbk", errors="ignore")
        match = re.search(r'="(.*?)"', text, re.S)
        if not match:
            return None
        fields = match.group(1).split("~")
        if len(fields) < 46 or not fields[1]:
            return None

        def num(index: int) -> float:
            return to_float(fields[index]) or 0.0

        # 腾讯的市值单位是「亿元」，成交额单位是「万元」，这里统一成元
        return Quote(
            code=code,
            name=fields[1],
            price=num(3),
            prev_close=num(4),
            open=num(5),
            volume=num(6),  # 手
            change=num(31),
            change_pct=num(32),
            high=num(33),
            low=num(34),
            amount=num(37) * 10_000,
            turnover_pct=num(38),
            pe_ttm=num(39),
            amplitude_pct=num(43),
            circ_mv=num(44) * 100_000_000,
            total_mv=num(45) * 100_000_000,
            pb=num(46),
            source_name=self.capability.label,
        )

    async def fetch_kline(self, code: str, limit: int = 250) -> list[KlinePoint]:
        """拉取前复权日线。"""
        params = {"param": f"{symbol_of(code)},day,,,{limit},qfq"}
        resp = await self._get(KLINE_URL, params)
        data = json.loads(resp.text)
        payload = (data.get("data") or {}).get(symbol_of(code)) or {}
        rows = payload.get("qfqday") or payload.get("day") or []
        points: list[KlinePoint] = []
        prev_close = 0.0
        for row in rows:
            if len(row) < 6:
                continue
            close = to_float(row[2]) or 0.0
            change_pct = (
                round((close - prev_close) / prev_close * 100, 2) if prev_close else 0.0
            )
            points.append(
                KlinePoint(
                    date=str(row[0]),
                    open=to_float(row[1]) or 0.0,
                    close=close,
                    high=to_float(row[3]) or 0.0,
                    low=to_float(row[4]) or 0.0,
                    volume=to_float(row[5]) or 0.0,
                    amount=0.0,  # 腾讯日线不返回成交额
                    change_pct=change_pct,
                )
            )
            prev_close = close
        return points

    # ------------------------------------------------------------------ 适配器契约

    async def fetch(self, ctx: FetchContext):  # type: ignore[override]
        """按请求的模块拉取数据。契约要求返回 DatasetBundle。"""
        from ..models.schemas import DatasetBundle

        bundle = DatasetBundle(
            asset_type=ctx.asset_type,
            code=ctx.code,
            source_name=self.capability.label,
        )
        if ctx.asset_type != "stock":
            bundle.notes.append("腾讯行情源仅提供股票行情与 K 线")
            return bundle

        wanted = set(ctx.datasets) or {"quote", "kline"}
        tasks: dict[str, Any] = {}
        if "quote" in wanted:
            tasks["quote"] = self.fetch_quote(ctx.code)
        if "kline" in wanted:
            tasks["kline"] = self.fetch_kline(ctx.code)

        keys = list(tasks)
        results = await asyncio.gather(*[tasks[k] for k in keys], return_exceptions=True)
        for key, result in zip(keys, results):
            if isinstance(result, Exception):
                logger.warning("腾讯行情模块 %s 拉取失败：%s", key, result)
                bundle.notes.append(f"{key} 模块拉取失败：{result}")
                continue
            setattr(bundle, key, result)
        if bundle.quote and bundle.quote.name:
            bundle.name = bundle.quote.name
        return bundle

    async def search(self, keyword: str, asset_type: str) -> list[SecurityRef]:
        """按关键词检索标的。"""
        resp = await self._get(SMARTBOX_URL, {"v": 2, "q": keyword, "t": "all"})
        text = resp.content.decode("gbk", errors="ignore")
        match = re.search(r'v_hint="(.*?)"', text, re.S)
        if not match or match.group(1) in ("", "N"):
            return []
        # smartbox 用 ^ 分隔多条记录，名称是 \uXXXX 转义
        refs: list[SecurityRef] = []
        for record in match.group(1).split("^"):
            parts = record.split("~")
            if len(parts) < 5:
                continue
            market, code, raw_name, _pinyin, kind = parts[:5]
            try:
                name = json.loads(f'"{raw_name}"')
            except json.JSONDecodeError:
                name = raw_name
            is_fund = market == "jj" or kind.startswith("KJ")
            if asset_type == "fund" and not is_fund:
                continue
            if asset_type == "stock" and is_fund:
                continue
            refs.append(
                SecurityRef(
                    asset_type="fund" if is_fund else "stock",
                    code=code,
                    name=name,
                    market="fund" if is_fund else market,
                    secid=f"{market}.{code}",
                )
            )
        return refs

"""数据源注册表。

职责
----
* 注册所有可用适配器；
* 根据「标的类型 + 数据模块」选择优先级最高且已配置的适配器；
* 主数据源某些模块拉取失败时，**按模块**用其它数据源补齐（而不是整体降级）；
* 真实数据源完全不可用时**自动降级**到演示数据源，保证前端永不白屏；
* 对外暴露能力清单，供前端动态渲染可用模块与「数据源」面板。
"""
from __future__ import annotations

import logging
from dataclasses import replace

from ..models.schemas import (
    FUND_DATASETS,
    STOCK_DATASETS,
    AssetType,
    DatasetBundle,
    SecurityRef,
)
from .base import FetchContext, SourceAdapter
from .demo import DemoAdapter
from .eastmoney import EastmoneyAdapter
from .tencent import TencentAdapter
from .tushare import TushareAdapter

logger = logging.getLogger(__name__)


class AdapterRegistry:
    """数据源注册表。"""

    def __init__(self) -> None:
        self._adapters: list[SourceAdapter] = []
        self._register_builtin()

    def _register_builtin(self) -> None:
        self.register(EastmoneyAdapter())
        self.register(TencentAdapter())
        self.register(TushareAdapter())
        self.register(DemoAdapter())

    def register(self, adapter: SourceAdapter) -> None:
        """注册一个适配器。"""
        self._adapters.append(adapter)
        self._adapters.sort(key=lambda a: a.capability.priority, reverse=True)

    @property
    def adapters(self) -> list[SourceAdapter]:
        return list(self._adapters)

    def candidates(self, asset_type: str, dataset: str = "") -> list[SourceAdapter]:
        """返回支持指定标的类型与模块的适配器，按优先级降序。"""
        return [a for a in self._adapters if a.supports(asset_type, dataset)]

    def describe(self) -> list[dict]:
        """输出能力清单，供前端渲染与「数据源」面板展示。"""
        result = []
        for adapter in self._adapters:
            cap = adapter.capability
            configured, reason = adapter.is_configured()
            result.append(
                {
                    "name": cap.name,
                    "label": cap.label,
                    "asset_types": list(cap.asset_types),
                    "datasets": list(cap.datasets),
                    "supports_search": cap.supports_search,
                    "requires_credential": cap.requires_credential,
                    "credential_env": cap.credential_env,
                    "description": cap.description,
                    "priority": cap.priority,
                    "is_demo": cap.is_demo,
                    "configured": configured,
                    "unavailable_reason": reason,
                }
            )
        return result

    async def collect(self, ctx: FetchContext) -> DatasetBundle:
        """执行一次数据拉取，返回归一化结果。

        两段式：
        1. 按优先级找到第一个能带回内容的数据源作为主数据源；
        2. 主数据源缺失的模块，用其它真实数据源**按模块补齐**，
           补齐情况记录在 ``module_sources`` 与 ``notes`` 里；
        3. 全部真实数据源都不可用时兜底到演示数据源。

        演示数据源只做整体兜底，不会用来填补真实数据源的个别空模块，
        避免用虚构数据掩盖「该模块今天确实没有数据」这一事实。
        """
        candidates = self.candidates(ctx.asset_type)
        if not candidates:
            return DatasetBundle(
                asset_type=ctx.asset_type,
                code=ctx.code,
                notes=[f"没有数据源支持 {ctx.asset_type}"],
            )

        wanted = set(ctx.datasets) or set(
            FUND_DATASETS if ctx.asset_type == "fund" else STOCK_DATASETS
        )
        notes: list[str] = []
        bundle: DatasetBundle | None = None
        base_adapter: SourceAdapter | None = None

        # ---- 第一段：确定主数据源
        for adapter in candidates:
            configured, reason = adapter.is_configured()
            if not configured:
                notes.append(f"{adapter.capability.label} 不可用：{reason}")
                continue

            try:
                result = await adapter.fetch(ctx)
            except Exception as exc:  # noqa: BLE001 — 适配器异常不应影响整体流程
                logger.warning(
                    "数据源 %s 拉取失败（%s/%s）：%s",
                    adapter.name,
                    ctx.asset_type,
                    ctx.code,
                    exc,
                )
                notes.append(f"{adapter.capability.label} 拉取失败：{exc}")
                continue

            if result is None:
                notes.append(f"{adapter.capability.label} 未返回数据")
                continue

            # 真实数据源只要返回了内容（哪怕部分模块为空）就不再整体降级
            if _has_content(result) or adapter.capability.is_demo:
                bundle = result
                base_adapter = adapter
                break

            notes.append(f"{adapter.capability.label} 返回空结果")

        if bundle is None:
            return DatasetBundle(
                asset_type=ctx.asset_type,
                code=ctx.code,
                notes=notes or ["所有数据源均不可用"],
            )

        bundle.notes = [*notes, *bundle.notes]
        for dataset in wanted:
            if _module_filled(bundle, dataset):
                bundle.module_sources[dataset] = bundle.source_name

        # ---- 第二段：按模块补齐（只用真实数据源）
        if base_adapter is not None and not base_adapter.capability.is_demo:
            for adapter in candidates:
                if adapter is base_adapter or adapter.capability.is_demo:
                    continue
                missing = [
                    dataset
                    for dataset in wanted
                    if not _module_filled(bundle, dataset)
                    and adapter.supports(ctx.asset_type, dataset)
                ]
                if not missing:
                    continue
                configured, reason = adapter.is_configured()
                if not configured:
                    continue
                try:
                    extra = await adapter.fetch(replace(ctx, datasets=tuple(missing)))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("数据源 %s 补齐失败：%s", adapter.name, exc)
                    bundle.notes.append(f"{adapter.capability.label} 补齐失败：{exc}")
                    continue
                if extra is None:
                    continue
                filled = _merge(bundle, extra, missing)
                for dataset in filled:
                    bundle.module_sources[dataset] = adapter.capability.label
                if filled:
                    # 模块已经补上，就不要把主数据源的失败信息再展示给用户
                    prefixes = tuple(f"{d} 模块拉取失败" for d in filled)
                    bundle.notes = [n for n in bundle.notes if not n.startswith(prefixes)]
                    bundle.notes.append(
                        f"{'、'.join(_DATASET_LABELS.get(d, d) for d in filled)}"
                        f" 改用 {adapter.capability.label}"
                    )
                if not bundle.name and extra.name:
                    bundle.name = extra.name

        return bundle

    async def search(self, keyword: str, asset_type: AssetType) -> list[SecurityRef]:
        """跨数据源检索标的，返回第一个有结果的数据源的结果。"""
        for adapter in self._adapters:
            if not adapter.capability.supports_search:
                continue
            if asset_type not in adapter.capability.asset_types:
                continue
            configured, _ = adapter.is_configured()
            if not configured:
                continue
            try:
                refs = await adapter.search(keyword, asset_type)
            except Exception as exc:  # noqa: BLE001
                logger.warning("数据源 %s 检索失败：%s", adapter.name, exc)
                continue
            if refs:
                return refs
        return []

    async def close(self) -> None:
        """释放适配器持有的资源。"""
        for adapter in self._adapters:
            await adapter.close()


def _has_content(bundle: DatasetBundle) -> bool:
    """判断一个数据包是否真的带回了内容。"""
    return bool(
        bundle.quote
        or bundle.kline
        or bundle.indicators
        or bundle.balance
        or bundle.income
        or bundle.cashflow
        or bundle.reports
        or bundle.news
        or bundle.fund_profile
        or bundle.fund_nav
        or bundle.fund_holdings
    )


_DATASET_LABELS: dict[str, str] = {
    "quote": "实时行情",
    "kline": "日K线",
    "indicators": "业绩指标",
    "balance": "资产负债表",
    "income": "利润表",
    "cashflow": "现金流量表",
    "reports": "定期报告与公告",
    "news": "财经资讯",
    "fund_profile": "基金概况",
    "fund_nav": "历史净值",
    "fund_holdings": "重仓持股",
}


def _module_filled(bundle: DatasetBundle, dataset: str) -> bool:
    """判断某个模块是否已有数据。

    标量模块除存在性外还检查内容完整性：一个字段大面积为空的基金概况
    和没有拉到数据几乎等价，应继续尝试补齐，而不是原样透传给前端。
    """
    value = getattr(bundle, dataset, None)
    if not value:
        return False
    if dataset == "fund_profile":
        return value.has_core
    return True


def _merge(
    bundle: DatasetBundle, extra: DatasetBundle, datasets: list[str]
) -> list[str]:
    """把 ``extra`` 中有内容的模块合并进 ``bundle``，返回实际补上的模块名。"""
    filled: list[str] = []
    for dataset in datasets:
        value = getattr(extra, dataset, None)
        if not value:
            continue
        if dataset == "fund_profile" and not value.has_core:
            continue
        setattr(bundle, dataset, value)
        filled.append(dataset)
    if filled and not bundle.name and extra.name:
        bundle.name = extra.name
    return filled


registry = AdapterRegistry()

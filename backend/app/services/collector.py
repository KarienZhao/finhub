"""分析编排：建任务 → 读缓存 / 调适配器 → 落库 → 跑分析 → 更新任务状态。"""
from __future__ import annotations

import logging
from typing import Any

from ..adapters.base import FetchContext
from ..adapters.registry import _DATASET_LABELS, registry
from ..core.config import settings
from ..core.database import db_session, row_to_dict
from ..models.schemas import (
    FUND_DATASETS,
    STOCK_DATASETS,
    AnalyzeRequest,
    DatasetBundle,
)
from . import analyzer, store

logger = logging.getLogger(__name__)

# 时效敏感模块：每次查询都强制重新采集，避免财报 / 公告 / 资讯更新不及时导致误判。
# 财务分析由这三类数据计算而来，只要它们是最新的，分析结果自然同步刷新。
# 行情、K线、基金净值等慢变或高成本模块仍走缓存，兼顾时效与限流。
FRESH_ON_QUERY: tuple[str, ...] = (
    "reports",      # 年报 / 公告
    "balance",      # 资产负债表
    "income",       # 利润表
    "cashflow",     # 现金流量表
    "indicators",   # 业绩指标（财务分析依赖）
    "news",         # 财经资讯
)


def create_job(asset_type: str, code: str, name: str = "") -> int:
    """创建一条 pending 状态的分析任务。"""
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO jobs (asset_type, code, name, status) VALUES (?, ?, ?, 'pending')",
            (asset_type, code, name),
        )
        return int(cur.lastrowid or 0)


def finish_job(
    job_id: int, *, status: str, total: int, message: str = "", source_name: str = ""
) -> None:
    """更新任务终态。"""
    with db_session() as conn:
        conn.execute(
            """
            UPDATE jobs
               SET status = ?,
                   total = ?,
                   message = ?,
                   source_name = COALESCE(NULLIF(?, ''), source_name),
                   finished_at = datetime('now', 'localtime')
             WHERE id = ?
            """,
            (status, total, message, source_name, job_id),
        )


def get_job(job_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return row_to_dict(row)


def count_jobs() -> int:
    with db_session() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()
    return int(row["n"] if row else 0)


def list_jobs(limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
    return [row_to_dict(row) or {} for row in rows]


def clear_jobs() -> int:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM jobs")
    return int(cur.rowcount or 0)


def _module_count(bundle: DatasetBundle) -> int:
    """统计本次实际拿到内容的模块数。"""
    return sum(
        1
        for value in (
            bundle.quote,
            bundle.kline,
            bundle.indicators,
            bundle.balance,
            bundle.income,
            bundle.cashflow,
            bundle.reports,
            bundle.news,
            bundle.fund_profile,
            bundle.fund_nav,
            bundle.fund_holdings,
        )
        if value
    )


def _missing_modules(bundle: DatasetBundle, datasets: tuple[str, ...]) -> list[str]:
    """缓存里缺失（拉取失败或已过期）的模块。

    判断到内容级别：残缺的基金概况（名称 / 规模字段大面积为空）和净值点
    过少的基金净值都视为缺失，避免残缺缓存被长期命中导致页面一直空白。
    """
    missing: list[str] = []
    for dataset in datasets:
        value = getattr(bundle, dataset, None)
        if not value:
            missing.append(dataset)
        elif dataset == "fund_profile" and not value.has_core:
            missing.append(dataset)
        elif dataset == "fund_nav" and len(value) < 40:
            missing.append(dataset)
    return missing


def _merge_modules(bundle: DatasetBundle, extra: DatasetBundle, datasets: list[str]) -> list[str]:
    """把补采结果并入缓存包，返回实际补上的模块。"""
    filled: list[str] = []
    for dataset in datasets:
        value = getattr(extra, dataset, None)
        if not value:
            continue
        if dataset == "fund_profile" and not value.has_core:
            continue
        setattr(bundle, dataset, value)
        bundle.module_sources[dataset] = extra.module_sources.get(
            dataset, extra.source_name
        )
        filled.append(dataset)
    return filled


async def run_analyze(
    req: AnalyzeRequest, resolved_name: str = ""
) -> dict[str, Any]:
    """执行一次完整分析，返回给前端的响应体。"""
    code = req.code.strip()
    datasets = FUND_DATASETS if req.asset_type == "fund" else STOCK_DATASETS
    periods = min(req.periods, settings.MAX_PERIODS)
    job_id = create_job(req.asset_type, code, resolved_name)

    bundle: DatasetBundle | None = None
    cached_at = ""
    from_cache = False

    if not req.refresh:
        bundle, cached_at = store.load_bundle(req.asset_type, code)
        from_cache = bundle is not None

    try:
        if bundle is not None:
            # 时效敏感模块每次查询都重新采集：先从缓存副本中剥离这些模块，
            # 让下面的补采流程强制重新拉最新数据。行情 / K线 / 净值等仍走缓存。
            refreshed = [d for d in FRESH_ON_QUERY if d in datasets and getattr(bundle, d, None)]
            if refreshed:
                for dataset in refreshed:
                    # indicators / balance / income / cashflow / news / reports 均为列表字段
                    setattr(bundle, dataset, [])
                    bundle.module_sources.pop(dataset, None)
                logger.info("本次查询强制刷新时效模块 %s", refreshed)

            # 缓存可能只包含部分模块（上次某些模块拉取失败，或该模块的快照已过期）。
            # 直接返回残缺快照会让页面一直显示「暂无行情」，所以这里按模块补采。
            missing = _missing_modules(bundle, datasets)
            if missing:
                logger.info("需补采模块 %s（其中主动刷新：%s）", missing, refreshed)
                extra = await registry.collect(
                    FetchContext(
                        asset_type=req.asset_type,
                        code=code,
                        periods=periods,
                        datasets=tuple(missing),
                    )
                )
                filled = _merge_modules(bundle, extra, missing)
                still_missing = [d for d in missing if d not in filled]
                notes = []
                for d in filled:
                    label = _DATASET_LABELS.get(d, d)
                    notes.append(
                        f"{label} 已更新" if d in refreshed else f"缓存缺少 {label}，已重新采集"
                    )
                notes += [
                    f"{_DATASET_LABELS.get(d, d)} 暂不可用" for d in still_missing
                ]
                notes += [note for note in extra.notes if note not in notes]
                bundle.notes = notes
                if not bundle.name and extra.name:
                    bundle.name = extra.name
                store.save_bundle(bundle)
                if extra.news:
                    store.upsert_news(extra.news, req.asset_type, code)
                from_cache = False
                cached_at = ""
        else:
            bundle = await registry.collect(
                FetchContext(
                    asset_type=req.asset_type,
                    code=code,
                    periods=periods,
                    datasets=datasets,
                )
            )
            store.save_bundle(bundle)
            if bundle.news:
                store.upsert_news(bundle.news, req.asset_type, code)
    except Exception as exc:  # noqa: BLE001
        logger.exception("分析任务 %s 失败", job_id)
        finish_job(job_id, status="failed", total=0, message=str(exc))
        raise

    analysis = (
        analyzer.analyze_fund(bundle)
        if req.asset_type == "fund"
        else analyzer.analyze_stock(bundle)
    )

    modules = _module_count(bundle)
    status = "success" if modules else "empty"
    message = "；".join(bundle.notes)
    finish_job(
        job_id,
        status=status,
        total=modules,
        message=message,
        source_name=bundle.source_name,
    )

    return {
        "job_id": job_id,
        "asset_type": req.asset_type,
        "code": code,
        "name": bundle.name or resolved_name,
        "source_name": bundle.source_name,
        "is_demo": bundle.source_name == "内置演示数据",
        "from_cache": from_cache,
        "cached_at": cached_at,
        "status": status,
        "message": message,
        "notes": bundle.notes,
        "modules": modules,
        "bundle": bundle.model_dump(),
        "analysis": analysis,
    }

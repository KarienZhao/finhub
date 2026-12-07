"""REST API 路由。"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..adapters.eastmoney import STATEMENT_LABELS
from ..adapters.registry import registry
from ..models.schemas import (
    ASSET_LABELS,
    DATASET_LABELS,
    FUND_DATASETS,
    PERIOD_LABELS,
    STOCK_DATASETS,
    WATCH_STATUS_LABELS,
    AnalyzeRequest,
    AssetType,
    WatchCreate,
    WatchUpdate,
)
from ..services import collector, store, watchlist

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------- 元信息


@router.get("/meta")
async def get_meta() -> dict[str, Any]:
    """返回标的类型、数据模块、报告期选项与数据源能力清单。

    前端据此动态渲染可用模块，而不是硬编码 —— 新增一个适配器时前端无需改代码。
    """
    return {
        "asset_types": [{"key": k, "label": v} for k, v in ASSET_LABELS.items()],
        "datasets": [{"key": k, "label": v} for k, v in DATASET_LABELS.items()],
        "stock_datasets": list(STOCK_DATASETS),
        "fund_datasets": list(FUND_DATASETS),
        "periods": [{"key": k, "label": v} for k, v in PERIOD_LABELS.items()],
        "watch_statuses": [
            {"key": k, "label": v} for k, v in WATCH_STATUS_LABELS.items()
        ],
        "sources": registry.describe(),
        "statement_labels": STATEMENT_LABELS,
        "cache": store.count_snapshots(),
    }


@router.get("/sources")
async def get_sources() -> dict[str, Any]:
    """数据源状态清单。"""
    return {"sources": registry.describe(), "cache": store.count_snapshots()}


# ---------------------------------------------------------------------- 检索


@router.get("/search")
async def search(
    q: str = Query(..., min_length=1, max_length=50),
    asset_type: AssetType = "stock",
) -> dict[str, Any]:
    """按关键词 / 代码检索标的。"""
    refs = await registry.search(q, asset_type)
    return {"query": q, "asset_type": asset_type, "items": [r.model_dump() for r in refs]}


# ---------------------------------------------------------------------- 分析


@router.post("/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    """执行一次完整分析。"""
    try:
        return await collector.run_analyze(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("分析失败")
        raise HTTPException(status_code=502, detail=f"分析失败: {exc}") from exc


@router.get("/jobs")
async def get_jobs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    """分析任务历史。"""
    return {"jobs": collector.list_jobs(limit)}


@router.get("/jobs/{job_id}")
async def get_job(job_id: int) -> dict[str, Any]:
    job = collector.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@router.delete("/cache/{asset_type}/{code}")
async def clear_cache(asset_type: AssetType, code: str) -> dict[str, Any]:
    """清除某个标的的缓存快照。"""
    store.clear_bundle(asset_type, code)
    return {"ok": True}


# ---------------------------------------------------------------------- 资讯


@router.get("/news")
async def list_news(
    asset_type: AssetType = "stock",
    code: str = Query(..., min_length=1),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """查询已采集的资讯（落库后的历史）。"""
    return {"items": store.list_news(asset_type, code, limit)}


# ---------------------------------------------------------------------- 自选库


@router.post("/watchlist")
async def add_watch(body: WatchCreate) -> dict[str, Any]:
    """加入自选。"""
    return {"ok": True, "item": watchlist.add(body)}


@router.get("/watchlist")
async def list_watch(
    status: str | None = None,
    asset_type: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    items = watchlist.list_items(status=status, asset_type=asset_type, limit=limit)
    return {"items": items, "total": len(items)}


@router.get("/watchlist/{asset_type}/{code}")
async def get_watch(asset_type: str, code: str) -> dict[str, Any]:
    item = watchlist.get(asset_type, code)
    if not item:
        raise HTTPException(status_code=404, detail="该标的不在自选中")
    return item


@router.patch("/watchlist/{asset_type}/{code}")
async def patch_watch(
    asset_type: str, code: str, body: WatchUpdate
) -> dict[str, Any]:
    item = watchlist.update(
        asset_type,
        code,
        note=body.note,
        status=body.status,
        rating=body.rating,
        score=body.score,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="该标的不在自选中")
    return {"ok": True, "item": item}


@router.delete("/watchlist/{asset_type}/{code}")
async def remove_watch(asset_type: str, code: str) -> dict[str, Any]:
    if not watchlist.remove(asset_type, code):
        raise HTTPException(status_code=404, detail="该标的不在自选中")
    return {"ok": True}

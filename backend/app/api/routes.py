"""REST API 路由。"""
from __future__ import annotations

import io
import logging
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from ..adapters.base import FetchContext
from ..adapters.eastmoney import STATEMENT_LABELS
from ..adapters.registry import registry
from ..core.config import settings
from ..models.schemas import (
    ASSET_LABELS,
    DATASET_LABELS,
    FUND_DATASETS,
    PERIOD_LABELS,
    STOCK_DATASETS,
    WATCH_STATUS_LABELS,
    AnalyzeRequest,
    AssetType,
    ReportBatchDownload,
    WatchCreate,
    WatchUpdate,
)
from ..services import (
    collector,
    policy,
    recommender,
    report_download,
    resolver,
    statement_export,
    store,
    verdict,
    watchlist,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

# 全市场级别缓存有效期：榜单 6 小时，政策雷达 30 分钟
PICKS_TTL = 6 * 3600
POLICY_TTL = 1800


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
    """按关键词 / 代码检索标的（别名展开 + 去噪 + 相关度排序）。"""
    items = await resolver.search_suggest(q, asset_type)
    return {
        "query": q,
        "asset_type": asset_type,
        "items": [r.model_dump() for r in items],
    }


# ---------------------------------------------------------------------- 分析


@router.post("/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    """执行一次完整分析。输入代码、名称或常见简称均可。"""
    try:
        resolved = await resolver.resolve(req.code, req.asset_type)
        if resolved is None:
            label = "基金" if req.asset_type == "fund" else "股票"
            raise HTTPException(
                status_code=404,
                detail=f"未找到与「{req.code}」匹配的{label}，请确认名称或改用 6 位代码。",
            )
        # 用规范代码分析；记录解析得到的标准名，供标题/搜索框替换与任务历史使用
        req = req.model_copy(update={"code": resolved.code})
        result = await collector.run_analyze(req, resolved_name=resolved.name)
        result["query"] = req.code
        result["canonical_name"] = resolved.name
        result["resolve_via"] = resolved.via
        return result
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("分析失败")
        raise HTTPException(status_code=502, detail=f"分析失败: {exc}") from exc


@router.get("/jobs")
async def get_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """分析任务历史（分页）。"""
    total = collector.count_jobs()
    return {
        "jobs": collector.list_jobs(limit, offset),
        "total": total,
        "limit": limit,
        "offset": offset,
        "page": offset // limit + 1,
        "pages": max(1, (total + limit - 1) // limit),
    }


@router.delete("/jobs")
async def delete_jobs() -> dict[str, Any]:
    """清空分析任务历史（不影响缓存与分析结果）。"""
    return {"deleted": collector.clear_jobs()}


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


# ---------------------------------------------------------------------- 榜单与推荐


@router.get("/picks")
async def get_picks(refresh: bool = False) -> dict[str, Any]:
    """潜力榜 / 老牌榜 / 综合 Top5 与入场策略。

    结果按模块缓存 6 小时；``refresh=true`` 强制重新拉取全市场数据。
    """
    if not refresh:
        cached, fetched_at = store.load_market_cache("picks", PICKS_TTL)
        if cached:
            cached["from_cache"] = True
            cached["cached_at"] = fetched_at
            return cached

    try:
        payload = await recommender.build_picks()
    except Exception as exc:  # noqa: BLE001
        logger.exception("榜单生成失败")
        stale, fetched_at = store.load_market_cache("picks", 30 * 24 * 3600)
        if stale:
            stale["from_cache"] = True
            stale["cached_at"] = fetched_at
            stale["notes"] = [*stale.get("notes", []), f"最新一次生成失败：{exc}"]
            return stale
        raise HTTPException(status_code=502, detail=f"榜单生成失败：{exc}") from exc

    store.save_market_cache("picks", payload)
    payload["from_cache"] = False
    payload["cached_at"] = payload.get("generated_at", "")
    return payload


# ---------------------------------------------------------------------- 政策雷达


@router.get("/policies")
async def get_policies(refresh: bool = False) -> dict[str, Any]:
    """实时采集最新政策，并给出对股票 / 基金的影响分析。"""
    if not refresh:
        cached, fetched_at = store.load_market_cache("policies", POLICY_TTL)
        if cached:
            cached["from_cache"] = True
            cached["cached_at"] = fetched_at
            return cached

    # 影响分析需要「主题 → 代表性标的」映射，优先用榜单缓存
    picks, _ = store.load_market_cache("picks", 30 * 24 * 3600)
    theme_map = (picks or {}).get("theme_map") or []
    if not theme_map:
        try:
            picks = await recommender.build_picks()
            store.save_market_cache("picks", picks)
            theme_map = picks.get("theme_map") or []
        except Exception as exc:  # noqa: BLE001
            logger.warning("主题映射生成失败，政策影响分析将缺少标的：%s", exc)

    try:
        payload = await policy.collect_policies(theme_map)
    except Exception as exc:  # noqa: BLE001
        logger.exception("政策采集失败")
        raise HTTPException(status_code=502, detail=f"政策采集失败：{exc}") from exc

    store.save_market_cache("policies", payload)
    payload["from_cache"] = False
    payload["cached_at"] = payload.get("generated_at", "")
    return payload


# ---------------------------------------------------------------------- 买入评估


@router.post("/verdict")
async def post_verdict(
    asset_type: AssetType = "stock",
    code: str = Query(..., min_length=1, max_length=40),
) -> dict[str, Any]:
    """输入代码、名称或常见简称，返回「是否值得买」的规则化评估。"""
    raw = code.strip()
    label = "基金" if asset_type == "fund" else "股票"
    try:
        resolved = await resolver.resolve(raw, asset_type)
        if resolved is None:
            raise HTTPException(
                status_code=404,
                detail=f"未找到与「{raw}」匹配的{label}，请确认名称或改用 6 位代码。",
            )
        return await verdict.build_verdict(asset_type, resolved.code)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("买入评估失败")
        raise HTTPException(status_code=502, detail=f"买入评估失败：{exc}") from exc


# ---------------------------------------------------------------------- PDF 下载


@router.get("/report/download")
async def download_report(
    art_code: str = Query(..., min_length=1, max_length=64),
    name: str = Query(default="", max_length=200),
) -> Any:
    """下载单份公告 PDF（服务端流式代理，带规范文件名）。"""
    try:
        filename = report_download.clean_filename(name, art_code)
        return await report_download.stream_pdf(art_code, filename)
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=404, detail=f"PDF 下载失败：{exc}") from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("PDF 下载失败")
        raise HTTPException(status_code=502, detail=f"PDF 下载失败：{exc}") from exc


@router.post("/report/download/batch")
async def download_reports_batch(req: ReportBatchDownload) -> Any:
    """批量下载公告 PDF，打包成 zip。"""
    try:
        payload = await report_download.build_zip([i.model_dump() for i in req.items])
        from urllib.parse import quote

        fname = quote(f"finhub_reports_{len(req.items)}.pdf.zip")
        return StreamingResponse(
            iter([payload]),
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("批量下载失败")
        raise HTTPException(status_code=502, detail=f"批量下载失败：{exc}") from exc


# ---------------------------------------------------------------------- 三大报表 Excel


@router.get("/statements/export")
async def export_statements(
    code: str = Query(..., min_length=1, max_length=40),
    asset_type: AssetType = "stock",
    period: str = Query("annual", pattern="^(annual|all)$"),
) -> Any:
    """把三大报表导出为 Excel（资产负债表 / 利润表 / 现金流量表三个工作表）。"""
    if asset_type != "stock":
        raise HTTPException(status_code=400, detail="三大报表目前仅支持股票。")

    resolved = await resolver.resolve(code.strip(), asset_type)
    if resolved is None:
        raise HTTPException(
            status_code=404,
            detail=f"未找到与「{code}」匹配的股票，请确认名称或改用 6 位代码。",
        )

    wanted = ("balance", "income", "cashflow")
    # 财报变动较慢，导出时容忍较旧的缓存；缺哪个模块就只补哪个模块
    bundle, _ = store.load_bundle(asset_type, resolved.code, ttl=7 * 24 * 3600)
    missing = [module for module in wanted if not (bundle and getattr(bundle, module))]
    if missing:
        try:
            extra = await registry.collect(
                FetchContext(
                    asset_type=asset_type,
                    code=resolved.code,
                    periods=settings.MAX_PERIODS,
                    datasets=tuple(missing),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("报表导出补采失败：%s", exc)
            extra = None
        if extra is not None:
            if bundle is None:
                bundle = extra
            else:
                for module in missing:
                    setattr(bundle, module, getattr(extra, module, []))
                if not bundle.name and extra.name:
                    bundle.name = extra.name
            if any(getattr(bundle, module) for module in wanted):
                store.save_bundle(bundle)

    if bundle is None or not any(getattr(bundle, module) for module in wanted):
        raise HTTPException(status_code=404, detail="暂无三大报表数据，请先分析该标的或稍后重试。")

    # 与「买入评估」一致：演示数据是虚构的，不导出成看似真实的财报文件
    if statement_export.is_demo(bundle):
        raise HTTPException(
            status_code=404,
            detail="该标的没有可用的真实财报数据（当前为演示数据），无法导出报表。",
        )

    try:
        payload = statement_export.build_workbook(bundle, period)
    except Exception as exc:  # noqa: BLE001
        logger.exception("三大报表 Excel 生成失败")
        raise HTTPException(status_code=502, detail=f"Excel 生成失败：{exc}") from exc

    filename = quote(statement_export.export_filename(resolved.name, resolved.code))
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ---------------------------------------------------------------------- 比率明细 Excel


@router.get("/analysis/export")
async def export_analysis(
    code: str = Query(..., min_length=1, max_length=40),
    asset_type: AssetType = "stock",
) -> Any:
    """导出财务分析的多期比率明细 Excel（含每个指标的含义说明）。"""
    if asset_type != "stock":
        raise HTTPException(status_code=400, detail="比率明细目前仅支持股票。")

    resolved = await resolver.resolve(code.strip(), asset_type)
    if resolved is None:
        raise HTTPException(
            status_code=404,
            detail=f"未找到与「{code}」匹配的股票，请确认名称或改用 6 位代码。",
        )

    wanted = ("balance", "income", "cashflow", "indicators")
    bundle, _ = store.load_bundle(asset_type, resolved.code, ttl=7 * 24 * 3600)
    missing = [module for module in wanted if not (bundle and getattr(bundle, module))]
    if missing:
        try:
            extra = await registry.collect(
                FetchContext(
                    asset_type=asset_type,
                    code=resolved.code,
                    periods=settings.MAX_PERIODS,
                    datasets=tuple(missing),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("比率导出补采失败：%s", exc)
            extra = None
        if extra is not None:
            if bundle is None:
                bundle = extra
            else:
                for module in missing:
                    setattr(bundle, module, getattr(extra, module, []))
                if not bundle.name and extra.name:
                    bundle.name = extra.name
            if any(getattr(bundle, module) for module in wanted):
                store.save_bundle(bundle)

    if bundle is None or not any(getattr(bundle, module) for module in wanted):
        raise HTTPException(status_code=404, detail="暂无财务分析数据，请先分析该标的或稍后重试。")
    if statement_export.is_demo(bundle):
        raise HTTPException(
            status_code=404,
            detail="该标的没有可用的真实财务数据（当前为演示数据），无法导出。",
        )

    from ..services import analyzer

    try:
        analysis = analyzer.analyze_stock(bundle)
    except Exception as exc:  # noqa: BLE001
        logger.exception("财务分析计算失败")
        raise HTTPException(status_code=502, detail=f"财务分析计算失败：{exc}") from exc
    series = analysis.get("series") or []
    if not series:
        raise HTTPException(status_code=404, detail="暂无可导出的比率明细。")

    display = resolved.name or bundle.name or resolved.code
    if display != resolved.code:
        display = f"{display}（{resolved.code}）"
    try:
        payload = statement_export.build_ratio_workbook(
            series, display, bundle.source_name
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("比率明细 Excel 生成失败")
        raise HTTPException(status_code=502, detail=f"Excel 生成失败：{exc}") from exc

    filename = quote(statement_export.ratio_export_filename(resolved.name, resolved.code))
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )

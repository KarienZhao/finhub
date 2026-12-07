"""存储服务：数据快照缓存、资讯落库。

上游接口普遍有频率限制，因此每次分析的结果按「标的 + 模块」缓存到本地
SQLite。默认缓存 30 分钟（``FINHUB_CACHE_TTL``），前端点「强制刷新」
可绕过缓存。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from ..core.config import settings
from ..core.database import db_session, row_to_dict
from ..models.schemas import DatasetBundle, NewsItem

# 模块名 → DatasetBundle 字段名
MODULE_FIELDS: dict[str, str] = {
    "quote": "quote",
    "kline": "kline",
    "indicators": "indicators",
    "balance": "balance",
    "income": "income",
    "cashflow": "cashflow",
    "reports": "reports",
    "news": "news",
    "fund_profile": "fund_profile",
    "fund_nav": "fund_nav",
    "fund_holdings": "fund_holdings",
}

# 标量字段（其余为列表字段）
SCALAR_MODULES = {"quote", "fund_profile"}


def save_bundle(bundle: DatasetBundle) -> None:
    """把一个数据包按模块写入快照表。"""
    rows: list[tuple[str, Any]] = []
    for module, field in MODULE_FIELDS.items():
        value = getattr(bundle, field, None)
        if value is None:
            continue
        if isinstance(value, list) and not value:
            continue
        payload = (
            [item.model_dump() for item in value] if isinstance(value, list) else value.model_dump()
        )
        rows.append((module, payload))

    # 标量元信息（名称、持仓报告期、模块来源）单独存一行，避免读缓存时丢失
    rows.append(
        (
            "meta",
            {
                "name": bundle.name,
                "holdings_report": bundle.holdings_report,
                "module_sources": bundle.module_sources,
            },
        )
    )

    if not rows:
        return

    sql = """
        INSERT INTO snapshots (asset_type, code, dataset, source_name, payload, fetched_at)
        VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'))
        ON CONFLICT(asset_type, code, dataset) DO UPDATE SET
            source_name = excluded.source_name,
            payload     = excluded.payload,
            fetched_at  = excluded.fetched_at
    """
    with db_session() as conn:
        for module, payload in rows:
            conn.execute(
                sql,
                (
                    bundle.asset_type,
                    bundle.code,
                    module,
                    bundle.source_name,
                    json.dumps(payload, ensure_ascii=False, default=str),
                ),
            )


def load_bundle(
    asset_type: str, code: str, ttl: int | None = None
) -> tuple[DatasetBundle | None, str]:
    """读取缓存的数据包。返回 ``(数据包, 缓存时间)``。"""
    ttl = settings.CACHE_TTL if ttl is None else ttl
    cutoff = (datetime.now() - timedelta(seconds=ttl)).strftime("%Y-%m-%d %H:%M:%S")

    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT dataset, source_name, payload, fetched_at
              FROM snapshots
             WHERE asset_type = ? AND code = ? AND fetched_at >= ?
            """,
            (asset_type, code, cutoff),
        ).fetchall()

    if not rows:
        return None, ""

    fields: dict[str, Any] = {}
    meta: dict[str, Any] = {}
    source_name = ""
    fetched_at = ""
    for row in rows:
        dataset = row["dataset"]
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        source_name = source_name or row["source_name"]
        fetched_at = max(fetched_at, row["fetched_at"] or "")
        if dataset == "meta":
            if isinstance(payload, dict):
                meta = payload
            continue
        field = MODULE_FIELDS.get(dataset)
        if not field:
            continue
        fields[field] = payload

    if not fields:
        return None, ""

    bundle = DatasetBundle(
        asset_type=asset_type,  # type: ignore[arg-type]
        code=code,
        source_name=source_name,
        **fields,
    )
    # 还原元信息；老缓存没有 meta 行时从行情 / 基金概况里兜底取名称
    bundle.name = str(meta.get("name") or "")
    bundle.holdings_report = str(meta.get("holdings_report") or "")
    module_sources = meta.get("module_sources")
    if isinstance(module_sources, dict):
        bundle.module_sources = {str(k): str(v) for k, v in module_sources.items()}
    if not bundle.name:
        if bundle.quote and bundle.quote.name:
            bundle.name = bundle.quote.name
        elif bundle.fund_profile and bundle.fund_profile.name:
            bundle.name = bundle.fund_profile.name
    return bundle, fetched_at


def clear_bundle(asset_type: str, code: str) -> None:
    """清除某个标的的缓存。"""
    with db_session() as conn:
        conn.execute(
            "DELETE FROM snapshots WHERE asset_type = ? AND code = ?", (asset_type, code)
        )


def upsert_news(items: list[NewsItem], asset_type: str, code: str) -> int:
    """资讯去重落库，返回写入条数。"""
    if not items:
        return 0
    sql = """
        INSERT INTO news (
            asset_type, code, external_id, title, summary, media_name, url,
            published_at, source_name
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(asset_type, code, external_id) DO UPDATE SET
            title        = excluded.title,
            summary      = excluded.summary,
            media_name   = excluded.media_name,
            url          = excluded.url,
            published_at = excluded.published_at,
            source_name  = excluded.source_name
    """
    with db_session() as conn:
        for item in items:
            conn.execute(
                sql,
                (
                    asset_type,
                    code,
                    item.external_id,
                    item.title,
                    item.summary,
                    item.media_name,
                    item.url,
                    item.published_at,
                    item.source_name,
                ),
            )
    return len(items)


def list_news(asset_type: str, code: str, limit: int = 50) -> list[dict[str, Any]]:
    """查询某个标的已采集的资讯。"""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM news
             WHERE asset_type = ? AND code = ?
             ORDER BY published_at DESC, id DESC
             LIMIT ?
            """,
            (asset_type, code, limit),
        ).fetchall()
    return [row_to_dict(row) or {} for row in rows]


def count_snapshots() -> dict[str, Any]:
    """缓存概览，用于「数据源」面板。"""
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS total, MAX(fetched_at) AS latest
              FROM snapshots WHERE dataset != 'meta'
            """
        ).fetchone()
    return {
        "total": int(row["total"]) if row else 0,
        "latest": row["latest"] if row else "",
    }


# ---------------------------------------------------------------------- 榜单 / 政策缓存

# 复用 snapshots 表：asset_type='market'，code 为缓存键，dataset 区分内容类型
MARKET_ASSET = "market"


def save_market_cache(key: str, payload: dict[str, Any]) -> None:
    """写入一份全市场级别的缓存（榜单、政策雷达）。"""
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO snapshots (asset_type, code, dataset, source_name, payload, fetched_at)
            VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'))
            ON CONFLICT(asset_type, code, dataset) DO UPDATE SET
                source_name = excluded.source_name,
                payload     = excluded.payload,
                fetched_at  = excluded.fetched_at
            """,
            (
                MARKET_ASSET,
                key,
                key,
                payload.get("source_name", ""),
                json.dumps(payload, ensure_ascii=False, default=str),
            ),
        )


def load_market_cache(key: str, ttl: int) -> tuple[dict[str, Any] | None, str]:
    """读取全市场级别缓存，返回 ``(内容, 缓存时间)``。"""
    cutoff = (datetime.now() - timedelta(seconds=ttl)).strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT payload, fetched_at FROM snapshots
             WHERE asset_type = ? AND code = ? AND dataset = ? AND fetched_at >= ?
            """,
            (MARKET_ASSET, key, key, cutoff),
        ).fetchone()
    if not row:
        return None, ""
    try:
        return json.loads(row["payload"]), row["fetched_at"] or ""
    except (TypeError, ValueError):
        return None, ""

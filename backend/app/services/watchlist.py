"""自选与研判库。

对应 content-hub 的「选题库」：分析完的标的可以一键沉淀，
支持备注、评级与状态流转（观察中 / 研究中 / 已持有 / 已放弃）。
"""
from __future__ import annotations

from typing import Any

from ..core.database import db_session, row_to_dict
from ..models.schemas import WATCH_STATUS_LABELS, WatchCreate


def add(body: WatchCreate) -> dict[str, Any]:
    """加入自选；已存在时更新名称与备注。"""
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO watchlist (asset_type, code, name, note, rating, score)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(asset_type, code) DO UPDATE SET
                name       = excluded.name,
                note       = CASE WHEN excluded.note = '' THEN watchlist.note ELSE excluded.note END,
                rating     = CASE WHEN excluded.rating = '' THEN watchlist.rating ELSE excluded.rating END,
                score      = CASE WHEN excluded.score = 0 THEN watchlist.score ELSE excluded.score END,
                updated_at = datetime('now', 'localtime')
            """,
            (
                body.asset_type,
                body.code,
                body.name,
                body.note,
                body.rating,
                body.score,
            ),
        )
        row = conn.execute(
            "SELECT * FROM watchlist WHERE asset_type = ? AND code = ?",
            (body.asset_type, body.code),
        ).fetchone()
    return _decorate(row_to_dict(row) or {})


def update(
    asset_type: str,
    code: str,
    *,
    note: str | None = None,
    status: str | None = None,
    rating: str | None = None,
    score: float | None = None,
) -> dict[str, Any] | None:
    """更新自选条目。"""
    sets: list[str] = []
    params: list[Any] = []
    if note is not None:
        sets.append("note = ?")
        params.append(note)
    if status is not None:
        sets.append("status = ?")
        params.append(status)
    if rating is not None:
        sets.append("rating = ?")
        params.append(rating)
    if score is not None:
        sets.append("score = ?")
        params.append(score)
    if not sets:
        return get(asset_type, code)

    sets.append("updated_at = datetime('now', 'localtime')")
    params.extend([asset_type, code])

    with db_session() as conn:
        conn.execute(
            f"UPDATE watchlist SET {', '.join(sets)} WHERE asset_type = ? AND code = ?",
            params,
        )
        row = conn.execute(
            "SELECT * FROM watchlist WHERE asset_type = ? AND code = ?",
            (asset_type, code),
        ).fetchone()
    return _decorate(row_to_dict(row))


def remove(asset_type: str, code: str) -> bool:
    """移出自选。"""
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM watchlist WHERE asset_type = ? AND code = ?", (asset_type, code)
        )
        return cur.rowcount > 0


def get(asset_type: str, code: str) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM watchlist WHERE asset_type = ? AND code = ?",
            (asset_type, code),
        ).fetchone()
    return _decorate(row_to_dict(row))


def list_items(
    *, status: str | None = None, asset_type: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if status:
        where.append("status = ?")
        params.append(status)
    if asset_type:
        where.append("asset_type = ?")
        params.append(asset_type)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    params.append(limit)

    with db_session() as conn:
        rows = conn.execute(
            f"SELECT * FROM watchlist {where_sql} ORDER BY updated_at DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    return [_decorate(row_to_dict(row) or {}) for row in rows]


def _decorate(data: dict[str, Any] | None) -> dict[str, Any]:
    if not data:
        return {}
    data["status_label"] = WATCH_STATUS_LABELS.get(data.get("status", ""), "")
    return data

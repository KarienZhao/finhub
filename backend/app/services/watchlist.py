"""自选与研判库。

对应 content-hub 的「选题库」：分析完的标的可以一键沉淀，
支持备注、评级与状态流转（观察中 / 研究中 / 已持有 / 已放弃）。
支持导出/导入 JSON 快照，便于把本地自选纳入 GitHub 版本化管理。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ..core.config import BASE_DIR
from ..core.database import db_session, row_to_dict
from ..models.schemas import WATCH_STATUS_LABELS, WatchCreate

# 版本化的自选快照文件（纳入 Git，便于跨设备同步与回退）
WATCHLIST_FILE = BASE_DIR / "data" / "watchlist.json"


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


def export_snapshot() -> dict[str, Any]:
    """把全部自选导出成可版本化的快照结构（不含运行态字段）。"""
    items = list_items(limit=10000)
    clean = [
        {
            "asset_type": item.get("asset_type", "stock"),
            "code": item.get("code", ""),
            "name": item.get("name", ""),
            "note": item.get("note", ""),
            "rating": item.get("rating", ""),
            "score": item.get("score", 0),
            "status": item.get("status", "watching"),
        }
        for item in items
        if item.get("code")
    ]
    return {
        "version": 1,
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(clean),
        "items": clean,
    }


def save_snapshot(path: Any = None) -> dict[str, Any]:
    """把当前自选写成本地 JSON 文件（供 Git 跟踪）。"""
    import json

    target = path or WATCHLIST_FILE
    snapshot = export_snapshot()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return snapshot


def load_snapshot(path: Any = None) -> dict[str, Any]:
    """读取仓库内的自选快照文件。"""
    import json

    target = path or WATCHLIST_FILE
    if not target.exists():
        return {"version": 1, "exported_at": "", "count": 0, "items": []}
    return json.loads(target.read_text(encoding="utf-8"))


def import_items(items: list[dict[str, Any]]) -> int:
    """从快照批量导入自选（幂等：已存在则更新）。返回处理条数。"""
    count = 0
    for raw in items:
        code = str(raw.get("code") or "").strip()
        if not code or len(code) > 20:
            continue
        body = WatchCreate(
            asset_type="fund" if raw.get("asset_type") == "fund" else "stock",
            code=code,
            name=str(raw.get("name") or "")[:100],
            note=str(raw.get("note") or "")[:2000],
            rating=str(raw.get("rating") or "")[:10],
            score=float(raw.get("score") or 0),
        )
        add(body)
        status = str(raw.get("status") or "").strip()
        if status:
            update(body.asset_type, code, status=status[:30])
        count += 1
    return count


def _decorate(data: dict[str, Any] | None) -> dict[str, Any]:
    if not data:
        return {}
    data["status_label"] = WATCH_STATUS_LABELS.get(data.get("status", ""), "")
    return data

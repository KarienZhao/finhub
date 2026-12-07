"""SQLite 连接与表结构初始化。

刻意不引入 ORM：与 content-hub 一致，原生 SQL + sqlite3 足够清晰，
也方便后续替换为 PostgreSQL。
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

from .config import settings

_init_lock = threading.Lock()
_initialized = False

SCHEMA = """
-- 数据快照：把上游拉到的归一化数据按「标的 + 模块」缓存一份
CREATE TABLE IF NOT EXISTS snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_type  TEXT NOT NULL,
    code        TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL DEFAULT '{}',
    fetched_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(asset_type, code, dataset)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_key ON snapshots(asset_type, code);

-- 自选与研判库（对应 content-hub 的「选题库」）
CREATE TABLE IF NOT EXISTS watchlist (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_type  TEXT NOT NULL,
    code        TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'watching',
    rating      TEXT NOT NULL DEFAULT '',
    score       REAL NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(asset_type, code)
);

CREATE INDEX IF NOT EXISTS idx_watchlist_created ON watchlist(created_at DESC);

-- 分析任务（用于前端展示历史与排查）
CREATE TABLE IF NOT EXISTS jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_type   TEXT NOT NULL,
    code         TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    source_name  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',
    total        INTEGER NOT NULL DEFAULT 0,
    message      TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    finished_at  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);

-- 采集到的资讯（网页财经内容），去重后落库
CREATE TABLE IF NOT EXISTS news (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_type   TEXT NOT NULL,
    code         TEXT NOT NULL,
    external_id  TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    summary      TEXT NOT NULL DEFAULT '',
    media_name   TEXT NOT NULL DEFAULT '',
    url          TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    source_name  TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(asset_type, code, external_id)
);

CREATE INDEX IF NOT EXISTS idx_news_code ON news(asset_type, code);
"""


def get_connection() -> sqlite3.Connection:
    """获取一个配置好的 SQLite 连接。"""
    conn = sqlite3.connect(str(settings.DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """事务性会话：正常提交，异常回滚。"""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """幂等地初始化表结构。"""
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        with db_session() as conn:
            conn.executescript(SCHEMA)
        _initialized = True


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    """sqlite3.Row → dict。"""
    if row is None:
        return None
    return dict(row)

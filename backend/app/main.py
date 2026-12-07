"""FastAPI 应用入口。

启动：
    cd backend && uvicorn app.main:app --reload --port 8100
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .adapters.registry import registry
from .api.routes import router as api_router
from .core.config import FRONTEND_DIR, settings
from .core.database import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时建表，退出时释放适配器资源。"""
    init_db()
    configured = [s["label"] for s in registry.describe() if s["configured"]]
    logger.info("数据源就绪: %s", "、".join(configured) or "无")
    yield
    await registry.close()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    description=(
        "基金与股票研判中心 —— 基于年报、财报与公开财经内容的模块化分析平台。"
        "数据源采用可插拔适配器架构，仅使用公开网页数据接口与已授权第三方 API。"
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.VERSION}


# ---------------------------------------------------------------------- 前端静态资源

if FRONTEND_DIR.exists():
    app.mount(
        "/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static"
    )

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))

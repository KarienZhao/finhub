"""全局配置。

所有配置项均可通过环境变量覆盖，便于 Docker / CI 部署。
与 content-hub 保持一致的约定：配置集中在 core/config.py，
数据目录默认落在 backend/data。
"""
from __future__ import annotations

import os
from pathlib import Path

# 项目根目录。config.py 位于 backend/app/core/ 下，向上三层即仓库根。
BASE_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"
# 自动加载仓库根目录的 .env（已被 .gitignore 忽略，适合放 Tushare token 等密钥）。
# 兼容未安装 python-dotenv 的环境：缺失时退化为纯环境变量读取，不影响启动。
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env", override=False)
except ImportError:  # pragma: no cover - 依赖可选
    pass
DATA_DIR = Path(os.getenv("FINHUB_DATA_DIR", str(BACKEND_DIR / "data")))


class Settings:
    """应用配置。"""

    APP_NAME: str = "FinHub · 基金与股票研判中心"
    VERSION: str = "0.1.0"

    HOST: str = os.getenv("FINHUB_HOST", "127.0.0.1")
    PORT: int = int(os.getenv("FINHUB_PORT", "8100"))

    # SQLite 数据库路径
    DB_PATH: Path = DATA_DIR / "finhub.db"

    # 东方财富公开接口（无需凭据）。仅调用其公开网页/数据接口，不做逆向签名。
    EM_BASE_URL: str = os.getenv(
        "FINHUB_EM_BASE_URL", "https://push2.eastmoney.com"
    ).rstrip("/")
    EM_HIS_URL: str = os.getenv(
        "FINHUB_EM_HIS_URL", "https://push2his.eastmoney.com"
    ).rstrip("/")
    EM_DATA_URL: str = os.getenv(
        "FINHUB_EM_DATA_URL", "https://datacenter-web.eastmoney.com"
    ).rstrip("/")
    EM_FUND_URL: str = os.getenv(
        "FINHUB_EM_FUND_URL", "https://api.fund.eastmoney.com"
    ).rstrip("/")
    EM_TIMEOUT: float = float(os.getenv("FINHUB_EM_TIMEOUT", "20"))

    # Tushare 授权数据源（可选）。未配置 token 时该数据源自动标记为不可用。
    TUSHARE_TOKEN: str = os.getenv("TUSHARE_TOKEN", "").strip()
    TUSHARE_API_URL: str = os.getenv(
        "TUSHARE_API_URL", "https://api.tushare.pro"
    ).rstrip("/")

    # 大模型（可选，默认智谱 GLM，OpenAI 兼容接口）：用于「智能问答」把采集到的信息
    # 组织成自然语言回答，并给出「因果推断说明」。未配置 key 时自动降级为规则摘要，模块仍可用。
    # 默认智谱免费版：国内直连、无需信用卡。glm-4.5-air 有 2000 万 tokens 免费额度、能力强；
    # 完全免费的快模可换 glm-4.7-flash / glm-4-flash（200K 上下文，1 并发）。
    # 也可用任何 OpenAI 兼容服务（OpenAI / DeepSeek / 通义等），改 BASE_URL 与 MODEL 即可。
    # key 只放本地 .env，绝不入库。
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
    LLM_BASE_URL: str = os.getenv(
        "LLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4"
    ).rstrip("/")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "glm-4.5-air")
    LLM_TIMEOUT: float = float(os.getenv("LLM_TIMEOUT", "60"))

    # 单次分析拉取的报表期数上限
    DEFAULT_PERIODS: int = int(os.getenv("FINHUB_DEFAULT_PERIODS", "24"))
    MAX_PERIODS: int = int(os.getenv("FINHUB_MAX_PERIODS", "60"))

    # 数据快照缓存有效期（秒）。默认 30 分钟，避免频繁打上游接口。
    CACHE_TTL: int = int(os.getenv("FINHUB_CACHE_TTL", "1800"))

    # 分析任务超时（秒）
    JOB_TIMEOUT: float = float(os.getenv("FINHUB_JOB_TIMEOUT", "60"))

    # HTTP 客户端 UA。公开接口对 UA 敏感，缺失时可能被拒。
    USER_AGENT: str = os.getenv(
        "FINHUB_USER_AGENT",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    )


settings = Settings()

DATA_DIR.mkdir(parents=True, exist_ok=True)

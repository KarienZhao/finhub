"""数据源适配器基类。

设计原则（与 content-hub 保持一致）
------------------------------------
1. **能力声明式**：每个适配器通过 ``capability`` 声明自己支持哪些标的类型、
   哪些数据模块、是否需要凭据。前端据此动态渲染可用模块，而不是硬编码。
2. **统一契约**：``fetch()`` 必须返回 ``DatasetBundle``，屏蔽上游差异。
3. **失败不炸**：适配器内部异常由 Registry 捕获并降级，不影响其它数据源。
4. **合规优先**：只允许使用「公开网页数据接口」或「已获授权的第三方 API」。
   任何需要逆向签名、抓包、绕过风控的方案都不进入本仓库。
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field

from ..models.schemas import AssetType, DatasetBundle, SecurityRef


@dataclass(frozen=True)
class Capability:
    """适配器能力声明。"""

    name: str  # 适配器唯一标识
    label: str  # 展示名
    asset_types: tuple[str, ...]  # 支持的标的类型
    datasets: tuple[str, ...]  # 支持的数据模块
    supports_search: bool = False  # 是否支持标的检索
    requires_credential: bool = False  # 是否需要 API Key
    credential_env: str = ""  # 凭据所在环境变量名
    description: str = ""
    priority: int = 0  # 数值越大越优先使用
    is_demo: bool = False  # 是否为演示数据源（前端会显著标注）


@dataclass
class FetchContext:
    """一次分析的上下文。"""

    asset_type: AssetType
    code: str
    periods: int = 24
    datasets: tuple[str, ...] = ()
    extra: dict = field(default_factory=dict)


class SourceAdapter(abc.ABC):
    """数据源适配器抽象基类。"""

    capability: Capability

    @property
    def name(self) -> str:
        return self.capability.name

    def is_configured(self) -> tuple[bool, str]:
        """检查凭据是否就绪。返回 (是否可用, 原因)。"""
        return True, ""

    def supports(self, asset_type: str, dataset: str = "") -> bool:
        """是否支持指定标的类型与数据模块。"""
        cap = self.capability
        if asset_type not in cap.asset_types:
            return False
        return not dataset or dataset in cap.datasets

    @abc.abstractmethod
    async def fetch(self, ctx: FetchContext) -> DatasetBundle:
        """拉取并归一化数据。"""

    async def search(self, keyword: str, asset_type: str) -> list[SecurityRef]:
        """按关键词检索标的。默认不支持。"""
        return []

    async def close(self) -> None:
        """释放资源。默认无操作。"""
        return None

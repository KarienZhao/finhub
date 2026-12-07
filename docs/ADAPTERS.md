# 如何新增一个数据源

FinHub 的核心契约只有一条：**适配器必须把上游原始数据归一化为 `DatasetBundle`。**
做到这一点，上层（缓存、分析引擎、评分、自选库、前端）全部无需改动。

## 1. 写一个适配器

在 `backend/app/adapters/` 下新建文件，继承 `SourceAdapter`：

```python
from ..models.schemas import DatasetBundle, Quote
from .base import Capability, FetchContext, SourceAdapter


class MyAdapter(SourceAdapter):
    capability = Capability(
        name="my_source",
        label="我的数据源",
        asset_types=("stock",),
        datasets=("quote", "kline"),
        supports_search=False,
        requires_credential=True,
        credential_env="MY_SOURCE_TOKEN",
        description="一句话说明这个数据源覆盖什么。",
        priority=80,          # 数值越大越优先
    )

    def is_configured(self) -> tuple[bool, str]:
        if not settings.MY_SOURCE_TOKEN:
            return False, "未配置 MY_SOURCE_TOKEN"
        return True, ""

    async def fetch(self, ctx: FetchContext) -> DatasetBundle:
        bundle = DatasetBundle(
            asset_type=ctx.asset_type,
            code=ctx.code,
            source_name=self.capability.label,
        )
        raw = await self._call_upstream(ctx.code)
        bundle.quote = Quote(code=ctx.code, price=float(raw["last"]), ...)
        return bundle
```

## 2. 注册它

打开 `backend/app/adapters/registry.py`，在 `_register_builtin()` 里加一行：

```python
self.register(MyAdapter())
```

## 3. 注意事项

* **只填你真正拿到的模块**。没拿到的模块保持默认值（`None` / 空列表），
  不要用 0 冒充缺失值 —— 分析引擎靠 `None` 区分「没有数据」和「数值为 0」。
* **单模块失败不要抛异常给整个请求**。推荐用 `asyncio.gather(..., return_exceptions=True)`，
  把失败原因写进 `bundle.notes`，其它模块照常返回。
* **单位统一**。金额一律用「元」，比率一律用「百分数」（例如 32.5 表示 32.5%），
  日期一律用 `YYYY-MM-DD`。
* **不要在适配器里做分析**。比率、评分、风险判断都属于 `services/analyzer.py`。
* **合规**：只允许公开网页数据接口或已获授权的第三方 API。
  逆向签名、抓包、读取客户端内存的方案不进入本仓库。

## 4. 自测

```bash
cd backend
python -c "
import asyncio
from app.adapters.registry import registry
from app.adapters.base import FetchContext

async def main():
    b = await registry.collect(FetchContext(asset_type='stock', code='600519'))
    print(b.source_name, b.quote, len(b.indicators))
    await registry.close()

asyncio.run(main())
"
```

确认 `source_name` 是你的数据源标签，且各模块有内容。真实数据源抛异常时，
Registry 会自动降级到演示数据源，所以**一定要看 `source_name`**，别被兜底数据骗过去。

## 5. 只覆盖部分模块的适配器

适配器不必覆盖全部模块。`capability.datasets` 声明你支持哪些模块，
Registry 会：

1. 先用优先级最高的适配器作为主数据源；
2. 主数据源没拿到的模块，再用**其它真实数据源按模块补齐**（演示数据源不参与补齐）；
3. 补齐结果写进 `bundle.module_sources`（模块 → 数据源）与 `bundle.notes`，
   前端抬头会标注「部分模块来自 …」。

`tencent.py` 就是这种用法：它只提供 `quote` 与 `kline`，
用来顶替在并发下会断开连接的东方财富行情主机。

因此实现 `fetch()` 时**务必尊重 `ctx.datasets`**：只拉请求里列出的模块，
不要在 `ctx.datasets` 为空时假设「全部都要」。

## 6. 榜单 / 政策 / 评估用到的批量方法

`GET /api/picks`、`GET /api/policies`、`POST /api/verdict` 不走 `fetch()`，
而是直接调用适配器上的批量方法（只存在于主数据源 `eastmoney.py`）：

| 方法 | 用途 | 归属模块 |
|---|---|---|
| `fetch_market_snapshot(pages, page_size)` | 全市场行情快照（分页） | 榜单样本池 |
| `fetch_bulk_indicators(report_date, page_size)` | 全市场财报指标 | 榜单样本池 |
| `fetch_fund_rank(sort_key, page_size)` | 基金业绩排行 | 榜单样本池 |
| `search(keyword, asset_type)` | 名称 → 代码（买入评估支持输入名称） | 检索 / 评估 |
| `_fetch_news(keyword, ...)` | 财经频道资讯 | 评估信息采集 |

新增数据源如果想参与榜单，需要实现前三个方法并调整 `services/recommender.py`；
只想参与单标的分析的话，实现 `fetch()` 即可。

另外注意：**买入评估不会使用演示数据**。`verdict.build_verdict()` 检测到
`bundle.source_name` 为演示数据源时直接返回 404，避免用虚构数据给出「是否推荐」的结论。

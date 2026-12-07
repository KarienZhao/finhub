# FinHub · 基金与股票研判中心

基于**年报、三大报表与公开财经内容**的模块化分析平台。输入一个股票或基金代码，
即可看到按模块拆开的研判结果：概览与行情、三大报表、财务分析、年报与公告、
财经资讯、研判结论。

> **数据源采用可插拔适配器架构，只使用公开网页数据接口与已获授权的第三方 API。**
> 开箱即用跑真实数据（东方财富公开接口，无需凭据）；网络不可用时自动降级到内置演示数据，
> 并在界面上显著标注。

---

## 快速开始

```bash
git clone <your-repo-url>
cd finhub

# macOS / Linux / Git Bash
./start.sh

# Windows
start.cmd
```

打开 <http://127.0.0.1:8100>。

手动启动：

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8100
```

---

## 模块

| 模块 | 内容 |
|---|---|
| 标的检索 | 按代码 / 名称检索股票与基金，支持联想与快速示例 |
| 概览与行情 | 实时价格、涨跌幅、PE / PB、市值、成交额、前复权日线、关键财务快照 |
| 三大报表 | 利润表 / 资产负债表 / 现金流量表，可切换「仅年报 / 全部报告期」 |
| 财务分析 | 五维评分（盈利 / 成长 / 偿债 / 营运 / 现金流）、杜邦分解、核心指标趋势、比率明细 |
| 年报与公告 | 定期报告与公告清单，按类别筛选，年报可直接打开 PDF |
| 财经资讯 | 采集网页财经内容并去重落库，可回看历史 |
| 研判结论 | 亮点、风险提示、综合评级，一键沉淀到自选 |
| 基金分析 | 基金概况、阶段收益、净值走势、风险指标、前十大持仓 |
| 自选与研判库 | 备注、评级、状态流转（观察中 / 研究中 / 已持有 / 已放弃） |
| 数据源与任务 | 适配器状态、缓存概览、分析任务历史 |

---

## 数据源

| 数据源 | 标的 | 覆盖模块 | 凭据 | 说明 |
|---|---|---|---|---|
| **东方财富公开数据** | 股票 / 基金 | 全部 | 无 | 公开网页数据接口，默认主数据源 |
| **腾讯证券公开行情** | 股票 | 实时行情、日 K 线、标的检索 | 无 | 行情模块的备用源，主数据源行情失败时自动补齐 |
| **Tushare 授权数据源** | 股票 | 行情、三大报表、财务指标 | `TUSHARE_TOKEN` | 可选备份数据源 |
| **内置演示数据** | 股票 / 基金 | 全部 | 无 | 虚构示例数据，用于兜底与体验 |

配置 Tushare（可选）：复制 `.env.example` 为 `.env`，填入 `TUSHARE_TOKEN=你的_token` 后重启。

### 降级策略

Registry 的降级分三层：

1. **按模块补齐**：主数据源某些模块拉取失败（例如东方财富行情主机在并发下直接断开连接），
   Registry 会用其它真实数据源补上这些模块，并在响应里给出 `bundle.module_sources`
   （模块 → 数据源）与 `notes` 说明，界面抬头会标注「部分模块来自 …」。
2. **整体降级**：所有真实数据源都不可用（网络不通 / 上游故障 / 未配置凭据）时，
   自动回退到演示数据源，并在界面顶部明确标注「当前展示的是内置演示数据」。
3. **不伪装**：真实数据源返回空结果时**不会**用演示数据填补 ——
   那会把「今天没有数据」伪装成「有内容」。

---

## 架构

```
finhub/
├── backend/
│   ├── app/
│   │   ├── adapters/          # 数据源适配器（架构核心）
│   │   │   ├── base.py        # SourceAdapter 抽象基类 + Capability 能力声明
│   │   │   ├── registry.py    # 注册表：选源、降级、能力清单
│   │   │   ├── eastmoney.py   # 东方财富公开数据源
│   │   │   ├── tencent.py      # 腾讯证券公开行情（行情 / K 线备用源）
│   │   │   ├── tushare.py     # Tushare 授权数据源
│   │   │   └── demo.py        # 内置演示数据源
│   │   ├── api/routes.py      # REST 路由
│   │   ├── core/              # 配置、SQLite
│   │   ├── models/schemas.py  # 统一数据模型（DatasetBundle 等）
│   │   └── services/          # 存储缓存、分析引擎、编排、自选库
│   └── requirements.txt
├── frontend/                  # 原生 JS，无构建步骤
│   ├── index.html
│   ├── css/app.css
│   └── js/{app.js,charts.js}  # 自绘 SVG 图表，无第三方依赖
├── docs/ADAPTERS.md           # 如何新增一个数据源
├── start.sh / start.cmd
└── .env.example
```

**核心契约**：所有适配器必须把上游原始数据归一化为 `DatasetBundle`
（`quote` / `kline` / `indicators` / `balance` / `income` / `cashflow` /
`reports` / `news` / `fund_profile` / `fund_nav` / `fund_holdings`）。
上层业务（缓存、分析、评分、自选库）只依赖这个模型，不关心数据来自哪个上游。
因此新增数据源时只需写一个适配器，前端无需改代码 —— 可用模块由 `GET /api/meta` 动态下发。

---

## 分析引擎

`backend/app/services/analyzer.py` 只做纯计算，不访问网络也不写库：

* **财务比率**：毛利率、净利率、ROE、ROA、资产负债率、流动比率、总资产周转率、
  权益乘数、净现比、收现比、自由现金流、存货 / 应收周转天数、三费占比；
* **杜邦分解**：ROE = 销售净利率 × 总资产周转率 × 权益乘数；
* **五维评分**：盈利 30% / 成长 20% / 偿债 15% / 营运 15% / 现金流 20%，映射为 A+ ~ D 评级；
* **风险规则**：净现比偏低、资产负债率过高、利润连续下滑、存货 / 应收周转恶化等；
* **基金指标**：阶段收益、年化收益、年化波动、最大回撤、夏普、卡玛、持仓集中度。

评分阈值为规则化经验值，可在 `analyzer.py` 中按行业调整。

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/meta` | 标的类型、模块、报告期选项、数据源能力清单 |
| GET | `/api/sources` | 数据源状态与缓存概览 |
| GET | `/api/search?q=&asset_type=` | 标的检索 |
| POST | `/api/analyze` | 执行一次完整分析（`refresh=true` 绕过缓存） |
| GET | `/api/jobs` | 分析任务历史 |
| DELETE | `/api/cache/{asset_type}/{code}` | 清除某个标的的缓存 |
| GET | `/api/news?asset_type=&code=` | 已采集的资讯 |
| GET / POST | `/api/watchlist` | 自选库列表 / 加入自选 |
| PATCH / DELETE | `/api/watchlist/{asset_type}/{code}` | 更新 / 移出自选 |

交互式文档：<http://127.0.0.1:8100/docs>

---

## 合规与边界

- 本项目**不提供**任何账号、Cookie、代理或付费数据；使用者自行提供第三方数据源凭据。
- 只调用公开网页数据接口与已授权 API，不做逆向签名、抓包或绕过风控。
- 分析结果与评分**仅供研究参考，不构成任何投资建议**。数据可能存在延迟或错误，
  决策前请以上市公司公告与年报原文为准。
- 采集到的资讯版权归原作者所有，请合理使用。
- 分析快照与自选库保存在本机 SQLite（`backend/data/finhub.db`），不会上传。

---

## 开发

```bash
cd backend
uvicorn app.main:app --reload --port 8100
```

新增数据源见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。

---

## License

[MIT](LICENSE)

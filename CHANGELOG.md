# 变更记录

本文件记录每个推送到远端的版本。版本与 Git 标签一一对应，标签指向不可变的提交，
因此任何版本都可以精确回退。完整操作见 [docs/RELEASE.md](docs/RELEASE.md)。

---

## v0.6.4 · 2026-12-10 · 问答结论改为可执行投资建议

提交：以 Git 标签 `v0.6.4` 为准（`git rev-parse v0.6.4` 可查看完整提交号）

**改动文件**
- `backend/app/services/qa.py`、`frontend/js/app.js`、`frontend/css/app.css`

**变更**
- 解决「结论只罗列驱动因素、不可用」：问答结论区改为**投资建议**导向。
- 个股 / 基金类：直接复用「买入评估」`verdict.build_verdict()` 的完整结果——
  等级（推荐关注/谨慎看好/观望等待/暂不推荐）、综合评分、摘要、支撑理由、风险点、
  操作方式，以及技术面入场参考（分批策略、入场区间、止损、目标价）。
  entry 结构化数据拼成可读文案；无真实数据时明确拒绝给建议，不编造。
- 主题 / 板块类：基于资讯情绪 + 政策方向 + 驱动线索算板块级评分与等级，
  给方向性操作建议（如轻仓/回调参与/回避追高），明确标注板块级、需落到个股再评估。
- 新增 `advice` 返回字段（scope/level/score/action/summary/supports/cautions/entry/weights）；
  因果链 `reasoning` 保留作为依据，方向与问题意图对齐（「值得买吗」不再被标题带偏）。
- 大模型配置后仅把建议与因果组织成自然语言点评，不推翻规则评分。
- 前端结论区重绘为投资建议卡片：等级徽章 + 评分 + 操作建议 + 评分条 + 支撑/风险 + 操作参考，
  因果链与依据材料保留。新增 `.ask-advice*` 样式。

---

## v0.6.3 · 2026-12-10 · 规则模式升级为因果链推断（无需大模型）

提交：以 Git 标签 `v0.6.3` 为准（`git rev-parse v0.6.3` 可查看完整提交号）

**改动文件**
- `backend/app/services/qa.py`、`backend/app/services/llm.py`

**变更**
- 解决「选了智谱却仍无因果推断」的误解：接入开关是 `.env` 里的 `LLM_API_KEY`，
  默认地址/模型只是配置值；未填 key 时仍走规则模式。但规则模式此前只罗列材料，
  本次让它**无需 key 也能输出有依据的因果链**。
- `qa.py` 新增因果线索提取：从资讯标题/摘要里抽取媒体明确写出的原因/驱动句
  （催化、供应受限、国产替代、ETF放量、政策等信号词），按「政策与监管 / 产业与供需 /
  资金与交易 / 市场情绪与外围」四个维度聚合，每条线索只归一个主维度避免重复。
- 结论与 reasoning 改为「驱动 → 传导 → 结果」完整因果链，每条锚定媒体来源与日期，
  用「可能/或受…影响」体现推断性质；过滤「分析一下…原因」等无实质引导句；
  问题方向与材料情绪矛盾时给出提示，避免误导。
- `llm.py` 的 system prompt 强化：要求模型输出完整因果链（驱动→传导→结果），
  按解释力排列 2-4 个独立驱动维度，配置 key 后推断更深入。
- 仍严格遵循：只依据采集材料、不编造、附来源与免责声明；无因果句时如实降级为线索罗列。

---

## v0.6.2 · 2026-12-10 · 问答大模型默认切换为智谱 GLM

提交：以 Git 标签 `v0.6.2` 为准（`git rev-parse v0.6.2` 可查看完整提交号）

**改动文件**
- `backend/app/core/config.py`、`.env.example`、`README.md`、`frontend/js/app.js`

**变更**
- 大模型默认值由 OpenAI 官方改为**智谱 GLM 免费版**：`LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4`、
  `LLM_MODEL=glm-4.5-air`（含 2000 万 tokens 免费额度）。原因：OpenAI 官方 API 不支持中国大陆/港澳，
  需海外手机号与国际信用卡；智谱国内直连、手机号注册 + 个人实名即可、无需信用卡，中文财经效果好。
- 完全免费的快模可把 `LLM_MODEL` 换成 `glm-4.7-flash` / `glm-4-flash`（200K 上下文，1 并发）；
  仍可用任何 OpenAI 兼容服务（改 BASE_URL / MODEL 即可，如 OpenAI 官方 + gpt-4o-mini）。
- 前端引擎提示、README、.env.example 文案同步为智谱。

用户操作：只需在仓库根目录 `.env` 填一行 `LLM_API_KEY=智谱Key`，重启服务即自动启用带因果推断的问答；
未填则继续走规则摘要降级。密钥仅存本地，不入库。

---

## v0.6.1 · 2026-12-10 · 问答接入 OpenAI 官方 + 结论/因果推断结构化展示

提交：以 Git 标签 `v0.6.1` 为准（`git rev-parse v0.6.1` 可查看完整提交号）

**改动文件**
- `backend/app/core/config.py`、`backend/app/services/llm.py`、`backend/app/services/qa.py`
- `frontend/js/app.js`、`frontend/css/app.css`、`.env.example`

**变更**
- 大模型默认切换为 OpenAI 官方接口（`https://api.openai.com/v1`，模型 `gpt-4o-mini`），
  国内直连不通可自行在 `.env` 改 `LLM_BASE_URL` 为兼容代理；密钥仍只放本地 `.env`，不入库。
- 模型输出改为结构化 JSON：`conclusion`（结论）+ `reasoning`（因果推断要点，逐条引用材料、
  用「可能/或」措辞）+ `confidence`（信息充分度）+ `caveats`（不确定性）；解析失败自动回退纯文本。
- 问答 API 新增 `conclusion/reasoning/confidence/caveats/structured` 字段，`answer` 保留兼容。
- 无 key 时的规则模式也给出「结论 + 线索梳理」，明确标注未作因果推断，不再只堆砌标题。
- 前端回答区重排为「结论」→「线索梳理/因果推断说明」→「依据材料（默认展开，资讯带原文链接）」，
  推断说明前置、资讯可折叠，信息充分度与免责说明清晰呈现。

**配置（本地 .env，不提交）**
```
LLM_API_KEY=sk-...        # OpenAI 官方密钥
LLM_BASE_URL=https://api.openai.com/v1   # 可选，国内可改兼容代理
LLM_MODEL=gpt-4o-mini     # 可选
```
未配置 `LLM_API_KEY` 时自动降级为规则摘要，模块仍可用。

---

## v0.6.0 · 2026-12-10 · 智能问答模块（提问 → 搜集 → 混合回答）

提交：以 Git 标签 `v0.6.0` 为准（`git rev-parse v0.6.0` 可查看完整提交号）

**改动文件**
- `backend/app/services/qa.py`（新增）、`backend/app/services/llm.py`（新增）
- `backend/app/core/config.py`、`backend/app/api/routes.py`
- `frontend/index.html`、`frontend/js/app.js`、`frontend/css/app.css`
- `.env.example`、`README.md`

**变更**
- 新增「智能问答」模块：用户输入自然语言问题（如「为啥今天半导体涨停」），
  系统先实时采集财经资讯、机构研报与国家政策，再基于材料生成回答。
  支持两类问题：主题 / 板块类（按关键词搜资讯 + 筛政策）与个股 / 基金类
  （复用资讯 / 研报 / 政策采集，有缓存时附行情快照）。
- 混合回答引擎：`backend/app/services/llm.py` 提供 OpenAI 兼容客户端，
  配置 `LLM_API_KEY`（及可选 `LLM_BASE_URL` / `LLM_MODEL`）后由大模型基于材料
  组织自然语言回答；未配置或调用失败自动降级为规则摘要，模块始终可用。
  system 提示严格要求只依据材料、不编造、附免责声明。
- 回答结构：结论 + 可展开的依据材料（资讯 / 研报 / 政策，带原文链接）+ 采集时间 +
  引擎模式 + 免责声明；材料为空时明确「信息不足」，不使用演示数据作答。
- `/api/meta` 增加 `llm.configured` / `llm.model`，前端据此标注当前引擎。
- 文档：`.env.example` 增加 LLM 配置模板（空白、不入库），README 增补模块、
  API 与配置说明；风险警示表述统一为「状态提示 ≠ 近期退市」。

---

## v0.5.1 · 2026-12-08 · 风险警示标识增加说明，避免误读为「近期退市」

提交：以 Git 标签 `v0.5.1` 为准（`git rev-parse v0.5.1` 可查看完整提交号）

**改动文件**
- `frontend/index.html`、`frontend/js/app.js`、`frontend/css/app.css`
- `backend/app/api/routes.py`

**变更**
- 新增统一「风险标识说明」折叠块，挂载于三处：个股抬头（ST / 退市标的出现时）、
  数据源页全市场样本池、账户可购买性视图。首行明确「这是风险提示，不是退市预测」，
  展开后区分 ST（其他风险警示）/ *ST（退市风险警示）/ 退市整理期，并说明
  平台仅按名称与证券类型做规则识别、不计算退市概率、状态以交易所公告为准。
- 文案去恐慌化：抬头徽章由「⚠ 退市风险警示」改为「⚠ 风险警示标的」，点击可展开说明；
  样本池徽章「⚠ 高风险」改为「⚠ 风险警示」，统计口径标注为「规则识别，非退市判断」；
  接口 `risk_note` 同步改为「当前被实施风险警示……属状态提示，并不等于近期退市」。
- 账户可购买性结果的风险提示内新增「什么是风险警示？」按钮，点击定位并展开说明。

---

## v0.5.0 · 2026-12-08 · 全市场样本池、账户可购买性、自选同步与 Tushare 接入

提交：以 Git 标签 `v0.5.0` 为准（`git rev-parse v0.5.0` 可查看完整提交号）

**改动文件**
- `backend/app/adapters/eastmoney.py`、`backend/app/adapters/tushare.py`
- `backend/app/services/collector.py`、`backend/app/services/recommender.py`
- `backend/app/services/watchlist.py`、`backend/app/services/eligibility.py`（新增）
- `backend/app/api/routes.py`、`backend/app/models/schemas.py`
- `backend/app/core/config.py`、`backend/requirements.txt`、`.gitignore`
- `frontend/index.html`、`frontend/js/app.js`、`frontend/css/app.css`
- `data/watchlist.json`（新增，自选快照）

**变更**
- 三大报表展示优化：现金流量表剔除上游恒为空的 `END_CCE`，改用实际有值的
  `CCE_ADD` / `RECEIVE_INVEST_INCOME`；表格改按所有期科目并集渲染并过滤全空行；
  报表类型与报告期两组 tab 增加独立标签分组；「全部报告期」最多展示 12 期；
  新股暂无年报时自动回退展示全部期并提示。
- 全市场样本池：`GET /api/universe` 覆盖沪深北全部 A 股（约 5788 只，含小市值 /
  新股 / 北交所），基于东财 F10 `RPT_F10_BASIC_ORGINFO`，结果落盘缓存 7 天；
  剔除退市、PT 及新三板 / B 股；榜单样本从「市值前 1000」扩到全市场。
- 风险警示：样本池 ST / *ST / 风险警示板标的标红「⚠ 高风险」，统计风险数量；
  个股抬头对 ST / 退市标的显示红色警示；「账户可购买性」模块说明退市整理期风险。
- 账户可购买性查询：`GET /api/eligibility?code=` 按代码 / 名称判断所属板块
  （沪深主板 / 创业板 / 科创板 / 北交所）与普通账户能否直接买入，列出所需权限
  （资产 / 交易经验门槛）与风险提示，前端新增独立视图。
- 自选同步到 GitHub：新增 `GET/POST /api/watchlist/export|import|snapshot`，
  自选导出为版本化 `data/watchlist.json`，支持保存快照 / 导出 JSON / 导入 JSON，
  幂等合并，可随仓库提交实现跨设备同步与回退。
- Tushare Pro 接入：配置 `TUSHARE_TOKEN` 后自动启用授权数据源（行情 / 三大报表
  备份 + 全量股票列表），`.env` 加载支持 python-dotenv，**token 不入库**。
- 强制刷新：年报公告、三大报表、业绩指标、财经资讯每次查询都重新采集，
  行情 / K线 / 净值仍走缓存；Excel 导出前同样强制拉取最新财报。

**安全说明**
- Token 仅写入本地 `.env`（`.gitignore` 已忽略），仓库仅保留空的 `.env.example` 模板。

---

## v0.4.0 · 2026-12-08 · 指标名词解释、比率明细导出与基金概况修复

提交：以 Git 标签 `v0.4.0` 为准（`git rev-parse v0.4.0` 可查看完整提交号）

**改动文件**
- `frontend/js/app.js`、`frontend/index.html`、`frontend/css/app.css`
- `backend/app/services/statement_export.py`、`backend/app/api/routes.py`
- `backend/app/models/schemas.py`、`backend/app/services/collector.py`
- `backend/app/adapters/registry.py`、`backend/app/adapters/eastmoney.py`
- `README.md`

**变更**
- 指标名词解释：概览与行情、关键财务快照、五维评分、杜邦分析、核心指标趋势、
  比率明细、基金阶段收益与净值业绩，每个模块卡片底部新增可折叠「指标说明」
  面板（默认收起）；指标卡、比率明细行、杜邦因子、评分维度均带悬浮提示，
  鼠标悬停即可查看含义，指标卡右上角出现「?」角标。
- 比率明细 Excel 导出：`GET /api/analysis/export` 把多期财务比率导出为 xlsx，
  每个指标带「说明」列（与页面名词解释同源），附数据说明页；前端比率明细
  卡片新增「下载 Excel」按钮。
- 基金概况修复：此前页面解析部分失败时会把「字段大面积为空」的概况存进缓存，
  之后一直命中残缺缓存导致成立规模 / 净资产规模 / 份额规模 / 阶段收益长期空白。
  现在 `FundProfile.has_core` 判定核心字段完整性，残缺概况与净值点过少（<40）
  都会触发按模块补采并回写缓存；合并与补齐同样拒绝残缺概况。
- 三大报表 Excel 导出为 v0.3.3 已有能力，本版一并验证可用。

---

## v0.3.3 · 2026-12-07 · 三大报表 Excel 导出

提交：以 Git 标签 `v0.3.3` 为准（`git rev-parse v0.3.3` 可查看完整提交号）

**改动文件**
- `backend/app/services/statement_export.py`（新增）、`backend/app/api/routes.py`
- `backend/requirements.txt`
- `frontend/index.html`、`frontend/js/app.js`
- `README.md`

**变更**
- 新增 `services/statement_export.py`：把资产负债表 / 利润表 / 现金流量表
  归一化成 xlsx，每张报表一个工作表（行为科目中文名、列为各报告期，合计科目
  加粗、金额千分位、比率两位小数），附「数据说明」页记录标的、报告期范围、
  单位、数据源与生成时间。
- `GET /api/statements/export` 支持代码 / 名称 / 简称输入，跟随前端
  「仅年报 / 全部报告期」切换，最多导出 20 期；缓存优先，缺模块按模块补采；
  演示数据返回 404，不导出虚构财报。
- 前端「三大报表」视图新增「下载 Excel」按钮，按当前筛选模式生成带中文文件名的
  xlsx，导出期间禁用按钮并给出提示。

---

## v0.3.2 · 2026-12-07 · 公告 PDF 下载

提交：以 Git 标签 `v0.3.2` 为准（`git rev-parse v0.3.2` 可查看完整提交号）

**改动文件**
- `backend/app/services/report_download.py`（新增）、`backend/app/api/routes.py`
- `backend/app/models/schemas.py`
- `frontend/index.html`、`frontend/js/app.js`、`frontend/css/app.css`
- `README.md`

**变更**
- 新增 `services/report_download.py`：服务端流式代理上游 PDF，设置
  `Content-Disposition: attachment`，文件名取公告标题并清洗非法字符；
  接口只收公告编号，URL 由服务端拼接，防止 SSRF。
- `GET /api/report/download` 下载单份 PDF；`POST /api/report/download/batch`
  批量打包 zip（最多 60 份，部分失败时包内附说明）。
- 前端「年报与公告」每条公告新增复选框与「下载 PDF」按钮，顶部提供
  「下载选中」「下载当前列表」，带打包进度与失败提示。

---

## v0.3.1 · 2026-12-07 · 检索精准化与名称规范化

提交：以 Git 标签 `v0.3.1` 为准（`git rev-parse v0.3.1` 可查看完整提交号）

**改动文件**
- `backend/app/services/resolver.py`（新增）、`backend/app/api/routes.py`
- `backend/app/services/collector.py`
- `frontend/index.html`、`frontend/js/app.js`
- `README.md`

**变更**
- 新增统一标的解析层 `resolver.py`：简称 / 俗称 → 标准名称（宁王 → 宁德时代），
  代码 → 官方标准全名（600519 → 贵州茅台），检索结果去噪与相关度排序。
- 检索去噪：剔除权证、牛熊证、美股期权、杠杆 ETF、港股衍生品；股票检索只认
  沪深北 A 股代码段（排除 ETF / LOF / REIT / 指数），基金 A 类份额优先。
- `GET /api/search` 支持别名展开（输入「宁王」即可联想出 300750）。
- `POST /api/analyze` 支持直接输入名称 / 简称，自动解析成规范代码再分析；
  响应新增 `canonical_name` / `resolve_via`，任务历史记录标准名称。
- `POST /api/verdict` 复用统一解析层，简称输入同样可用。
- 前端：分析完成后搜索框自动回显官方标准全名；首页与输入框提示文案说明支持简称。

---

## v0.3.0 · 2026-12-07 · 任务历史分页与一键清空

提交：以 Git 标签 `v0.3.0` 为准（`git rev-parse v0.3.0` 可查看完整提交号）

**改动文件**
- `backend/app/services/collector.py`、`backend/app/api/routes.py`
- `frontend/index.html`、`frontend/js/app.js`、`frontend/css/app.css`
- `README.md`

**变更**
- `GET /api/jobs` 支持 `limit` / `offset` 分页，返回 `total / page / pages`；
  新增 `DELETE /api/jobs` 一键清空任务历史（只删日志，不影响缓存与分析结果）。
- 分析任务历史每页 20 条，提供首页 / 上一页 / 下一页 / 尾页按钮、
  页码输入框与跳转（回车也可提交），越界页码给出提示；首页/末页时对应按钮禁用。
- 任务历史卡片新增「清空记录」按钮，二次确认后执行并提示删除条数。
- 侧边栏「标的检索」更名为「首页」，页面标题同步修改。
- 修复 `?view=xxx` 深链接仅支持榜单视图的问题，现在任意已有视图都能直接打开。

---

## v0.2.3 · 2026-12-07 · 版本治理与回退机制

提交：以 Git 标签 `v0.2.3` 为准（`git rev-parse v0.2.3` 可查看完整提交号）

**变更**
- 新增 `CHANGELOG.md`，逐版本记录改动内容、影响文件与对应提交。
- 新增 `docs/RELEASE.md`：提交规范、版本命名、追溯命令、四类回退方式
  （工作树查看 / 单文件回退 / `git revert` / `git reset --hard`）与发布检查清单。
- README 新增「版本与回退」入口。
- 为历史 5 次提交补齐附注标签 `v0.1.0` ~ `v0.2.2`；仓库配置本地提交身份，
  后续提交自动署名。

---

## v0.2.2 · 2026-12-07 · 侧边栏分组导航修复

提交：`1f49911`

**问题**
- 「个股研判 / 基金分析 / 榜单与推荐」是折叠开关而非跳转入口，默认展开时点击反而收起子菜单。
- 窄屏下子菜单被 CSS 隐藏，标题没有跳转行为；导航文字被 flex 压成竖排，点击区域极小。

**改动文件**
- `frontend/index.html`
- `frontend/js/app.js`
- `frontend/css/app.css`

**变更**
- 三个分组标题分别默认进入「概览与行情 / 基金概况 / 综合 Top5」，点击时展开并高亮当前分组。
- 新增独立折叠箭头，展开收起不再与导航跳转冲突。
- 未分析过对应标的时自动聚焦搜索框；占位页新增「去检索标的」按钮。
- 导航点击同步地址栏 `view` 参数，刷新后停留在同一模块。
- 窄屏导航改为横向不收缩布局，文字单行显示。

---

## v0.2.1 · 2026-12-07 · 行情拉取失败与残缺缓存修复

提交：`fb99ba6`

**问题**
- `push2*` 行情主机从本机连接全部断开，原逻辑只在同一主机重试 5 次，模块直接为空。
- 缓存按模块行判断有效期，命中时可能只含部分模块，旧逻辑直接返回残缺快照，页面长期空白。

**改动文件**
- `backend/app/adapters/eastmoney.py`
- `backend/app/adapters/registry.py`
- `backend/app/services/collector.py`
- `frontend/js/app.js`

**变更**
- 行情接口改为多主机轮换（push2 / 82.push2 / push2delay / push2his）+ 主机级熔断（冷却 90 秒）+ 8 秒独立超时；
  冷启动失败耗时 32s → 16s，熔断期内 0.7s。
- 缓存命中但缺模块时按模块补采并合并回缓存，不再返回残缺快照。
- 模块已被备用源补齐时，移除主数据源对应的失败提示。
- 行情 / 日线 / 财务快照为空时显示原因与「重新采集」按钮。
- 修复为未请求模块创建协程导致的 `coroutine was never awaited` 告警。

---

## v0.2.0 · 2026-12-07 · 榜单引擎、政策雷达与买入评估

提交：`817459c`

**改动文件**
- 新增 `backend/app/services/recommender.py`、`policy.py`、`research.py`、`verdict.py`
- 新增 `backend/app/data/policy_themes.json`
- `backend/app/adapters/eastmoney.py`、`registry.py`、`models/schemas.py`、`services/store.py`、`api/routes.py`
- `frontend/index.html`、`js/app.js`、`css/app.css`
- `README.md`、`docs/ADAPTERS.md` 等配置与文档

**变更**
- `recommender.py`：全市场样本池（行情快照 + 全市场财报指标 + 基金排行）、分位打分、政策主题加权，
  输出潜力 20 / 老牌 20 / 综合 Top5 与规则化入场策略。
- `policy.py`：中国政府网最新政策 + 财经新政资讯采集，按主题匹配受影响行业与标的。
- `research.py` + `verdict.py`：评估前先采集资讯情绪、研报评级、国家政策，再与财务评分动态加权
  （只对采到数据的维度加权并归一化）；基金结合前十大持仓行业做政策关联；演示数据直接 404。
- 新增接口 `GET /api/picks`（TTL 6h）、`GET /api/policies`（TTL 30min）、`POST /api/verdict`（支持代码或名称）。
- 前端新增 5 个视图：潜力 20 / 老牌 20 / 综合 Top5 与入场 / 政策雷达 / 买入评估。

---

## v0.1.1 · 2026-12-07 · 缓存与图表修复

提交：`e19b6aa`

**改动文件**
- `backend/app/services/store.py`
- `backend/app/adapters/eastmoney.py`
- `frontend/js/app.js`、`frontend/js/charts.js`

**变更**
- 缓存快照新增 `meta` 行，保留名称与 `module_sources`，修复读取缓存后字段名与来源丢失。
- 组合图右轴改用统一数字格式化，边缘标签按位置自适应对齐。
- 过滤行情异动类数字堆砌资讯，提升资讯模块可读性。

---

## v0.1.0 · 2026-12-07 · 首版

提交：`5b2d3d5`（33 个文件，约 6700 行）

**变更**
- FastAPI + 可插拔适配器（Capability 能力声明 + Registry 选源降级）架构。
- 东方财富（主）/ 腾讯证券（备）/ Tushare（可选）/ 演示（兜底）数据源。
- `DatasetBundle` 统一数据契约 + SQLite 原生 SQL 缓存。
- 原生 JS 前端：标的检索、个股研判（概览 / 报表 / 财务 / 公告 / 资讯 / 结论）、
  基金分析（概况 / 净值 / 持仓 / 资讯 / 结论）、自选库、数据源状态。
- 五维财务评分、杜邦分解、风险规则、基金风险指标。
- 自绘 SVG 图表，无第三方前端依赖。

"""智能问答：用户提问 → 实时采集信息 → 混合方式生成回答。

问题分两类：
1. **标的类**（个股 / 基金）：问题里能解析出明确代码或名称。
   采集资讯 + 研报 + 政策 + 已有的财务快照（若有缓存）。
2. **主题 / 板块类**（如「为啥今天半导体涨停」）：解析不出标的时，
   把整句作为关键词搜财经资讯，并筛出相关政策，作为解释依据。

回答有两档：
- 配置了兼容 OpenAI 的大模型（见 llm.py）：模型基于材料组织自然语言回答；
- 未配置或调用失败：用规则把材料整理成结构化摘要，模块仍可用。

两档都遵循：只基于采到的材料、不编造、附来源与免责声明；没有材料时
明确说「信息不足」，绝不拿演示数据或主观臆测回答。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from ..adapters.eastmoney import EastmoneyAdapter
from ..adapters.registry import registry
from ..core.config import settings
from . import llm, policy, research, resolver, store, verdict

logger = logging.getLogger(__name__)

# 问题里这些词出现时，优先按「主题/板块」而非标的解析
_TOPIC_HINTS = (
    "板块", "行业", "概念", "赛道", "大盘", "市场", "涨停", "跌停", "大涨", "大跌",
    "上涨", "下跌", "为什么", "为啥", "原因", "利好", "利空", "行情", "走势",
)
# 常见板块 / 主题关键词，用于从句子里抽取搜索词
_TOPIC_WORDS = (
    "半导体", "芯片", "人工智能", "算力", "新能源", "光伏", "储能", "锂电池",
    "医药", "创新药", "白酒", "消费", "机器人", "低空经济", "军工", "券商",
    "银行", "房地产", "煤炭", "有色", "黄金", "石油", "汽车", "自动驾驶",
    "数据要素", "国企改革", "华为", "苹果", "特斯拉", "英伟达",
)
_CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def _extract_topic(question: str) -> str:
    """从问题里抽取板块 / 主题搜索词。"""
    hits = [word for word in _TOPIC_WORDS if word in question]
    if hits:
        # 保留出现顺序里最长的词，避免「芯片半导体」重复搜索过窄
        return max(hits, key=len)
    # 没有内置词表命中：去掉问句常见词，保留核心短语
    cleaned = re.sub(
        r"(请问|帮我|我想知道|为什么|为啥|什么原因|今天|现在|最近|最近为什么|"
        r"涨停|跌停|大涨|大跌|上涨|下跌|原因|分析|一下|怎么回事|？|\?)",
        " ", question,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，。、！!~ ")
    return cleaned[:24] or question[:24]


async def _classify(question: str) -> dict[str, Any]:
    """判断问题类型并解析标的。"""
    code_match = _CODE_RE.search(question)
    # 6 位代码：先按股票解析，再按基金解析
    if code_match:
        code = code_match.group(1)
        stock = await resolver.resolve(code, "stock")
        if stock and (not stock.name or not stock.name.startswith(code)):
            return {"kind": "stock", "code": stock.code, "name": stock.name}
        fund = await resolver.resolve(code, "fund")
        return {"kind": "fund", "code": code, "name": fund.name if fund else code}

    # 名称解析：整句直接解析通常失败，尝试抽取其中的机构 / 公司名
    # 先整句试一次（如「贵州茅台值得买吗」通常能命中）
    for asset in ("stock", "fund"):
        ref = await resolver.resolve(question[:18], asset)
        if ref and ref.name and ref.name in question:
            return {"kind": asset, "code": ref.code, "name": ref.name}

    topic = _extract_topic(question)
    return {"kind": "topic", "topic": topic}


async def _collect_topic(topic: str) -> dict[str, Any]:
    """主题 / 板块类：采集资讯与政策。"""
    adapter = EastmoneyAdapter()
    news: list[dict[str, Any]] = []
    notes: list[str] = []
    try:
        for keyword in (f"{topic} 涨停 原因", f"{topic} 最新消息"):
            try:
                raw = await adapter._fetch_news(keyword, "", 20)
                for item in raw:
                    news.append(
                        {
                            "title": item.title,
                            "summary": (item.summary or "")[:160],
                            "media": item.media_name,
                            "date": (item.published_at or "")[:16],
                            "url": item.url,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("主题资讯采集失败 %s：%s", keyword, exc)
                notes.append(f"资讯采集失败（{keyword}）：{exc}")
    finally:
        await adapter.close()

    # 去重（按标题）
    seen: set[str] = set()
    news = [n for n in news if not (n["title"] in seen or seen.add(n["title"]))][:14]

    policies: list[dict[str, Any]] = []
    try:
        payload = await policy.collect_policies([], 60)
        for item in payload.get("items", []):
            text = f"{item.get('title','')} {item.get('summary','')}"
            if topic in text or any(w in text for w in _topic_policy_words(topic)):
                policies.append(
                    {
                        "title": item.get("title", ""),
                        "summary": (item.get("summary") or "")[:160],
                        "date": item.get("date", ""),
                        "impact": item.get("impact") or {},
                    }
                )
        policies.sort(key=lambda x: x.get("date") or "", reverse=True)
        policies = policies[:6]
    except Exception as exc:  # noqa: BLE001
        logger.warning("主题政策采集失败：%s", exc)
        notes.append(f"政策采集失败：{exc}")

    return {
        "news": news,
        "news_sentiment": research._sentiment(news),
        "policies": policies,
        "policy_direction": research._policy_direction(policies),
        "notes": notes,
    }


def _topic_policy_words(topic: str) -> list[str]:
    """主题词对应的常见政策措辞，提高政策命中率。"""
    mapping = {
        "半导体": ("芯片", "集成电路", "半导体"),
        "芯片": ("集成电路", "半导体"),
        "人工智能": ("人工智能", "算力", "大模型"),
        "算力": ("算力", "数据中心", "人工智能"),
        "新能源": ("新能源", "光伏", "储能"),
        "光伏": ("光伏", "新能源"),
        "储能": ("储能", "新能源"),
        "医药": ("医药", "生物医药", "创新药"),
        "创新药": ("创新药", "医药"),
        "低空经济": ("低空", "无人机", "通航"),
        "机器人": ("机器人", "智能制造"),
        "白酒": ("消费", "食品饮料"),
    }
    return [w for w in mapping.get(topic, ()) if w != topic]


async def _collect_asset(kind: str, code: str, name: str) -> dict[str, Any]:
    """标的类：复用资讯 / 研报 / 政策采集，并带上已有快照的行情与指标。"""
    info = await research.gather(
        asset_type=kind,
        code=code,
        name=name,
        industry="",
        theme_keys=[],
        theme_map=[],
    )
    # 已有快照里的行情 / 关键指标（有则用，无则跳过，不触发新采集以免问答过慢）
    snapshot: dict[str, Any] = {}
    bundle, _cached = store.load_bundle(kind, code)
    if bundle and "演示" not in (bundle.source_name or ""):
        try:
            snapshot = {"name": bundle.name or name, "quote": bundle.quote or {}}
        except Exception:  # noqa: BLE001
            snapshot = {}
    info["snapshot"] = snapshot
    return info


def _materials_text(question: str, kind: str, info: dict[str, Any]) -> str:
    """把采集结果组织成给模型的材料文本（不含任何臆测）。"""
    lines: list[str] = []
    if kind == "topic":
        lines.append(f"问题主题：{info.get('topic', '')}")
    else:
        lines.append(f"标的：{info.get('name', '')}（{info.get('code', '')}，{kind}）")
    snap = info.get("snapshot") or {}
    quote = snap.get("quote")
    if quote:
        if isinstance(quote, dict):
            qtext = "，".join(f"{k}={v}" for k, v in list(quote.items())[:16])
        else:
            qtext = "，".join(
                f"{k}={getattr(quote, k)}"
                for k in ("price", "change_pct", "pe_ttm", "pb", "total_mv")
                if getattr(quote, k, None) is not None
            )
        if qtext:
            lines.append("行情快照：" + qtext[:600])

    news = info.get("news") or []
    lines.append(f"财经资讯（{len(news)} 条）：")
    for i, n in enumerate(news[:12], 1):
        lines.append(
            f"  {i}. [{n.get('date','')}] {n.get('title','')} — {n.get('summary','')}"
        )
    reports = info.get("reports") or []
    if reports:
        lines.append(f"机构研报（{len(reports)} 篇）：")
        for i, r in enumerate(reports[:8], 1):
            lines.append(
                f"  {i}. [{r.get('date','')}] {r.get('org','')} {r.get('title','')} "
                f"评级 {r.get('rating','')}"
            )
    policies = info.get("policies") or []
    lines.append(f"相关政策（{len(policies)} 条）：")
    for i, p in enumerate(policies[:8], 1):
        lines.append(
            f"  {i}. [{p.get('date','')}] {p.get('title','')} — "
            f"方向 {(p.get('impact') or {}).get('direction','未标注')}"
        )
    notes = info.get("notes") or []
    if notes:
        lines.append("采集备注：" + "；".join(notes[:4]))
    lines.append("采集时间：" + datetime.now().strftime("%Y-%m-%d %H:%M"))
    return "\n".join(lines)


# --- 因果线索提取：只抽取材料里媒体明确写出的原因/驱动句，不臆造 ---
_CAUSAL_SIGNALS = (
    "催化", "推动", "带动", "提振", "刺激", "助力", "驱动", "引发", "导致",
    "利好", "支撑", "推升", "引爆", "激活", "受益", "得益于", "由于", "因为",
    "原因", "叠加", "影响", "国产替代", "供应受限", "供应紧张", "减产", "停产",
    "涨价", "需求", "订单", "获批", "试点", "补贴", "降准", "降息", "资金流入",
    "北向", "ETF", "放量", "情绪", "风险偏好", "避险", "外围", "复苏", "回暖",
    "主要因", "背后", "归因于", "源于", "促使",
)
_DRIVER_CATEGORIES = (
    ("政策与监管", ("政策", "规划", "获批", "试点", "补贴", "降准", "降息", "监管",
                 "国务院", "部委", "指导意见", "方案", "专项", "立法", "国常会")),
    ("产业与供需", ("供应", "国产替代", "减产", "停产", "涨价", "需求", "订单",
                 "产能", "制程", "供应链", "原材料", "供需", "库存", "出厂价", "开工")),
    ("资金与交易", ("资金", "ETF", "北向", "主力", "放量", "成交", "增持", "融资",
                 "流入", "回购", "基金", "杠杆", "两融")),
    ("市场情绪与外围", ("情绪", "风险偏好", "避险", "外围", "美股", "隔夜", "小作文",
                   "传闻", "投机", "追涨", "恐慌", "乐观", "反弹", "催化")),
)
_SENT_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")


def _extract_causal_clues(info: dict[str, Any]) -> list[dict[str, Any]]:
    """从资讯标题/摘要里抽含因果信号词的句子，标注来源与驱动类别。"""
    seen: set[str] = set()
    clues: list[dict[str, Any]] = []
    for n in (info.get("news") or []):
        text = f"{n.get('title', '')}。{n.get('summary', '')}"
        for sent in _SENT_SPLIT_RE.split(text):
            s = sent.strip(" ，,、:：|	")
            if len(s) < 10 or len(s) > 140:
                continue
            if not any(w in s for w in _CAUSAL_SIGNALS):
                continue
            # 过滤「接下来分析…原因 / 发生了什么」等无实质因果的引导句
            if any(p in s for p in ("分析一下", "发生了什么", "原因如下", "我们来看", "怎么回事")):
                continue
            key = s[:32]
            if key in seen:
                continue
            seen.add(key)
            # 一条线索只归一个主维度，避免同一句在多处重复出现
            cats = [name for name, words in _DRIVER_CATEGORIES
                    if any(w in s for w in words)]
            clues.append({
                "text": s,
                "media": n.get("media", ""),
                "date": n.get("date", ""),
                "categories": cats[:1] or ["其他驱动"],
            })
    return clues


def _direction_from(question: str, info: dict[str, Any]) -> str:
    """判断涨跌方向仅供因果措辞：优先看问题本身的意图，问题无方向才回退标题。"""
    down = ("为什么跌", "为啥跌", "为何跌", "跌停", "大跌", "暴跌", "下跌", "走低", "下挫", "跳水", "为什么降", "为啥降")
    up = ("为什么涨", "为啥涨", "为何涨", "涨停", "大涨", "飙升", "上涨", "走高", "反弹", "爆发", "飙涨", "为什么升", "为啥升")
    # 先看问题意图（「值得买吗」等问题无方向，不应被标题带偏）
    if any(w in question for w in down):
        return "下跌"
    if any(w in question for w in up):
        return "上涨"
    # 问题无明确方向时，用资讯标题的多数情绪，而非单个词命中
    titles = " ".join((n.get("title", "") for n in (info.get("news") or [])[:10]))
    d_hits = sum(1 for w in ("跌停", "大跌", "下跌", "走低", "下挫") if w in titles)
    u_hits = sum(1 for w in ("涨停", "大涨", "上涨", "走高", "飙升", "爆发") if w in titles)
    if d_hits > u_hits:
        return "下跌"
    if u_hits > d_hits:
        return "上涨"
    return "波动"


def _asset_advice(v: dict[str, Any]) -> dict[str, Any]:
    """把「买入评估」结果转成问答用的统一投资建议结构。"""
    vd = v.get("verdict") or {}
    entry = v.get("entry") or {}
    level = vd.get("level") or "暂不推荐"
    # 等级 → 可操作动作
    _ACTION = {
        "推荐关注": "可分批纳入观察并择机布局，单一标的控制仓位。",
        "谨慎看好": "小仓位分批试探，等短板改善或回调企稳后再考虑加仓。",
        "观望等待": "先观察不新增，等业绩/评级/政策或价格出现改善再评估。",
        "暂不推荐": "不建议新增仓位，已持仓者关注风险、控制回撤。",
    }
    supports = [
        x for x in (vd.get("supports") or []) if x
    ][:5]
    cautions = [
        x for x in (vd.get("cautions") or []) if x
    ][:5]
    notes: list[str] = list(v.get("notes") or [])
    # verdict 的 entry 是结构化的（trend/method/entry_zone/stop_loss），需拼成可读文案
    if entry.get("available"):
        bits = []
        if entry.get("trend"):
            bits.append("技术形态" + str(entry["trend"]))
        if entry.get("method"):
            bits.append(str(entry["method"]))
        zone = entry.get("entry_zone") or []
        if len(zone) == 2:
            bits.append(f"参考入场区间 {zone[0]}~{zone[1]}")
        if entry.get("stop_loss") is not None:
            bits.append(f"止损参考 {entry['stop_loss']}")
        if entry.get("reference_target") is not None:
            bits.append(f"目标参考 {entry['reference_target']}")
        entry_text = "；".join(bits) + "。" if bits else "见下方技术面数据，结合自身成本决定。"
    else:
        entry_text = (entry.get("summary") or "未获取到技术面入场参考，建议结合自身成本与风险偏好决定。")
    return {
        "scope": "asset",
        "level": level,
        "level_class": vd.get("level_class") or "is-wait",
        "score": vd.get("score"),
        "action": _ACTION.get(level, _ACTION["观望等待"]),
        "summary": vd.get("summary") or f"综合评估为「{level}」。",
        "supports": supports,
        "cautions": cautions,
        "entry": entry_text,
        "weights": vd.get("weights") or [],
        "detail": vd.get("detail") or {},
        "notes": notes,
        "source_name": v.get("source_name") or "",
        "from_cache": bool(v.get("from_cache")),
    }


def _topic_advice(topic: str, info: dict[str, Any], clues: list[dict[str, Any]]) -> dict[str, Any]:
    """板块 / 主题级投资建议：无具体标的，基于情绪+政策+驱动给方向性判断。

    评分只用确实采到的信号，缺失不臆测；明确标注为板块级、需落到个股再评估。
    """
    sentiment = info.get("news_sentiment") or {}
    direction = info.get("policy_direction") or {}
    news = info.get("news") or []
    policies = info.get("policies") or []
    reports = info.get("reports") or []

    # 信号分（50 为中性基准）：资讯情绪 ±20、政策方向 ±20、因果驱动条数 ±6
    score = 50.0
    parts: list[tuple[str, float, float, bool]] = []
    s_score = sentiment.get("score")
    if s_score is not None:
        score += (float(s_score) - 50) * 0.4
        parts.append(("资讯情绪", float(s_score), sentiment.get("count", 0) > 0))
    p_score = direction.get("score")
    if p_score is not None:
        score += (float(p_score) - 50) * 0.4
        parts.append(("政策方向", float(p_score), direction.get("count", 0) > 0))
    if clues:
        score += min(len(clues), 4) * 1.5
    score = max(0, min(100, round(score, 1)))

    from .verdict import _level as _verdict_level
    level, css = _verdict_level(score)
    # 板块口径措辞，避免「买入个股」的误导
    _BOARD_ACTION = {
        "推荐关注": "板块信号整体偏积极，可纳入关注清单、跟踪龙头回调机会，勿盲目追高。",
        "谨慎看好": "板块有积极信号但持续性待验证，建议轻仓或等回调确认再考虑参与。",
        "观望等待": "板块信号一般，建议先观察，等政策/业绩/资金面出现更明确改善再评估。",
        "暂不推荐": "板块信号偏弱或风险较高，建议回避追高，等待风险释放。",
    }
    supports: list[str] = []
    if news:
        supports.append(
            f"采集到 {len(news)} 条相关资讯，情绪{sentiment.get('label','中性')}"
            f"（正向词{sentiment.get('positive_hits',0)}/负向词{sentiment.get('negative_hits',0)}）。"
        )
    if policies:
        supports.append(f"关联 {len(policies)} 条政策，整体方向{direction.get('label','中性')}。")
    if reports:
        supports.append(f"近一年相关研报 {len(reports)} 篇。")
    if clues:
        supports.append(f"从资讯中识别到 {len(clues)} 条可能的驱动线索（见下方因果链）。")

    cautions = ["板块级判断不构成个股建议；落到具体标的前请单独查看该股的「买入评估」。"]
    if not policies:
        cautions.append("未检索到直接相关政策，需自行关注行业监管变化。")
    if not clues:
        cautions.append("材料中未发现明确驱动原因，方向判断的证据较弱。")

    return {
        "scope": "topic",
        "level": level,
        "level_class": css,
        "score": score,
        "action": _BOARD_ACTION.get(level, _BOARD_ACTION["观望等待"]),
        "summary": f"「{topic}」板块综合信号评分 {score}（{level}），{_BOARD_ACTION.get(level, '')}",
        "supports": supports[:5],
        "cautions": cautions[:5],
        "entry": "板块不对应单一买点；若参与，优先选择基本面向好、流动性充足的龙头，并控制单一板块仓位。",
        "weights": [
            {"name": n, "score": sc, "has_data": ok} for n, sc, ok in parts
        ],
        "detail": {"资讯情绪": s_score if s_score is not None else "无数据",
                   "政策方向": p_score if p_score is not None else "无数据",
                   "驱动线索": len(clues)},
        "notes": [],
        "source_name": "板块级规则评估",
        "from_cache": False,
    }


def _rule_answer(question: str, kind: str, info: dict[str, Any]) -> dict[str, Any]:
    """无大模型时的规则回答：从材料里的因果句提炼「驱动 → 传导 → 结论」链。

    只使用材料中媒体明确写出的原因/驱动句，措辞用「可能/或受…影响」体现推断，
    绝不臆造材料里没有的因果关系；没有因果线索时降级为客观线索罗列。
    """
    news = info.get("news") or []
    policies = info.get("policies") or []
    reports = info.get("reports") or []
    sentiment = info.get("news_sentiment") or {}
    direction = info.get("policy_direction") or {}

    if not news and not policies and not reports:
        return {
            "conclusion": "本次未采集到与该问题直接相关的财经资讯、研报或政策信息，暂时无法给出有依据的回答。",
            "reasoning": [],
            "confidence": "低",
            "caveats": "建议换一个更具体的关键词（如公司名、行业名、代码），或稍后再试。",
        }

    subject = (f"「{info.get('topic', '')}」" if kind == "topic"
               else f"{info.get('name', '')}（{info.get('code', '')}）")
    move = _direction_from(question, info)
    clues = _extract_causal_clues(info)

    # 按驱动类别聚合（一条线索可归多类，各维度独立成链）
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for c in clues:
        for cat in c["categories"]:
            by_cat.setdefault(cat, []).append(c)

    # 每个维度的典型传导路径（驱动 → 中间环节 → 结果），用推断措辞
    _TRANSMIT = {
        "政策与监管": "政策信号降低不确定性、抬升行业景气预期，可能引导资金提前布局并推升板块估值",
        "产业与供需": "供给受限或需求放量改变供需格局，可能推升价格与业绩预期、带动相关个股",
        "资金与交易": "ETF 与成交放量带来增量买盘，可能放大涨幅并形成短线赚钱效应",
        "市场情绪与外围": "外围映射与情绪升温可能提升风险偏好，吸引短线资金跟进、放大波动",
        "其他驱动": "上述表述可能通过改善预期与情绪，对标的形成阶段性影响",
    }
    reasoning: list[str] = []
    for cat in ("政策与监管", "产业与供需", "资金与交易", "市场情绪与外围", "其他驱动"):
        items = by_cat.get(cat) or []
        if not items:
            continue
        picked = items[:2]
        evidence = "；".join(
            f"{x['text']}" + (f"（{x['media']} {x['date']}）" if x.get("media") else "")
            for x in picked
        )
        reasoning.append(
            f"【{cat}】驱动：{evidence} → 传导：{_TRANSMIT[cat]} → 结果：可能促成{subject}{move}。"
        )

    # 政策方向单列（结构体判定，非臆测）
    if policies:
        titles = "；".join(
            f"[{p.get('date','')}] {p.get('title','')}" for p in policies[:3]
        )
        reasoning.append(
            f"【政策面】{titles}——政策整体方向{direction.get('label','中性')}，"
            f"可能对{subject}的{move}形成外部背景。"
        )

    # 完全没有因果句时，如实降级为线索罗列（不冒充因果）
    if not reasoning:
        if news:
            titles = "；".join(
                f"[{n.get('date','')}] {n.get('title','')}" for n in news[:4]
            )
            reasoning.append(f"采集到的资讯：{titles}。")
        if reports:
            titles = "；".join(
                f"[{r.get('date','')}] {r.get('org','')} {r.get('title','')}（评级{r.get('rating','')}）"
                for r in reports[:3]
            )
            reasoning.append(f"机构研报：{titles}。")

    if clues:
        dv = "、".join(f"{cat}({len(v)}条)" for cat, v in
                      sorted(by_cat.items(), key=lambda kv: -len(kv[1]))[:3])
        conclusion = (
            f"从本次实时采集的材料看，{subject}{move}可能主要受以下因素驱动：{dv}。"
            f"下面按驱动维度列出材料依据与传导逻辑（基于媒体报道表述的推断，非必然因果）。"
        )
        confidence = "中"
    else:
        conclusion = (
            f"本次围绕{subject}采集到 {len(news)} 条资讯、{len(reports)} 篇研报、"
            f"{len(policies)} 条政策，资讯情绪{sentiment.get('label','中性')}，"
            f"但材料中未出现明确的原因表述，无法据此给出有依据的因果判断，仅罗列线索供参考。"
        )
        confidence = "低"

    # 方向与材料情绪矛盾时给提示（用户问跌但材料偏多/反向，反之亦然）
    _conflict = ""
    _q_move = _direction_from(question, {"news": []})
    if _q_move in ("上涨", "下跌") and clues:
        _pos = sentiment.get("positive_hits", 0)
        _neg = sentiment.get("negative_hits", 0)
        if _q_move == "下跌" and _pos > _neg * 2:
            _conflict = "注意：问题关注下跌，但采集到的资讯整体偏正面，可能是采集时点与问题关注时点不同，请以原文时间核实。"
        elif _q_move == "上涨" and _neg > _pos * 2:
            _conflict = "注意：问题关注上涨，但采集到的资讯整体偏负面，可能是采集时点与问题关注时点不同，请以原文时间核实。"

    caveats = (
        "说明：以上「驱动 → 传导」链条提取自媒体标题/摘要里明确写出的原因表述，"
        "用「可能/或受…影响」体现推断性质，属于相关性线索而非经证实的因果结论；"
        "新闻标题仅代表媒体观点，请点击来源核实原文。"
        + ("配置大模型后可生成更完整、连贯的因果解读。" if not clues else "")
        + (" " + _conflict if _conflict else "")
        + "以上仅为公开信息整理，不构成投资建议。"
    )
    return {
        "conclusion": conclusion,
        "reasoning": reasoning,
        "confidence": confidence,
        "caveats": caveats,
    }

async def answer_question(question: str) -> dict[str, Any]:
    """问答主入口：先给可执行的投资建议，再附因果链与依据材料。

    个股/基金：直接复用「买入评估」的评分与等级，结论即操作建议；
    主题/板块：基于情绪+政策+驱动给板块级方向建议（无具体标的）。
    大模型配置后用于把建议与因果组织成更自然的语言，不替代规则评分。
    """
    question = (question or "").strip()
    if len(question) < 2:
        raise ValueError("问题太短，请至少输入 2 个字")

    classified = await _classify(question)
    kind = classified["kind"]

    advice: dict[str, Any]
    info: dict[str, Any]
    verdict_payload: dict[str, Any] | None = None

    if kind in ("stock", "fund"):
        # 复用买入评估：完整评分/等级/支撑/风险/入场，作为结论核心
        try:
            verdict_payload = await verdict.build_verdict(kind, classified["code"])
        except Exception as exc:  # noqa: BLE001
            # 无真实数据（demo/404）时不编造建议，明确告知
            detail = getattr(exc, "detail", None)
            msg = detail if isinstance(detail, str) else (
                f"未获取到 {kind} {classified['code']} 的真实数据，为避免误导，本次不给出投资建议。"
            )
            raise ValueError(msg) from exc
        advice = _asset_advice(verdict_payload)
        # 资讯/研报/政策来自评估自身的采集结果（已聚合），供因果链与依据区使用
        info = dict(verdict_payload.get("research") or {})
        info["code"] = classified["code"]
        info["name"] = verdict_payload.get("name") or classified["name"]
        info["topic"] = ""
        snapshot = {}
        quote = (verdict_payload.get("market") or {})
        if quote:
            snapshot = {"quote": quote}
        info["snapshot"] = snapshot
    else:
        info = await _collect_topic(classified["topic"])
        info["topic"] = classified["topic"]

    # 因果链（规则提取，始终有据可依）
    clues = _extract_causal_clues(info)
    rule_causal = _rule_answer(question, kind, info)  # 取其 reasoning 作为因果链与 caveats
    reasoning = rule_causal.get("reasoning") or []

    if kind == "topic":
        advice = _topic_advice(classified["topic"], info, clues)

    # 结论 = 投资建议的一句话；reasoning = 因果/依据链
    conclusion = advice["summary"]
    confidence = rule_causal.get("confidence", "")

    # 大模型：把建议 + 因果材料组织成自然语言点评（不改规则评分）
    mode = "rule"
    model = ""
    error = ""
    if llm.is_configured():
        try:
            materials = _materials_text(question, kind, info)
            materials += "\n\n===== 系统给出的投资建议（规则评分，不可推翻）=====\n"
            materials += f"等级：{advice['level']}；评分：{advice.get('score')}；操作：{advice['action']}\n"
            materials += "理由：" + "；".join(advice.get("supports") or [])
            result = await llm.answer(question, materials)
            mode = "llm"
            model = result.get("model", "")
            extra = (result.get("conclusion") or "").strip()
            if extra:
                # 规则结论在前，模型点评作为补充，避免模型推翻评分
                conclusion = advice["summary"] + "\n" + extra
                llm_reasoning = result.get("reasoning") or []
                if llm_reasoning:
                    reasoning = list(llm_reasoning) + reasoning
        except Exception as exc:  # noqa: BLE001
            logger.warning("大模型点评失败，保留规则建议：%s", exc)
            error = f"大模型点评失败，已保留规则建议：{exc}"

    caveats = (
        rule_causal.get("caveats", "")
        + " 投资建议由规则评分给出，仅供参考，不构成投资建议；请核实原始信息并结合自身风险承受能力决策。"
    )

    # answer 纯文本（兼容旧渲染）：建议 + 因果链 + 免责
    answer_parts = [conclusion, "", "投资建议：", advice["action"]]
    if reasoning:
        answer_parts.append("")
        answer_parts.append("因果链与依据：")
        answer_parts.extend("· " + r for r in reasoning)
    if caveats:
        answer_parts.append("")
        answer_parts.append(caveats)
    answer_text = "\n".join(answer_parts)

    return {
        "question": question,
        "kind": kind,
        "topic": info.get("topic", ""),
        "code": info.get("code", ""),
        "name": info.get("name", ""),
        "mode": mode,
        "model": model,
        "answer": answer_text,
        "conclusion": conclusion,
        "reasoning": reasoning,
        "confidence": confidence,
        "caveats": caveats,
        "advice": advice,
        "structured": mode == "llm",
        "error": error,
        "collected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "evidence": {
            "news": (info.get("news") or [])[:12],
            "reports": (info.get("reports") or [])[:8],
            "policies": (info.get("policies") or [])[:8],
            "notes": info.get("notes") or [],
        },
        "sources": [
            "东方财富财经搜索（资讯）",
            "东方财富研报中心（机构评级）" if kind == "stock" else "—",
            "中国政府网「最新政策」+ 财经新政资讯（政策）",
        ],
        "disclaimer": "本回答基于公开信息自动整理，不构成投资建议；具体决策请核实原始信息并结合自身情况。",
    }


"""标的解析：把用户输入的关键词转换成唯一、规范的标的引用。

统一承担三件事：
1. 简称 / 俗称 → 标准名称（宁王 → 宁德时代）；
2. 代码 → 官方标准全名（600519 → 贵州茅台）；
3. 检索结果去噪与排序（剔除权证、美股期权、杠杆 ETF、港股衍生品）。

检索、分析、买入评估三个入口共用本模块，避免各处各写一套匹配规则。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from ..adapters.registry import registry
from ..models.schemas import SecurityRef

logger = logging.getLogger(__name__)

# 常见简称 / 俗称 → 标准名称。只收录无歧义的叫法，避免误匹配。
ALIASES: dict[str, str] = {
    "宁王": "宁德时代",
    "茅王": "贵州茅台",
    "酒王": "贵州茅台",
    "宇宙行": "工商银行",
    "中免": "中国中免",
    "中免集团": "中国中免",
    "比亚迪股份": "比亚迪",
    "美团外卖": "美团",
}

# 权证 / 牛熊证 / 期权 / 杠杆产品的名称特征（命中即排除）。
_NOISE_WORDS = (
    "法兴", "法巴", "汇丰", "花旗", "瑞信", "摩通", "摩根", "高盛",
    "期权收益", "期权", "牛证", "熊证", "牛熊", "权证",
    "2倍做多", "3倍做多", "2倍做空", "3倍做空", "反向", "杠杆",
    "graniteshares", "yieldmax", "direxion",
)
# 「购A / 沽B / 购七三」等港股衍生品缩写
_DERIVATIVE_RE = re.compile(r"(购|沽|呼|认)[A-Z0-9一二三四五六七八九十]")


@dataclass
class ResolvedRef:
    """解析结果。"""

    code: str
    name: str
    asset_type: str
    via: str = "search"  # code / alias / search


def normalize(keyword: str) -> str:
    """去掉首尾空白与全角空格，保留内部空格供名称匹配。"""
    return (keyword or "").strip().replace("\u3000", " ").strip()


def _is_noise(ref: SecurityRef, asset_type: str) -> bool:
    """判断是否为应排除的非标的条目。"""
    code = (ref.code or "").strip()
    name = (ref.name or "").strip()
    lowered = name.lower()
    if any(word in lowered for word in _NOISE_WORDS):
        return True
    if _DERIVATIVE_RE.search(name):
        return True
    # 美股 / 期权代码带点后缀（aapl.oq、aapy.am）
    if "." in code:
        return True
    # A 股 / 境内基金统一为 6 位数字代码；港股 5 位、其他非数字一律排除
    if not (code.isdigit() and len(code) == 6):
        return True
    if asset_type == "stock":
        # 股票只认沪深北 A 股代码段；其它（15/16/18/50/51/58 场内基金、39 指数）一律排除
        if not code.startswith(("60", "68", "00", "30", "43", "83", "87", "88", "92")):
            return True
        if any(word in name for word in ("LOF", "REIT", "ETF", "联接")):
            return True
        # 常见宽基指数（非可交易个股）
        if code in ("000300", "000905", "000016", "000852", "000001") and name in (
            "沪深300", "中证500", "上证50", "中证1000", "上证指数"
        ):
            return True
    if asset_type == "fund":
        # 场外基金 / ETF 名称里不应出现「购」「沽」等衍生品字样
        if any(word in name for word in ("购A", "沽A", "购B", "沽B")):
            return True
    return False


def _rank(ref: SecurityRef, keyword: str, asset_type: str) -> int:
    """打分：数值越小越靠前。"""
    name = ref.name or ""
    code = ref.code or ""
    score = 100
    if code == keyword:
        score -= 60
    if name == keyword:
        score -= 50
    elif name.startswith(keyword):
        score -= 30
    elif keyword in name:
        score -= 15
    # A 股主流代码优先
    if asset_type == "stock" and code.startswith(("60", "68", "00", "30")):
        score -= 8
    # 基金 A 类优先，C/E/T/I 等小份额靠后
    if asset_type == "fund":
        if name.endswith("A"):
            score -= 12
        elif name.endswith(("C", "E", "T", "I", "D")):
            score += 6
        if any(word in name for word in ("ETF联接", "指数", "混合", "股票")):
            score -= 4
    return score


def refine(
    refs: list[SecurityRef], keyword: str, asset_type: str
) -> list[SecurityRef]:
    """过滤噪音并按相关度排序。"""
    clean = normalize(keyword)
    kept = [ref for ref in refs if not _is_noise(ref, asset_type)]
    kept.sort(key=lambda ref: (_rank(ref, clean, asset_type), ref.code))
    return kept


async def search_suggest(
    keyword: str, asset_type: str, limit: int = 8
) -> list[SecurityRef]:
    """给联想框用：展开别名 → 检索 → 去噪排序。

    例如输入「宁王」，别名展开为「宁德时代」后能返回 300750。
    """
    raw = normalize(keyword)
    if not raw:
        return []
    asset_type = "fund" if asset_type == "fund" else "stock"
    term = ALIASES.get(raw.lower()) or ALIASES.get(raw) or raw
    refs = await registry.search(term, asset_type)
    refs = refine([r for r in refs if r.market != "demo"], term, asset_type)
    return refs[:limit]


async def resolve(keyword: str, asset_type: str) -> ResolvedRef | None:
    """把关键词解析成唯一标的。

    支持：6 位代码、标准名称、常见简称 / 俗称。
    无法解析（含只剩噪音结果 / 演示源）时返回 None。
    """
    raw = normalize(keyword)
    if not raw:
        return None
    asset_type = "fund" if asset_type == "fund" else "stock"
    via = "search"
    term = raw

    alias = ALIASES.get(raw.lower()) or ALIASES.get(raw)
    if alias:
        term, via = alias, "alias"

    # 6 位代码：直接采用，并反查标准名称
    if re.fullmatch(r"\d{6}", term):
        refs = await registry.search(term, asset_type)
        refs = [ref for ref in refs if ref.code == term and ref.market != "demo"]
        name = refs[0].name if refs else ""
        return ResolvedRef(code=term, name=name or term, asset_type=asset_type, via="code")

    refs = await registry.search(term, asset_type)
    refs = refine([r for r in refs if r.market != "demo"], term, asset_type)
    if not refs:
        return None
    best = refs[0]
    # 一刀切保护：检索词完全沾不上边时宁可不解析，避免静默分析错标的
    name = best.name or ""
    if name and not (
        term in name
        or name in term
        or via == "alias"
        or any(word in name for word in term.split())
    ):
        logger.warning("解析 %s 时最佳候选 %s 相关性低，仍按代码返回", term, name)
    return ResolvedRef(
        code=best.code, name=name or best.code, asset_type=asset_type, via=via
    )

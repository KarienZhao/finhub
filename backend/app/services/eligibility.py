"""普通证券账户可购买性判断。

按沪深北交易所的交易规则，根据股票代码与名称判断：
- 所属板块（沪市主板 / 深市主板 / 创业板 / 科创板 / 北交所）
- 是否为 ST / *ST / 退市整理期等风险警示标的
- 普通证券账户是否可以直接买入，若需要额外权限则说明开通条件。

这是**规则判断**，不依赖行情接口的实时性；名称用于识别 ST / 退市状态，
由调用方从已解析的标的信息中传入。
"""
from __future__ import annotations

from typing import Any


# 板块规则：(代码前缀元组, 板块名, 市场, 是否需额外权限, 权限说明)
_BOARD_RULES: tuple[tuple[tuple[str, ...], str, str, bool, str], ...] = (
    (("688", "689"), "科创板", "上交所", True,
     "需开通科创板交易权限：申请前 20 个交易日日均证券资产 ≥ 50 万元，"
     "且具备 24 个月以上证券交易经验，风险测评达到相应等级。"),
    (("300", "301"), "创业板", "深交所", True,
     "需开通创业板交易权限：申请前 20 个交易日日均证券资产 ≥ 10 万元，"
     "且具备 24 个月以上证券交易经验（2020 年注册制后新规）。"),
    (("920", "43", "83", "87", "88"), "北交所", "北交所", True,
     "需开通北交所交易权限：申请前 20 个交易日日均证券资产 ≥ 50 万元，"
     "且具备 24 个月以上证券交易经验。"),
    (("605", "601", "603", "600"), "沪市主板", "上交所", False,
     "普通证券账户开通后即可买入，无额外资产或经验门槛。"),
    (("000", "001", "002", "003"), "深市主板", "深交所", False,
     "普通证券账户开通后即可买入，无额外资产或经验门槛。"),
)

# 退市整理期股票常见名称后缀
_DELIST_SUFFIX = ("退",)


def _board_of(code: str) -> dict[str, Any]:
    for prefixes, board, exchange, need_perm, note in _BOARD_RULES:
        if code.startswith(prefixes):
            return {
                "board": board,
                "exchange": exchange,
                "needs_permission": need_perm,
                "permission_note": note,
            }
    return {
        "board": "未知板块",
        "exchange": "未知",
        "needs_permission": True,
        "permission_note": "无法识别该代码所属板块，请核对代码是否正确。",
    }


def check(code: str, name: str = "") -> dict[str, Any]:
    """判断一只股票普通证券账户是否可买，返回结构化结论。"""
    code = (code or "").strip()
    name = (name or "").strip()
    board = _board_of(code)

    risk_flags: list[str] = []
    # 名称中的 ST / *ST（如「ST 华通」「*ST 海航」）统一视为风险警示
    if "ST" in name.upper():
        risk_flags.append("ST / *ST 风险警示")
    if name.endswith(_DELIST_SUFFIX) or "退市" in name:
        risk_flags.append("退市整理期")

    can_buy = True
    conditions: list[str] = []
    cautions: list[str] = []

    if board["needs_permission"]:
        can_buy = False
        conditions.append(board["permission_note"])

    if "ST / *ST 风险警示" in risk_flags:
        conditions.append(
            "该股已被实施风险警示（ST / *ST）：普通账户可交易，但首次买入前需签署"
            "《风险揭示书》并确认知晓退市、波动等风险。"
        )
        cautions.append("ST / *ST 股票波动大、存在退市风险，交易制度（涨跌幅 5%）与主板不同。")

    if "退市整理期" in risk_flags:
        can_buy = False
        conditions.append(
            "该股处于退市整理期：普通账户通常无法买入，仅符合条件的投资者可卖出或参与"
            "退市整理期交易，且需签署专门的风险揭示书。"
        )
        cautions.append("退市整理期股票面临终止上市风险，流动性差，价格波动剧烈。")

    if board["board"] == "未知板块":
        can_buy = False

    if board["board"] in ("科创板", "创业板", "北交所"):
        cautions.append(
            f"{board['board']}涨跌幅限制为 20%（北交所 30%），与主板 10% 不同，波动更大。"
        )

    if can_buy:
        verdict = "可以直接买入"
        summary = f"{board['board']}标的，普通证券账户开通后即可买入，无额外权限门槛。"
    else:
        verdict = "需满足条件后才可买入"
        summary = f"{board['board']}标的，普通证券账户需先满足相应条件/开通权限后才可买入。"

    return {
        "code": code,
        "name": name,
        "board": board["board"],
        "exchange": board["exchange"],
        "can_buy": can_buy,
        "verdict": verdict,
        "summary": summary,
        "risk_flags": risk_flags,
        "conditions": conditions,
        "cautions": cautions,
        "disclaimer": "本结论依据公开交易规则自动生成，仅供开户与交易前参考，不构成投资建议；"
                      "具体以券商与交易所最新规定为准。",
    }

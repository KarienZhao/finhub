"""三大报表 Excel 导出。

把已采集的资产负债表 / 利润表 / 现金流量表归一化成一份 xlsx：
每张报表一个工作表，行为科目（中文名），列为各报告期，和前端展示保持一致。
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..adapters.eastmoney import STATEMENT_LABELS
from ..models.schemas import DatasetBundle

# (DatasetBundle 字段名, Excel 工作表名)
SHEETS: tuple[tuple[str, str], ...] = (
    ("balance", "资产负债表"),
    ("income", "利润表"),
    ("cashflow", "现金流量表"),
)

# 导出最多保留的报告期数量，避免列数过多影响阅读
MAX_PERIODS = 20

_HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_TITLE_FONT = Font(bold=True, size=13, color="1F4E79")
_KEY_FONT = Font(bold=True)
_TOTAL_FILL = PatternFill("solid", fgColor="EAF1F8")
_THIN = Side(style="thin", color="D9E2F3")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_MONEY_FMT = '#,##0.00;[Red]-#,##0.00'
_RATIO_FMT = '0.00;[Red]-0.00'

# 需要在工作表中加粗的合计类科目
_TOTAL_KEYS = {
    "TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY",
    "TOTAL_OPERATE_INCOME", "TOTAL_OPERATE_COST", "OPERATE_PROFIT",
    "TOTAL_PROFIT", "PARENT_NETPROFIT", "DEDUCT_PARENT_NETPROFIT",
    "NETCASH_OPERATE", "NETCASH_INVEST", "NETCASH_FINANCE", "END_CCE",
}


def _pick_periods(rows: list[Any], period: str) -> list[Any]:
    """按「仅年报 / 全部报告期」筛选，并限制最大期数。"""
    if period == "annual":
        annual = [row for row in rows if getattr(row, "is_annual", False)]
        if annual:
            return annual[:MAX_PERIODS]
    return list(rows[:MAX_PERIODS])


def _ordered_keys(rows: list[Any]) -> list[str]:
    """按 STATEMENT_LABELS 中的顺序排列科目，未知科目追加在后面。"""
    present: set[str] = set()
    for row in rows:
        present.update((row.items or {}).keys())
    ordered = [key for key in STATEMENT_LABELS if key in present]
    ordered.extend(sorted(key for key in present if key not in STATEMENT_LABELS))
    return ordered


def _style_sheet(ws: Any, rows: list[Any], keys: list[str]) -> None:
    """设置列宽、冻结窗格与边框。"""
    ws.column_dimensions["A"].width = 24
    for index in range(len(rows)):
        ws.column_dimensions[get_column_letter(index + 2)].width = 18
    ws.freeze_panes = "B3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(rows) + 1)}{len(keys) + 2}"

    for row in ws.iter_rows(min_row=2, max_row=len(keys) + 2, max_col=len(rows) + 1):
        for cell in row:
            cell.border = _BORDER
            if cell.row == 2:
                continue
            cell.alignment = Alignment(horizontal="right", vertical="center")


def build_workbook(
    bundle: DatasetBundle, period: str = "annual"
) -> bytes:
    """根据分析结果生成三大报表 xlsx，返回文件字节。"""
    workbook = Workbook()
    workbook.remove(workbook.active)

    name = (bundle.name or "").strip()
    code = bundle.code
    display = f"{name}（{code}）" if name else code

    for field, title in SHEETS:
        sheet = workbook.create_sheet(title)
        periods = _pick_periods(getattr(bundle, field) or [], period)
        keys = _ordered_keys(periods)

        # 标题行
        sheet.cell(row=1, column=1, value=f"{display} · {title}")
        sheet.merge_cells(
            start_row=1, start_column=1, end_row=1,
            end_column=max(2, len(periods) + 1),
        )
        sheet.cell(row=1, column=1).font = _TITLE_FONT

        # 表头：科目 + 各报告期
        sheet.cell(row=2, column=1, value="科目")
        for index, statement in enumerate(periods, start=2):
            label = statement.period_label or statement.report_date or "—"
            cell = sheet.cell(row=2, column=index, value=label)
            cell.alignment = Alignment(horizontal="center", vertical="center")

        # 数据行
        for row_index, key in enumerate(keys, start=3):
            label = STATEMENT_LABELS.get(key, key)
            key_cell = sheet.cell(row=row_index, column=1, value=label)
            if key in _TOTAL_KEYS:
                key_cell.font = _KEY_FONT
                key_cell.fill = _TOTAL_FILL
            is_ratio = key.endswith("RATIO") or "%" in label
            for col_index, statement in enumerate(periods, start=2):
                value = (statement.items or {}).get(key)
                if value is None:
                    continue
                cell = sheet.cell(row=row_index, column=col_index, value=value)
                cell.number_format = _RATIO_FMT if is_ratio else _MONEY_FMT
                if key in _TOTAL_KEYS:
                    cell.font = _KEY_FONT
                    cell.fill = _TOTAL_FILL

        if not periods or not keys:
            sheet.cell(row=2, column=2, value="暂无数据")
        _style_sheet(sheet, periods or [None], keys)

    # 说明页
    note = workbook.create_sheet("数据说明")
    lines = [
        ("标的", display),
        ("报告期范围", "仅年报" if period == "annual" else "全部报告期"),
        ("金额单位", "元（比率类科目为 %）"),
        ("数据来源", bundle.source_name or "公开数据接口"),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("说明", "数据来自公开财报接口，仅供参考，不构成投资建议。"),
    ]
    for index, (key, value) in enumerate(lines, start=1):
        note.cell(row=index, column=1, value=key).font = Font(bold=True)
        note.cell(row=index, column=2, value=value)
    note.column_dimensions["A"].width = 16
    note.column_dimensions["B"].width = 64

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def is_demo(bundle: DatasetBundle) -> bool:
    """是否为兜底的虚构演示数据（不允许导出成看似真实的财报）。"""
    if "演示" in (bundle.source_name or ""):
        return True
    return any("演示数据" in note for note in (bundle.notes or []))


# ---------------------------------------------------------------------- 比率明细

# (series 字段, 指标名, 格式, 指标含义) —— 与前端 RATIO_ROWS 一一对应
RATIO_ROWS: tuple[tuple[str, str, str, str], ...] = (
    ("revenue", "营业总收入", "money", "报告期内经营活动取得的全部收入，观察规模与成长性的第一指标。"),
    ("net_profit", "归母净利润", "money", "扣除全部成本税费后归属母公司股东的利润，直接衡量为股东赚到多少钱。"),
    ("deduct_net_profit", "扣非归母净利润", "money", "剔除一次性损益（出售资产、政府补助等）后的净利润，反映主业真实盈利。"),
    ("gross_margin", "销售毛利率", "pct", "（营业收入-营业成本）/营业收入，每 1 元收入扣除直接成本后的利润空间。"),
    ("net_margin", "销售净利率", "pct", "净利润/营业收入，每 1 元收入最终转化为多少利润。"),
    ("roe", "ROE（加权）", "pct", "净利润/加权平均净资产，股东每 1 元投入一年能赚多少，衡量长期回报的核心指标。"),
    ("roa", "总资产收益率", "pct", "净利润/平均总资产，衡量全部资产（不分股东还是债权人出资）的赚钱效率。"),
    ("revenue_yoy", "营收同比", "pct", "营业收入较上年同期的增速，判断成长快慢；持续两位数增长通常代表处于扩张期。"),
    ("profit_yoy", "净利同比", "pct", "净利润较上年同期的增速，与营收同比对比可看出规模是否带来利润。"),
    ("debt_ratio", "资产负债率", "pct", "总负债/总资产，40%-60% 较常见；高于 70% 偿债压力偏大（银行等金融类除外）。"),
    ("current_ratio", "流动比率", "num", "流动资产/流动负债，衡量短期偿债能力，2 左右通常较健康，过低警惕流动性风险。"),
    ("asset_turnover", "总资产周转率", "num", "营业收入/平均总资产，同样的资产做了多少生意，越高运营效率越高。"),
    ("equity_multiplier", "权益乘数", "num", "总资产/股东权益，财务杠杆的度量，越大杠杆越高、ROE 被放大但风险也放大。"),
    ("ocf", "经营现金流净额", "money", "经营活动实际收付的现金净额，用来验证利润的“含金量”。"),
    ("fcf", "自由现金流", "money", "经营现金流净额-资本开支，企业还完投资后可自由支配的现金。"),
    ("ocf_to_profit", "净现比", "num", "经营现金流/净利润，接近或大于 1 说明利润有真金白银支撑，长期偏低需警惕。"),
    ("cash_to_revenue", "收现比", "num", "销售商品收到的现金/营业收入，大于 1 说明回款良好、收入质量高。"),
    ("inventory_days", "存货周转天数", "num", "存货变现平均需要的天数，越短说明存货管理与销售能力越好。"),
    ("receivable_days", "应收周转天数", "num", "收回应收账款平均需要的天数，越短回款越快，越长越可能积压坏账。"),
    ("expense_ratio", "三费占比", "pct", "（销售+管理+财务费用）/营业收入，衡量费用管控能力，越低经营越“省”。"),
)

MAX_RATIO_PERIODS = 12


def build_ratio_workbook(
    series: list[dict], display: str, source_name: str = ""
) -> bytes:
    """把财务分析的多期比率序列导出成 xlsx（含指标说明列）。"""
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("比率明细")
    periods = list(series[:MAX_RATIO_PERIODS])

    sheet.cell(row=1, column=1, value=f"{display} · 财务比率明细（多期）")
    sheet.merge_cells(
        start_row=1, start_column=1, end_row=1, end_column=max(4, len(periods) + 2)
    )
    sheet.cell(row=1, column=1).font = _TITLE_FONT

    headers = ("指标", "说明", *(p.get("period_label") or p.get("report_date") or "—" for p in periods))
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row=2, column=column, value=header)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row_index, (key, label, kind, hint) in enumerate(RATIO_ROWS, start=3):
        sheet.cell(row=row_index, column=1, value=label).font = _KEY_FONT
        hint_cell = sheet.cell(row=row_index, column=2, value=hint)
        hint_cell.alignment = Alignment(wrap_text=True, vertical="center")
        number_format = _MONEY_FMT if kind == "money" else _RATIO_FMT
        for column, point in enumerate(periods, start=3):
            value = point.get(key)
            if value is None:
                continue
            cell = sheet.cell(row=row_index, column=column, value=value)
            cell.number_format = number_format

    sheet.column_dimensions["A"].width = 18
    sheet.column_dimensions["B"].width = 60
    for column in range(len(periods)):
        sheet.column_dimensions[get_column_letter(column + 3)].width = 15
    sheet.freeze_panes = "C3"
    for row in sheet.iter_rows(min_row=2, max_row=len(RATIO_ROWS) + 2, max_col=len(periods) + 2):
        for cell in row:
            cell.border = _BORDER
            if cell.row > 2 and cell.column > 2:
                cell.alignment = Alignment(horizontal="right", vertical="center")

    note = workbook.create_sheet("数据说明")
    lines = [
        ("标的", display),
        ("报告期数量", f"{len(periods)} 期（最多导出 {MAX_RATIO_PERIODS} 期）"),
        ("单位", "金额为元；比率类为 % 或倍数 / 天数，详见指标说明列"),
        ("数据来源", source_name or "公开数据接口"),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("说明", "指标由三大报表与业绩指标推导，仅供参考，不构成投资建议。"),
    ]
    for index, (key, value) in enumerate(lines, start=1):
        note.cell(row=index, column=1, value=key).font = Font(bold=True)
        note.cell(row=index, column=2, value=value)
    note.column_dimensions["A"].width = 16
    note.column_dimensions["B"].width = 64

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def ratio_export_filename(name: str, code: str) -> str:
    """生成安全的比率明细下载文件名。"""
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", (name or "").strip())
    safe = re.sub(r"\s+", "", safe)[:60]
    base = f"{safe}_{code}_财务比率明细.xlsx" if safe else f"{code}_财务比率明细.xlsx"
    return base


def export_filename(name: str, code: str) -> str:
    """生成安全的中文下载文件名。"""
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", (name or "").strip())
    safe = re.sub(r"\s+", "", safe)[:60]
    base = f"{safe}_{code}_三大报表.xlsx" if safe else f"{code}_三大报表.xlsx"
    return base

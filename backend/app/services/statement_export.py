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


def export_filename(name: str, code: str) -> str:
    """生成安全的中文下载文件名。"""
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", (name or "").strip())
    safe = re.sub(r"\s+", "", safe)[:60]
    base = f"{safe}_{code}_三大报表.xlsx" if safe else f"{code}_三大报表.xlsx"
    return base

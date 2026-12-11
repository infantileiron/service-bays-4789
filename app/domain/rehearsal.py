"""试车单预演与备用检修班表启用的领域规则。

规则全部是纯函数，便于并发预演和单元测试：
- 命中：实际排入的泊位与试车单上的首选泊位一致（首选写"无位"时，实际也排不进才算命中）。
- 待补车宽：单上预计"无位"但漏填车宽，无法判定，预演里始终记为待补，不计入命中。
- 补上的车宽即使够窄、实际排进了泊位，因与单上预计（无位）不符，仍不算命中。
"""

from dataclasses import dataclass

# 新表让首批车提前开工的分钟数。
EARLY_START_MINUTES = 30
# 值班室这班最多接得下的核位电话数（题述 15 通）。
DEFAULT_PHONE_CAPACITY = 15
NO_SLOT = "无位"
SHEET_TABLES = ("old", "new")


@dataclass(frozen=True)
class Sheet:
    sheet_id: str
    preferred: str          # 首选泊位 id，或 NO_SLOT（预计无位）
    width: object           # 整数车宽（cm），None 表示漏填待补


def _open_bays(records):
    """从发布快照里取开放泊位，按 id 排序保证预演结果确定。"""
    bays = [row for row in records if row.get("kind") == "bay" and row.get("state") == "open"]
    return sorted(bays, key=lambda row: row["id"])


def parse_sheets(payload, bays):
    raw = payload.get("sheets")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 1000:
        raise ValueError("supply between 1 and 1000 trial sheets")
    bay_ids = {bay["id"] for bay in bays}
    sheets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("each sheet must be an object")
        sheet_id = item.get("sheet_id")
        if not isinstance(sheet_id, str) or not sheet_id.strip() or len(sheet_id) > 80:
            raise ValueError("sheet_id must be a non-empty string")
        if sheet_id in seen:
            raise ValueError(f"duplicate sheet_id: {sheet_id}")
        seen.add(sheet_id)
        preferred = item.get("preferred")
        if not isinstance(preferred, str) or not preferred.strip():
            raise ValueError("preferred bay or 无位 required")
        if preferred != NO_SLOT and preferred not in bay_ids:
            raise ValueError(f"unknown preferred bay: {preferred}")
        width = item.get("width_cm", None)
        if width is not None and (type(width) is not int or not 100 <= width <= 450):
            raise ValueError("width_cm must be an integer from 100 through 450 when present")
        sheets.append(Sheet(sheet_id.strip(), preferred, width))
    return sheets


def actual_bay(sheet, bays):
    """按车宽决定实际能排到的泊位。

    优先首选泊位；首选关闭/容纳不下时，落到第一个够宽的开放泊位；
    都进不去返回 NO_SLOT。车宽漏填时无法判定，返回 None。
    """
    if sheet.width is None:
        return None

    def fits(bay):
        return int(bay["width_cm"]) >= sheet.width

    preferred = next((bay for bay in bays if bay["id"] == sheet.preferred), None)
    if preferred is not None and fits(preferred):
        return preferred["id"]
    alternative = next((bay for bay in bays if fits(bay)), None)
    return alternative["id"] if alternative is not None else NO_SLOT


def classify(sheet, bays):
    """返回单张试车单的预演分类与实际泊位。"""
    if sheet.width is None:
        return {"sheet_id": sheet.sheet_id, "preferred": sheet.preferred,
                "actual": None, "hit": False, "outcome": "pending_width"}
    actual = actual_bay(sheet, bays)
    hit = actual == sheet.preferred
    if sheet.preferred == NO_SLOT:
        # 预计无位且确实无位才算命中；补宽后实际排进泊位（与预计不符）不算命中。
        outcome = "hit" if hit else "placed_after_width"
    else:
        outcome = "hit" if hit else ("too_wide" if actual == NO_SLOT else "different_bay")
    return {"sheet_id": sheet.sheet_id, "preferred": sheet.preferred,
            "actual": actual, "hit": hit, "outcome": outcome}


def run_rehearsal(payload, records):
    """对整批试车单做预演，统计命中、待补车宽和逐单结果。"""
    bays = _open_bays(records)
    if not bays:
        raise ValueError("no open bay is available for rehearsal")
    sheets = parse_sheets(payload, bays)
    cases = [classify(sheet, bays) for sheet in sheets]
    hits = sum(1 for case in cases if case["hit"])
    pending = sum(1 for case in cases if case["outcome"] == "pending_width")
    placed_after_width = sum(1 for case in cases if case["outcome"] == "placed_after_width")
    too_wide = sum(1 for case in cases if case["outcome"] == "too_wide")
    different = sum(1 for case in cases if case["outcome"] == "different_bay")
    return {
        "total": len(cases),
        "hits": hits,
        "pending_width": pending,
        "non_hits": len(cases) - hits - pending,
        "breakdown": {"hit": hits, "pending_width": pending, "too_wide": too_wide,
                      "different_bay": different, "placed_after_width": placed_after_width},
        "cases": cases,
    }


def recommend(report, phone_capacity):
    """生成班表启用建议。

    新表能抢出提前开工的半小时，代价是漏填车宽的车要逐辆电话核位；
    值班室接得下这些电话就用新表，否则退回旧表（零电话、按原安排进场）。
    """
    pending = report["pending_width"]
    if pending <= phone_capacity:
        return {"table": "new", "phone_checks": pending,
                "early_start_minutes": EARLY_START_MINUTES,
                "reason": f"new table starts {EARLY_START_MINUTES} minutes early and the duty room can take "
                          f"{pending} width verification calls within its capacity of {phone_capacity}"}
    return {"table": "old", "phone_checks": 0, "early_start_minutes": 0,
            "reason": f"{pending} width verification calls exceed the duty room capacity of "
                      f"{phone_capacity}; keep the old table so no driver waits on a call"}


def phone_checks_for(table, report):
    """按选定班表计算需要电话核位的车辆数。"""
    if table not in SHEET_TABLES:
        raise ValueError("table must be 'old' or 'new'")
    return report["pending_width"] if table == "new" else 0

"""水质指标评价工具：统一区分「缺测、有效实测、确实超范围」三类结果。

设计约定（评价口径）：
- 缺测：字段未填、为空字符串/None 或不可解析。缺测不产生告警、不扣健康度分，
  只能作为「待补测」处理，严禁把缺测伪造成 0.0 参与阈值判定。
- 有效实测：明确填入的数值，包括明确填写的 0.0，一律按现行阈值正常判定；
  落在阈值区间内为正常，越界为超限（异常证据）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# 现行水质阈值（与原跨模块管道保持一致）
PH_MIN, PH_MAX = 6.5, 8.5
DO_MIN = 4.0
TURBIDITY_MAX = 25.0

# 三类评价结果
MISSING = "缺测"
VALID = "有效实测"
OUT_OF_RANGE = "超出范围"


@dataclass(frozen=True)
class MeasurementResult:
    """单个指标的评价结论。"""

    field: str
    label: str
    result: str
    value: float | None = None
    raw: Any = None
    issue: str | None = None
    unit: str = ""

    @property
    def is_missing(self) -> bool:
        return self.result == MISSING

    @property
    def is_out_of_range(self) -> bool:
        return self.result == OUT_OF_RANGE

    def as_evidence(self) -> dict[str, Any]:
        """输出给分析链/报告凭据的结构化证据。"""
        return {
            "field": self.field,
            "label": self.label,
            "result": self.result,
            "value": self.value,
            "raw": self.raw,
            "issue": self.issue,
            "unit": self.unit,
        }


def parse_optional_float(raw: Any) -> float | None:
    """把读数解析成 float；空值或不可解析返回 None（缺测），绝不回退成 0.0。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        # bool 是 int 的子类，监测读数不应是布尔值，按缺测处理
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def evaluate_indicator(
    field: str,
    label: str,
    raw: Any,
    *,
    lower: float | None = None,
    upper: float | None = None,
    unit: str = "",
    range_text: str = "",
) -> MeasurementResult:
    """评价单个指标：缺测 / 有效实测（含明确填写的 0.0）/ 超出范围。"""
    value = parse_optional_float(raw)
    if value is None:
        return MeasurementResult(field=field, label=label, result=MISSING, raw=raw, unit=unit)

    out_of_range = (lower is not None and value < lower) or (upper is not None and value > upper)
    if out_of_range:
        bounds = range_text or (
            f"[{lower if lower is not None else '−∞'},{upper if upper is not None else '+∞'}]"
        )
        issue = f"{label}{value}{unit}超出正常范围{bounds}"
        return MeasurementResult(
            field=field, label=label, result=OUT_OF_RANGE,
            value=value, raw=raw, issue=issue, unit=unit,
        )
    return MeasurementResult(
        field=field, label=label, result=VALID, value=value, raw=raw, unit=unit,
    )


def evaluate_water_quality(row: dict[str, Any]) -> dict[str, MeasurementResult]:
    """对一条水质记录的 pH、溶解氧、浊度分别给出三类评价。"""
    ph = evaluate_indicator(
        "pH值", "pH值", row.get("pH值"),
        lower=PH_MIN, upper=PH_MAX, range_text=f"[{PH_MIN},{PH_MAX}]",
    )
    do = evaluate_indicator(
        "溶解氧", "溶解氧", row.get("溶解氧"),
        lower=DO_MIN, unit="mg/L", range_text=f"≥{DO_MIN}mg/L",
    )
    turbidity = evaluate_indicator(
        "浊度", "浊度", row.get("浊度"),
        upper=TURBIDITY_MAX, unit="NTU", range_text=f"≤{TURBIDITY_MAX}NTU",
    )
    return {"pH值": ph, "溶解氧": do, "浊度": turbidity}


def water_quality_issues(row: dict[str, Any]) -> list[str]:
    """只汇总明确超限的实测问题；缺测不计入异常问题清单。"""
    return [
        result.issue
        for result in evaluate_water_quality(row).values()
        if result.is_out_of_range and result.issue
    ]


def missing_indicators(row: dict[str, Any]) -> list[str]:
    """返回该条水质记录中缺测的指标名（用于标记待补测）。"""
    return [
        result.label
        for result in evaluate_water_quality(row).values()
        if result.is_missing
    ]

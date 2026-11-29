"""水质监测领域服务。

在通用资源骨架之上，额外承载两类业务规则：
1. 补采（补测）请求：缺测指标只能发起补采，补采必须对应同站同样本，
   并核对站点归属、过滤相邻站点；补报结果不回写覆盖已被报告引用的原读数。
2. 评价证据快照：把读数区分为缺测 / 有效实测 / 超出范围三类，供评价报告工作台引用。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.measurement import evaluate_water_quality, parse_optional_float
from app.store import store

# 补采请求状态流转
RESAMPLE_OPEN = "待受理"
RESAMPLE_ACCEPTED = "已受理"
RESAMPLE_SUBMITTED = "待确认"
RESAMPLE_CONFIRMED = "已确认"
RESAMPLE_INTERRUPTED = "已中断"

# 证据可用性
EVIDENCE_VALID = "有效实测"
EVIDENCE_RESAMPLE = "待补测"
EVIDENCE_ABNORMAL = "异常证据"

WATER_EVIDENCE_FIELDS = ["水温读数", "盐度读数", "溶解氧", "pH值", "浊度"]


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class WaterQualityService(BaseModuleService):
    MODULE = "water_quality"
    ENTITY = "水质数据"
    OPERATION_TERM = "采集数据"
    LIST_FIELDS = ["监测站点", "水温读数", "盐度读数", "溶解氧", "pH值", "浊度", "监测时间", "备注说明"]
    REQUIRED_FIELDS = ["监测站点", "水温读数", "盐度读数"]
    STATUS_ORDER = ["待采集", "已采集", "已上传", "异常数据"]
    ACTION_RULES = {"采集数据": "已采集", "上传数据": "已上传", "标记异常": "异常数据"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 读数评价：缺测 / 有效实测 / 超出范围
    # ------------------------------------------------------------------
    def evaluate_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """返回一条水质记录的逐指标评价与待补测指标。"""
        results = evaluate_water_quality(row)
        return {
            "record_id": row.get("id"),
            "station": row.get("监测站点"),
            "measurements": {key: value.as_evidence() for key, value in results.items()},
            "missing_indicators": [r.label for r in results.values() if r.is_missing],
            "out_of_range": [r.as_evidence() for r in results.values() if r.is_out_of_range],
            "issues": [r.issue for r in results.values() if r.is_out_of_range and r.issue],
        }

    def evidence_snapshot(self, record_id: int) -> dict[str, Any] | None:
        """为评价报告生成只读证据快照；快照在引用时刻固化，后续补报不回写。"""
        row = self.get_entry(record_id)
        if row is None:
            return None
        evaluation = self.evaluate_row(row)
        measurements = evaluation["measurements"]

        # 证据分类：任何缺测指标都使该记录带「待补测」标记；
        # 只有明确存在且超限的实测读数才能成为可签发的异常证据。
        has_missing = bool(evaluation["missing_indicators"])
        abnormal_evidence = [item for item in evaluation["out_of_range"]]
        if has_missing:
            evidence_status = EVIDENCE_RESAMPLE
        elif abnormal_evidence:
            evidence_status = EVIDENCE_ABNORMAL
        else:
            evidence_status = EVIDENCE_VALID

        return {
            "module": self.MODULE,
            "record_id": record_id,
            "station": row.get("监测站点"),
            "sampled_at": row.get("监测时间"),
            "evidence_status": evidence_status,
            "signable_as_abnormal": not has_missing and bool(abnormal_evidence),
            "missing_indicators": evaluation["missing_indicators"],
            "abnormal_evidence": abnormal_evidence,
            "measurements": measurements,
            # 引用时刻的原始读数固化，之后补报不能覆盖报告材料
            "readings_snapshot": {field: row.get(field) for field in WATER_EVIDENCE_FIELDS},
            "referenced_at": _now_iso(),
        }

    # ------------------------------------------------------------------
    # 补采（补测）请求
    # ------------------------------------------------------------------
    def list_resample_requests(self) -> list[dict[str, Any]]:
        # 直接返回仓库中的活动表，不能包一层 list(...)，否则追加不会落库
        return store.resample_requests()

    def get_resample_request(self, request_id: int) -> dict[str, Any] | None:
        for req in store.resample_requests():
            if int(req.get("id", 0)) == request_id:
                return req
        return None

    def open_resample_request(
        self, record_id: int, indicator: str, *, station: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """对缺测指标发起补采：必须同站同样本，站点归属需核对。"""
        row = self.get_entry(record_id)
        if row is None:
            return None, f"水质数据 {record_id} 不存在或已归档，无法发起补采"

        indicator = (indicator or "").strip()
        evaluation = self.evaluate_row(row)
        valid_indicators = set(evaluation["measurements"].keys())
        if indicator not in valid_indicators:
            return None, f"补测指标「{indicator}」不在可补测范围：{'、'.join(sorted(valid_indicators))}"
        if indicator not in evaluation["missing_indicators"]:
            return None, f"记录 {record_id} 的{indicator}已有有效实测读数，无需补采"

        # 站点归属核对：调用方需明确给出站点，且与记录站点完全一致；
        # 仅做包含匹配会把相邻站点（如「黄海监测站」与「黄海营养盐监测站」）混为一谈。
        record_station = str(row.get("监测站点", ""))
        if station is None or str(station).strip() != record_station:
            return None, (
                f"站点归属核对失败：补采必须由原站点「{record_station}」发起，"
                f"收到「{station or '未提供'}」，已过滤相邻站点"
            )

        requests = self.list_resample_requests()
        for req in requests:
            if (
                req.get("record_id") == record_id
                and req.get("indicator") == indicator
                and req.get("status") in (RESAMPLE_OPEN, RESAMPLE_ACCEPTED, RESAMPLE_SUBMITTED)
            ):
                return None, f"记录 {record_id} 的{indicator}补采请求已存在（{req.get('status')}），请勿重复发起"

        req = {
            "id": max((int(item.get("id", 0)) for item in requests), default=0) + 1,
            "record_id": record_id,
            "station": record_station,
            "sample_key": self._sample_key(row),
            "indicator": indicator,
            "status": RESAMPLE_OPEN,
            "opened_at": _now_iso(),
            "accepted_at": None,
            "submitted_value": None,
            "submitted_at": None,
            "confirmed_at": None,
            "interrupted_at": None,
            "history": [],
        }
        requests.append(req)
        return req, f"已为记录 {record_id} 的{indicator}创建补采请求，等待受理"

    def accept_resample_request(self, request_id: int) -> tuple[dict[str, Any] | None, str]:
        req = self.get_resample_request(request_id)
        if req is None:
            return None, f"补采请求 {request_id} 不存在"
        if req["status"] != RESAMPLE_OPEN:
            return None, f"补采请求当前为「{req['status']}」，不能受理"
        req["status"] = RESAMPLE_ACCEPTED
        req["accepted_at"] = _now_iso()
        return req, "补采请求已受理"

    def submit_resample_value(
        self, request_id: int, value: Any, *, station: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """补报读数：再次核对同站同样本；迟到读数进入待确认，不直接覆盖原记录。"""
        req = self.get_resample_request(request_id)
        if req is None:
            return None, f"补采请求 {request_id} 不存在"
        if req["status"] not in (RESAMPLE_ACCEPTED, RESAMPLE_INTERRUPTED):
            return None, f"补采请求当前为「{req['status']}」，不能提交补测值"

        row = self.get_entry(int(req["record_id"]))
        if row is None:
            return None, "原水质记录已归档，无法补报"
        if str(station or "").strip() != str(req.get("station", "")):
            return None, (
                f"站点归属核对失败：补报必须来自原站点「{req.get('station')}」，"
                f"收到「{station or '未提供'}」，已过滤相邻站点"
            )
        if self._sample_key(row) != req.get("sample_key"):
            return None, "样本不一致：补采必须对应同一次采样的同样本"

        numeric = parse_optional_float(value)
        if numeric is None:
            return None, "补测值为空或不可解析，缺测不能作为补报结果"

        req["submitted_value"] = numeric
        req["submitted_at"] = _now_iso()
        req["status"] = RESAMPLE_SUBMITTED
        req["history"].append({
            "action": "提交补测值", "value": numeric, "at": req["submitted_at"],
        })
        return req, f"补测值 {numeric} 已提交，等待首个确认"

    def confirm_resample_value(self, request_id: int) -> tuple[dict[str, Any] | None, str]:
        """首个确认返回后才把补测值并入原记录，并保留原值历史。"""
        req = self.get_resample_request(request_id)
        if req is None:
            return None, f"补采请求 {request_id} 不存在"
        if req["status"] != RESAMPLE_SUBMITTED:
            return None, f"补采请求当前为「{req['status']}」，尚无待确认的补测值"

        row = self.get_entry(int(req["record_id"]))
        if row is None:
            return None, "原水质记录已归档，无法确认补测"

        indicator = str(req["indicator"])
        previous = row.get(indicator)
        row.setdefault("resample_history", []).append({
            "indicator": indicator,
            "previous_value": previous,
            "resampled_value": req["submitted_value"],
            "request_id": req["id"],
            "confirmed_at": _now_iso(),
        })
        row[indicator] = req["submitted_value"]

        req["status"] = RESAMPLE_CONFIRMED
        req["confirmed_at"] = _now_iso()
        req["history"].append({"action": "确认补测值", "at": req["confirmed_at"]})
        return req, f"补测值已确认并并入记录 {req['record_id']}，原值已留痕"

    def interrupt_resample_request(self, request_id: int) -> tuple[dict[str, Any] | None, str]:
        """补测请求在返回前中断：保留已受理凭据，可在重新打开草稿后继续或重报。"""
        req = self.get_resample_request(request_id)
        if req is None:
            return None, f"补采请求 {request_id} 不存在"
        if req["status"] not in (RESAMPLE_OPEN, RESAMPLE_ACCEPTED):
            return None, f"补采请求当前为「{req['status']}」，不能标记中断"
        req["status"] = RESAMPLE_INTERRUPTED
        req["interrupted_at"] = _now_iso()
        req["history"].append({"action": "请求中断", "at": req["interrupted_at"]})
        return req, "补测请求已标记中断，已受理的水质凭据仍保留"

    # ------------------------------------------------------------------
    # 同站同样本键：监测站点 + 监测时间 唯一标识一次采样
    # ------------------------------------------------------------------
    @staticmethod
    def _sample_key(row: dict[str, Any]) -> str:
        return f"{row.get('监测站点', '')}|{row.get('监测时间', '')}"

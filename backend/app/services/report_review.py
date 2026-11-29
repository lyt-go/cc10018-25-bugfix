"""评价报告复核服务：把水质评估证据关联到报告，并约束签发口径。

核心规则：
- 关联证据时固化引用时刻的读数快照与引用时间；之后补报不能回写覆盖原报告材料。
- 缺测指标只能标记「待补测」，不能把缺测作为异常证据签发。
- 溶解氧等明确存在的有效低氧读数，即使同一次采样缺 pH，仍可作为合法异常证据完成审核。
- 任何新报告引用的异常证据都必须来自明确存在的读数，缺失不能伪造成 0。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.assessment_report import AssessmentReportService
from app.services.water_quality import (
    EVIDENCE_RESAMPLE,
    RESAMPLE_SUBMITTED,
    WaterQualityService,
)
from app.store import store

# 复核结论
REVIEW_CAN_CONTINUE = "可沿已受理证据继续"
REVIEW_NEED_REVERIFY = "需重核实测"

# 证据在报告中的复核状态
ATTACHMENT_ACCEPTED = "已受理"
ATTACHMENT_PENDING_RESAMPLE = "待补测"
ATTACHMENT_UNCONFIRMED = "补测待确认"


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class ReportReviewService:
    MODULE = "assessment_report"

    def __init__(self) -> None:
        self.reports = AssessmentReportService()
        self.water = WaterQualityService()

    # ------------------------------------------------------------------
    def _attachments(self, report_id: int) -> list[dict[str, Any]]:
        return store.report_evidence(report_id)

    def review_detail(self, report_id: int) -> dict[str, Any]:
        """打开审核详情：报告信息 + 关联的水质证据 + 复核结论。"""
        report = self.reports.get_entry(report_id)
        if report is None:
            return {}

        attachments = self._attachments(report_id)
        resample_requests = self.water.list_resample_requests()

        for attachment in attachments:
            self._refresh_attachment_state(attachment, resample_requests)

        blocking: list[str] = []
        for attachment in attachments:
            if attachment["review_state"] == ATTACHMENT_PENDING_RESAMPLE:
                blocking.append(
                    f"记录 {attachment['record_id']} 缺测指标："
                    f"{'、'.join(attachment['missing_indicators'])}（仅可标记待补测，不能签发）"
                )
            elif attachment["review_state"] == ATTACHMENT_UNCONFIRMED:
                blocking.append(
                    f"记录 {attachment['record_id']} 的迟到补测值已提交但首个确认未返回，需重核实测"
                )

        can_submit = not blocking
        decision = REVIEW_CAN_CONTINUE if can_submit else REVIEW_NEED_REVERIFY
        return {
            "report_id": report_id,
            "report": {k: report.get(k) for k in self.reports.LIST_FIELDS},
            "status": report.get("status"),
            "attachments": attachments,
            "blocking_reasons": blocking,
            "can_submit": can_submit,
            "review_decision": decision,
            "materials_summary": self._materials_summary(attachments),
        }

    def attach_water_evidence(
        self, report_id: int, record_id: int, *, station: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """关联一条水质评估证据；站点归属需核对，相邻站点过滤。"""
        report = self.reports.get_entry(report_id)
        if report is None:
            return None, f"报告 {report_id} 不存在或已归档"

        snapshot = self.water.evidence_snapshot(record_id)
        if snapshot is None:
            return None, f"水质数据 {record_id} 不存在，无法关联证据"

        if station is not None and str(station).strip() != str(snapshot["station"]):
            return None, (
                f"站点归属核对失败：证据属于「{snapshot['station']}」，"
                f"收到「{station}」，已过滤相邻站点"
            )

        attachments = self._attachments(report_id)
        if any(item["record_id"] == record_id for item in attachments):
            return None, f"记录 {record_id} 的水质证据已关联到本报告"

        review_state = self._initial_review_state(snapshot)
        attachment = {
            "attachment_id": max((int(a.get("attachment_id", 0)) for a in attachments), default=0) + 1,
            "module": "water_quality",
            "record_id": record_id,
            "station": snapshot["station"],
            "evidence_status": snapshot["evidence_status"],
            "review_state": review_state,
            "missing_indicators": list(snapshot["missing_indicators"]),
            "abnormal_evidence": [dict(item) for item in snapshot["abnormal_evidence"]],
            "measurements": {k: dict(v) for k, v in snapshot["measurements"].items()},
            # 固化引用时刻快照与引用时间，补报不回写
            "readings_snapshot": dict(snapshot["readings_snapshot"]),
            "referenced_at": snapshot["referenced_at"],
            "resample_request_ids": [],
        }
        attachments.append(attachment)
        return attachment, f"已关联水质记录 {record_id}，证据状态：{review_state}"

    def submit_report_for_review(self, report_id: int) -> tuple[dict[str, Any] | None, str]:
        """复核员提交报告：含待补测/待确认证据时禁止签发。"""
        detail = self.review_detail(report_id)
        if not detail:
            return None, f"报告 {report_id} 不存在或已归档"
        if not detail["can_submit"]:
            return None, "存在待补测或待确认的水质证据：" + "；".join(detail["blocking_reasons"])

        report, message = self.reports.run_action(report_id, "提交报告")
        return report, message

    # ------------------------------------------------------------------
    def _initial_review_state(self, snapshot: dict[str, Any]) -> str:
        if snapshot["evidence_status"] == EVIDENCE_RESAMPLE:
            return ATTACHMENT_PENDING_RESAMPLE
        return ATTACHMENT_ACCEPTED

    def _refresh_attachment_state(
        self, attachment: dict[str, Any], resample_requests: list[dict[str, Any]],
    ) -> None:
        """根据补采请求的最新进度刷新证据的复核状态，但快照值永不回写。"""
        record_id = attachment["record_id"]
        related = [
            req for req in resample_requests
            if int(req.get("record_id", -1)) == record_id
            and req.get("indicator") in attachment["missing_indicators"]
        ]
        attachment["resample_request_ids"] = [req["id"] for req in related]
        attachment["resample_progress"] = [
            {
                "request_id": req["id"],
                "indicator": req["indicator"],
                "status": req["status"],
                "submitted_value": req.get("submitted_value"),
                "submitted_at": req.get("submitted_at"),
                "confirmed_at": req.get("confirmed_at"),
            }
            for req in related
        ]

        if attachment["review_state"] == ATTACHMENT_PENDING_RESAMPLE:
            if any(req["status"] == RESAMPLE_SUBMITTED for req in related):
                # 迟到补测值已提交但首个确认未返回：报告不能沿旧证据直接签发
                attachment["review_state"] = ATTACHMENT_UNCONFIRMED
            elif related and all(req["status"] == "已确认" for req in related):
                # 全部补测完成并确认后，需要重新关联以采用新读数；
                # 旧快照保留原值，因此此处仍标记需重新核实，不静默改写报告材料。
                attachment["review_state"] = ATTACHMENT_UNCONFIRMED
        # 已受理证据保持已受理，可继续用于报告

    def _materials_summary(self, attachments: list[dict[str, Any]]) -> dict[str, Any]:
        """归纳实际可用于报告的两类材料。

        - 可签发异常证据（signable_evidence）：只来自明确存在且超限的实测读数，
          例如同一次采样缺 pH 时的有效低氧读数，仍可用于完成审核。
        - 待补测/待确认材料（pending_materials）：缺测指标只能标记待补测，
          整条记录在补测闭环前不能作为报告签发依据。
        """
        signable: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for attachment in attachments:
            if attachment["review_state"] == ATTACHMENT_ACCEPTED:
                accepted.append({
                    "record_id": attachment["record_id"],
                    "station": attachment["station"],
                    "abnormal_evidence": attachment["abnormal_evidence"],
                    "referenced_at": attachment["referenced_at"],
                })
                for item in attachment["abnormal_evidence"]:
                    signable.append({
                        "record_id": attachment["record_id"],
                        "station": attachment["station"],
                        "indicator": item["field"],
                        "value": item["value"],
                        "issue": item["issue"],
                        "referenced_at": attachment["referenced_at"],
                    })
            else:
                pending.append({
                    "record_id": attachment["record_id"],
                    "station": attachment["station"],
                    "missing_indicators": attachment["missing_indicators"],
                    "review_state": attachment["review_state"],
                })
                # 缺测不抹除同次采样中的有效实测：真实超限读数仍可作为审核证据
                for item in attachment["abnormal_evidence"]:
                    signable.append({
                        "record_id": attachment["record_id"],
                        "station": attachment["station"],
                        "indicator": item["field"],
                        "value": item["value"],
                        "issue": item["issue"],
                        "referenced_at": attachment["referenced_at"],
                        "usable_while_pending": True,
                    })
        return {
            "accepted_evidence": accepted,
            "signable_abnormal_evidence": signable,
            "pending_materials": pending,
            "accepted_count": len(accepted),
            "pending_count": len(pending),
        }

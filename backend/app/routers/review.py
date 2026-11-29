"""评价复核与补采接口：水质证据关联、报告审核详情、补采请求全流程。

路由统一挂在 /api/review 前缀下，并在 main.py 中先于通用 /api/{module} 资源路由注册，
避免被动态路由抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.report_review import ReportReviewService
from app.services.water_quality import WaterQualityService

router = APIRouter(prefix="/api/review", tags=["评价复核与补采"])

water_service = WaterQualityService()
review_service = ReportReviewService()


class ResampleOpenPayload(BaseModel):
    record_id: int
    indicator: str
    station: str | None = None


class ResampleValuePayload(BaseModel):
    value: Any
    station: str | None = None


class AttachEvidencePayload(BaseModel):
    record_id: int
    station: str | None = None


def _result(ok: bool, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": ok, "message": message, **extra}


# ----------------------------------------------------------------------
# 水质证据查询：三类读数区分
# ----------------------------------------------------------------------
@router.get("/water-evidence/{record_id}")
def water_evidence(record_id: int) -> dict[str, Any]:
    snapshot = water_service.evidence_snapshot(record_id)
    if snapshot is None:
        return _result(False, f"水质数据 {record_id} 不存在或已归档")
    return _result(True, "证据评价完成", evidence=snapshot)


# ----------------------------------------------------------------------
# 补采（补测）请求
# ----------------------------------------------------------------------
@router.get("/resample-requests")
def list_resample_requests() -> dict[str, Any]:
    items = water_service.list_resample_requests()
    return _result(True, "补采请求清单", items=items, total=len(items))


@router.post("/resample-requests")
def open_resample_request(payload: ResampleOpenPayload) -> dict[str, Any]:
    req, message = water_service.open_resample_request(
        payload.record_id, payload.indicator, station=payload.station,
    )
    return _result(req is not None, message, request=req)


@router.post("/resample-requests/{request_id}/accept")
def accept_resample_request(request_id: int) -> dict[str, Any]:
    req, message = water_service.accept_resample_request(request_id)
    return _result(req is not None, message, request=req)


@router.post("/resample-requests/{request_id}/submit")
def submit_resample_value(request_id: int, payload: ResampleValuePayload) -> dict[str, Any]:
    req, message = water_service.submit_resample_value(
        request_id, payload.value, station=payload.station,
    )
    return _result(req is not None, message, request=req)


@router.post("/resample-requests/{request_id}/confirm")
def confirm_resample_value(request_id: int) -> dict[str, Any]:
    req, message = water_service.confirm_resample_value(request_id)
    return _result(req is not None, message, request=req)


@router.post("/resample-requests/{request_id}/interrupt")
def interrupt_resample_request(request_id: int) -> dict[str, Any]:
    req, message = water_service.interrupt_resample_request(request_id)
    return _result(req is not None, message, request=req)


# ----------------------------------------------------------------------
# 评价报告审核详情与证据关联
# ----------------------------------------------------------------------
@router.get("/reports/{report_id}")
def review_detail(report_id: int) -> dict[str, Any]:
    detail = review_service.review_detail(report_id)
    if not detail:
        return _result(False, f"报告 {report_id} 不存在或已归档")
    return _result(True, "审核详情", review=detail)


@router.post("/reports/{report_id}/evidence")
def attach_evidence(report_id: int, payload: AttachEvidencePayload) -> dict[str, Any]:
    attachment, message = review_service.attach_water_evidence(
        report_id, payload.record_id, station=payload.station,
    )
    return _result(attachment is not None, message, attachment=attachment)


@router.post("/reports/{report_id}/submit")
def submit_report(report_id: int) -> dict[str, Any]:
    report, message = review_service.submit_report_for_review(report_id)
    return _result(report is not None, message, report=report)

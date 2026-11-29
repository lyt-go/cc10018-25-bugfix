import { fetchJson, request } from './client'

export type MeasurementResult = {
  field: string
  label: string
  result: '缺测' | '有效实测' | '超出范围'
  value: number | null
  raw: string | number | null
  issue: string | null
  unit: string
}

export type ResampleRequest = {
  id: number
  record_id: number
  station: string
  sample_key: string
  indicator: string
  status: string
  opened_at: string
  accepted_at: string | null
  submitted_value: number | null
  submitted_at: string | null
  confirmed_at: string | null
  interrupted_at: string | null
  history: { action: string; at: string; value?: number }[]
}

export type ReviewAttachment = {
  attachment_id: number
  module: string
  record_id: number
  station: string
  evidence_status: string
  review_state: string
  missing_indicators: string[]
  abnormal_evidence: MeasurementResult[]
  measurements: Record<string, MeasurementResult>
  readings_snapshot: Record<string, string | number | null>
  referenced_at: string
  resample_request_ids: number[]
  resample_progress?: {
    request_id: number
    indicator: string
    status: string
    submitted_value: number | null
    submitted_at: string | null
    confirmed_at: string | null
  }[]
}

export type AcceptedMaterial = {
  record_id: number
  station: string
  abnormal_evidence: MeasurementResult[]
  referenced_at: string
}

export type PendingMaterial = {
  record_id: number
  station: string
  missing_indicators: string[]
  review_state: string
}

export type SignableMaterial = {
  record_id: number
  station: string
  indicator: string
  value: number
  issue: string
  referenced_at: string
  usable_while_pending?: boolean
}

export type ReviewDetail = {
  report_id: number
  report: Record<string, string>
  status: string
  attachments: ReviewAttachment[]
  blocking_reasons: string[]
  can_submit: boolean
  review_decision: string
  materials_summary: {
    accepted_evidence: AcceptedMaterial[]
    signable_abnormal_evidence: SignableMaterial[]
    pending_materials: PendingMaterial[]
    accepted_count: number
    pending_count: number
  }
}

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  return (await response.json()) as T
}

export async function fetchWaterEvidence(recordId: number) {
  return fetchJson<{ ok: boolean; message: string; evidence: any }>(
    `/api/review/water-evidence/${recordId}`,
  )
}

export async function fetchResampleRequests() {
  return fetchJson<{ ok: boolean; items: ResampleRequest[] }>(
    '/api/review/resample-requests',
  )
}

export function openResampleRequest(recordId: number, indicator: string, station: string) {
  return postJson<{ ok: boolean; message: string; request: ResampleRequest | null }>(
    '/api/review/resample-requests',
    { record_id: recordId, indicator, station },
  )
}

export function acceptResampleRequest(requestId: number) {
  return postJson<{ ok: boolean; message: string; request: ResampleRequest | null }>(
    `/api/review/resample-requests/${requestId}/accept`,
  )
}

export function submitResampleValue(requestId: number, value: string, station: string) {
  return postJson<{ ok: boolean; message: string; request: ResampleRequest | null }>(
    `/api/review/resample-requests/${requestId}/submit`,
    { value, station },
  )
}

export function confirmResampleRequest(requestId: number) {
  return postJson<{ ok: boolean; message: string; request: ResampleRequest | null }>(
    `/api/review/resample-requests/${requestId}/confirm`,
  )
}

export function interruptResampleRequest(requestId: number) {
  return postJson<{ ok: boolean; message: string; request: ResampleRequest | null }>(
    `/api/review/resample-requests/${requestId}/interrupt`,
  )
}

export async function fetchReviewDetail(reportId: number) {
  return fetchJson<{ ok: boolean; message: string; review: ReviewDetail }>(
    `/api/review/reports/${reportId}`,
  )
}

export function attachWaterEvidence(reportId: number, recordId: number, station: string) {
  return postJson<{ ok: boolean; message: string; attachment: ReviewAttachment | null }>(
    `/api/review/reports/${reportId}/evidence`,
    { record_id: recordId, station },
  )
}

export function submitReportForReview(reportId: number) {
  return postJson<{ ok: boolean; message: string; report: any }>(
    `/api/review/reports/${reportId}/submit`,
  )
}

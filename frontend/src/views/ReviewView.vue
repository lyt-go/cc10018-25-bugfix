<template>
  <section class="page" data-module="review">
    <header class="page-head">
      <div>
        <h2>评价报告工作台</h2>
        <p class="page-desc">
          打开审核详情并关联水质评估证据：缺测只标记待补测，有效实测（含低氧）可用于审核，超限读数方可作为异常证据签发。
        </p>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="loadReview">
      <label class="filter-item">
        <span>报告ID</span>
        <input v-model="reportId" data-testid="review-report-id" placeholder="输入报告档案ID，如 4" />
      </label>
      <button class="btn primary" data-testid="review-open" type="submit">打开审核详情</button>
    </form>

    <div v-if="errorMessage" class="error-banner" data-testid="review-error">{{ errorMessage }}</div>

    <template v-if="review">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">报告状态</span>
          <strong class="stat-value">{{ review.status }}</strong>
        </article>
        <article class="stat-card" data-testid="review-decision">
          <span class="stat-label">复核结论</span>
          <strong class="stat-value" :class="review.can_submit ? 'text-ok' : 'text-warning'">
            {{ review.review_decision }}
          </strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已受理 / 待处理材料</span>
          <strong class="stat-value">
            {{ review.materials_summary.accepted_count }} / {{ review.materials_summary.pending_count }}
          </strong>
        </article>
      </div>

      <div v-if="review.blocking_reasons.length" class="error-banner">
        <strong>当前不能签发：</strong>
        <ul>
          <li v-for="(reason, i) in review.blocking_reasons" :key="i">{{ reason }}</li>
        </ul>
      </div>

      <h3>关联水质评估证据</h3>
      <form class="filter-bar" @submit.prevent="attachEvidence">
        <label class="filter-item">
          <span>水质记录ID</span>
          <input v-model="attachRecordId" data-testid="attach-record-id" placeholder="水质数据ID" />
        </label>
        <label class="filter-item">
          <span>站点归属核对</span>
          <input v-model="attachStation" data-testid="attach-station" placeholder="完整站点名称，如：黄海监测站" style="min-width:240px" />
        </label>
        <button class="btn" data-testid="attach-submit" type="submit">关联证据</button>
      </form>

      <table class="data-table" data-testid="evidence-table">
        <thead>
          <tr>
            <th>记录ID</th>
            <th>站点</th>
            <th>指标评价（缺测 / 有效实测 / 超出范围）</th>
            <th>复核状态</th>
            <th>引用时间</th>
            <th>补测进度</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="attachment in review.attachments" :key="attachment.attachment_id"
              :data-testid="`evidence-row-${attachment.record_id}`">
            <td>{{ attachment.record_id }}</td>
            <td>{{ attachment.station }}</td>
            <td>
              <div v-for="m in measurementList(attachment)" :key="m.field" class="measure-line">
                <span class="measure-tag" :class="measureClass(m.result)">{{ m.result }}</span>
                <em>{{ m.label }}:</em>
                <span>{{ m.result === '缺测' ? '待补测' : m.value }}</span>
                <span v-if="m.issue" class="issue-text">（{{ m.issue }}）</span>
              </div>
            </td>
            <td>
              <span class="measure-tag" :class="reviewStateClass(attachment.review_state)">
                {{ attachment.review_state }}
              </span>
            </td>
            <td>{{ attachment.referenced_at }}</td>
            <td>
              <div v-if="!attachment.missing_indicators.length">—</div>
              <div v-for="indicator in attachment.missing_indicators" :key="indicator" class="measure-line">
                <template v-if="progressOf(attachment, indicator)">
                  {{ indicator }}：{{ progressOf(attachment, indicator)!.status }}
                  <span v-if="progressOf(attachment, indicator)!.submitted_value !== null">
                    （迟到值 {{ progressOf(attachment, indicator)!.submitted_value }}）
                  </span>
                  <div class="row-actions">
                    <button class="link" type="button"
                            @click="confirmResample(progressOf(attachment, indicator)!.request_id)"
                            :disabled="progressOf(attachment, indicator)!.status !== '待确认'">首个确认</button>
                    <button class="link" type="button"
                            @click="interruptResample(progressOf(attachment, indicator)!.request_id)"
                            :disabled="!['待受理', '已受理'].includes(progressOf(attachment, indicator)!.status)">中断</button>
                  </div>
                </template>
                <template v-else>
                  {{ indicator }}：待补测
                  <button class="link" type="button"
                          @click="initiateResample(attachment, indicator)">发起补采</button>
                </template>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <h3>实际可用于报告的两类材料</h3>
      <div class="materials">
        <div class="material-col">
          <h4 class="text-ok">可签发异常证据（来自真实读数）</h4>
          <ul data-testid="signable-list">
            <li v-for="(item, i) in review.materials_summary.signable_abnormal_evidence" :key="i">
              记录{{ item.record_id }} · {{ item.station }} · {{ item.indicator }}={{ item.value }}
              <span v-if="item.usable_while_pending" class="hint">（同次采样缺测不影响该有效读数）</span>
            </li>
            <li v-if="!review.materials_summary.signable_abnormal_evidence.length">无</li>
          </ul>
        </div>
        <div class="material-col">
          <h4 class="text-warning">待补测 / 待确认材料（不能作为异常证据签发）</h4>
          <ul data-testid="pending-list">
            <li v-for="(item, i) in review.materials_summary.pending_materials" :key="i">
              记录{{ item.record_id }} · {{ item.station }} · 缺测：{{ item.missing_indicators.join('、') }}
              （{{ item.review_state }}）
            </li>
            <li v-if="!review.materials_summary.pending_materials.length">无</li>
          </ul>
        </div>
      </div>

      <div class="page-actions">
        <button class="btn primary" data-testid="review-submit" type="button"
                :disabled="!review.can_submit" @click="submitReport">
          提交报告审定
        </button>
        <span v-if="!review.can_submit" class="hint">存在待补测或待确认证据，需重核实测后才能签发</span>
      </div>
    </template>

    <h3 style="margin-top:2rem">补采请求台账</h3>
    <table class="data-table" data-testid="resample-table">
      <thead>
        <tr>
          <th>ID</th><th>水质记录</th><th>站点</th><th>指标</th><th>状态</th>
          <th>补测值</th><th>受理时间</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="req in requests" :key="req.id" :data-testid="`resample-row-${req.id}`">
          <td>{{ req.id }}</td>
          <td>{{ req.record_id }}</td>
          <td>{{ req.station }}</td>
          <td>{{ req.indicator }}</td>
          <td>{{ req.status }}</td>
          <td>{{ req.submitted_value ?? '—' }}</td>
          <td>{{ req.accepted_at ?? '—' }}</td>
          <td class="row-actions">
            <button class="link" type="button" :disabled="req.status !== '待受理'"
                    @click="accept(req.id)">受理</button>
            <button class="link" type="button" :disabled="!['已受理', '已中断'].includes(req.status)"
                    @click="submitValue(req)">补报读数</button>
            <button class="link" type="button" :disabled="req.status !== '待确认'"
                    @click="confirmResample(req.id)">首个确认</button>
            <button class="link" type="button" :disabled="!['待受理', '已受理'].includes(req.status)"
                    @click="interruptResample(req.id)">中断</button>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  acceptResampleRequest,
  attachWaterEvidence,
  confirmResampleRequest,
  fetchResampleRequests,
  fetchReviewDetail,
  interruptResampleRequest,
  openResampleRequest,
  submitReportForReview,
  submitResampleValue,
  type MeasurementResult,
  type ResampleRequest,
  type ReviewAttachment,
  type ReviewDetail,
} from '@/api/review-service'

const reportId = ref('4')
const attachRecordId = ref('')
const attachStation = ref('黄海监测站')
const review = ref<ReviewDetail | null>(null)
const requests = ref<ResampleRequest[]>([])
const errorMessage = ref('')

function measurementList(attachment: ReviewAttachment): MeasurementResult[] {
  return Object.values(attachment.measurements)
}

function measureClass(result: string): string {
  if (result === '缺测') return 'tag-missing'
  if (result === '超出范围') return 'tag-danger'
  return 'tag-ok'
}

function reviewStateClass(state: string): string {
  if (state === '已受理') return 'tag-ok'
  return 'tag-warning'
}

function progressOf(attachment: ReviewAttachment, indicator: string) {
  return attachment.resample_progress?.find((p) => p.indicator === indicator) ?? null
}

async function loadReview() {
  errorMessage.value = ''
  try {
    const id = Number(reportId.value)
    if (!id) throw new Error('请输入报告ID')
    const resp = await fetchReviewDetail(id)
    if (!resp.ok) throw new Error(resp.message)
    review.value = resp.review
  } catch (error) {
    review.value = null
    errorMessage.value = error instanceof Error ? error.message : '审核详情读取失败'
  }
}

async function loadRequests() {
  const resp = await fetchResampleRequests()
  if (resp.ok) requests.value = resp.items
}

async function attachEvidence() {
  if (!review.value) return
  errorMessage.value = ''
  try {
    const resp = await attachWaterEvidence(
      review.value.report_id, Number(attachRecordId.value), attachStation.value,
    )
    if (!resp.ok) throw new Error(resp.message)
    attachRecordId.value = ''
    await loadReview()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '关联证据失败'
  }
}

async function initiateResample(attachment: ReviewAttachment, indicator: string) {
  errorMessage.value = ''
  const resp = await openResampleRequest(attachment.record_id, indicator, attachment.station)
  if (!resp.ok) {
    errorMessage.value = resp.message
  }
  await Promise.all([loadRequests(), loadReview()])
}

async function accept(id: number) {
  const resp = await acceptResampleRequest(id)
  if (!resp.ok) errorMessage.value = resp.message
  await loadRequests()
}

async function submitValue(req: ResampleRequest) {
  const value = window.prompt(`补报「${req.indicator}」读数（缺测不能作为补报结果）`)
  if (value === null) return
  const resp = await submitResampleValue(req.id, value, req.station)
  if (!resp.ok) {
    errorMessage.value = resp.message
  }
  await Promise.all([loadRequests(), loadReview()])
}

async function confirmResample(id: number) {
  const resp = await confirmResampleRequest(id)
  if (!resp.ok) errorMessage.value = resp.message
  await Promise.all([loadRequests(), loadReview()])
}

async function interruptResample(id: number) {
  const resp = await interruptResampleRequest(id)
  if (!resp.ok) errorMessage.value = resp.message
  await Promise.all([loadRequests(), loadReview()])
}

async function submitReport() {
  if (!review.value) return
  errorMessage.value = ''
  const resp = await submitReportForReview(review.value.report_id)
  if (!resp.ok) {
    errorMessage.value = resp.message
    return
  }
  await loadReview()
}

onMounted(loadRequests)
</script>

<style scoped>
.measure-line { display: flex; align-items: center; gap: 0.35rem; padding: 0.1rem 0; font-size: 0.85rem; }
.measure-line em { font-style: normal; color: var(--text-secondary, #666); }
.measure-tag {
  display: inline-block; padding: 0.05rem 0.45rem; border-radius: 999px;
  font-size: 0.75rem; white-space: nowrap;
}
.tag-missing { background: #f3e8ff; color: #7c3aed; }
.tag-danger { background: #fde8e8; color: #c0392b; }
.tag-ok { background: #e8f5e9; color: #2e7d32; }
.tag-warning { background: #fef3e2; color: #e67e22; }
.issue-text { color: #c0392b; }
.text-ok { color: #2e7d32; }
.text-warning { color: #e67e22; }
.hint { color: var(--text-secondary, #777); font-size: 0.8rem; }
.materials { display: flex; gap: 1rem; flex-wrap: wrap; }
.material-col { flex: 1 1 320px; background: var(--bg-card, #fff); border: 1px solid var(--border, #e0e0e0); border-radius: 6px; padding: 0.75rem 1rem; }
.material-col h4 { margin-bottom: 0.5rem; }
.material-col ul { padding-left: 1.1rem; font-size: 0.88rem; }
.error-banner { padding: 0.75rem; background: #fde8e8; color: #c0392b; border-radius: 6px; margin-top: 0.75rem; }
</style>

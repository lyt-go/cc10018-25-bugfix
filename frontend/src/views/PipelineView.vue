<template>
  <section class="page" data-module="pipeline">
    <header class="page-head">
      <div>
        <h2>跨模块数据流分析</h2>
        <p class="page-desc">从监测站点出发，按业务链追溯：水质→营养盐→赤潮→生物多样性→评价报告</p>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="runAnalysis">
      <label class="filter-item">
        <span>监测站点</span>
        <input v-model="station" data-testid="pipeline-station" placeholder="输入站点名称，如：黄海监测站" style="min-width:300px" />
      </label>
      <button class="btn primary" data-testid="pipeline-analyze" type="submit" :disabled="loading">
        {{ loading ? '分析中…' : '执行跨模块分析' }}
      </button>
    </form>

    <div v-if="errorMessage" class="error-banner" data-testid="pipeline-error">
      {{ errorMessage }}
    </div>

    <!-- 汇总卡片 -->
    <div v-if="result" class="stat-row">
      <article class="stat-card" data-testid="pipeline-severity">
        <span class="stat-label">综合判定</span>
        <strong class="stat-value" :class="severityClass">{{ result.summary_severity }}</strong>
      </article>
      <article class="stat-card" data-testid="pipeline-alerts">
        <span class="stat-label">告警数</span>
        <strong class="stat-value">{{ result.alert_count }}</strong>
      </article>
      <article class="stat-card" data-testid="pipeline-modules">
        <span class="stat-label">涉及模块数</span>
        <strong class="stat-value">{{ result.total_modules_analyzed }}</strong>
      </article>
    </div>

    <!-- 告警列表 -->
    <div v-if="result && result.alerts.length" class="alerts-section">
      <h3>数据流告警</h3>
      <ul data-testid="pipeline-alert-list">
        <li v-for="(alert, idx) in result.alerts" :key="idx" class="alert-item">{{ alert }}</li>
      </ul>
    </div>

    <!-- 模块分析链 -->
    <div v-if="result && result.chain.length" class="chain-section">
      <h3>分析链路</h3>
      <div class="chain-list">
        <div
          v-for="(node, idx) in result.chain"
          :key="idx"
          class="chain-node"
          :data-testid="`chain-node-${node.module}`"
          :class="{ 'has-issues': node.issues && node.issues.length }"
        >
          <div class="chain-node-header">
            <span class="chain-module">{{ node.name }}</span>
            <span class="chain-status">{{ node.status }}</span>
          </div>
          <div class="chain-node-data" v-if="node.data">
            <span v-for="(value, key) in node.data" :key="key" class="data-item">
              <em>{{ key }}:</em>
              <template v-if="node.measurements && node.measurements[key]">
                <span class="measure-tag" :class="measureClass(node.measurements[key].result)">
                  {{ node.measurements[key].result }}
                </span>
                <span>{{ node.measurements[key].result === '缺测' ? '待补测' : value }}</span>
              </template>
              <template v-else>{{ value }}</template>
            </span>
          </div>
          <div v-if="node.missing_indicators && node.missing_indicators.length" class="missing-banner">
            缺测指标（不按 0 判定、不产生告警）：{{ node.missing_indicators.join('、') }}
          </div>
          <div v-if="node.eutrophication_risk" class="chain-badge" :class="node.eutrophication_risk === '高' ? 'badge-danger' : 'badge-ok'">
            富营养化风险: {{ node.eutrophication_risk }}
          </div>
          <div v-if="node.active" class="chain-badge badge-danger">
            赤潮活跃中
          </div>
          <div v-if="node.issues && node.issues.length" class="chain-issues">
            <span v-for="(issue, i) in node.issues" :key="i" class="issue-tag">{{ issue }}</span>
          </div>
          <!-- 箭头分隔符 -->
          <div v-if="idx < result.chain.length - 1" class="chain-arrow">↓</div>
        </div>
      </div>
    </div>

    <!-- 依赖关系图 -->
    <div class="deps-section" v-if="deps">
      <h3>跨模块依赖关系</h3>
      <table class="data-table">
        <thead>
          <tr><th>源模块</th><th>目标模块</th><th>数据关系</th><th>关联字段</th></tr>
        </thead>
        <tbody>
          <tr v-for="(dep, idx) in deps.dependencies" :key="idx" :data-testid="`dep-${idx}`">
            <td>{{ getModuleName(dep.source) }}</td>
            <td>{{ getModuleName(dep.target) }}</td>
            <td>{{ dep.relation }}</td>
            <td>{{ dep.artifact }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchJson } from '@/api/client'
import { moduleMeta } from '@/data/modules'

const station = ref('黄海监测站')
const loading = ref(false)
const errorMessage = ref('')
const result = ref<any>(null)
const deps = ref<any>(null)

const severityClass = computed(() => {
  const s = result.value?.summary_severity
  if (s === '严重') return 'text-danger'
  if (s === '关注') return 'text-warning'
  return 'text-ok'
})

function getModuleName(key: string): string {
  try {
    return moduleMeta(key).name
  } catch {
    return key
  }
}

function measureClass(result: string): string {
  if (result === '缺测') return 'tag-missing'
  if (result === '超出范围') return 'tag-danger'
  return 'tag-ok'
}

async function runAnalysis() {
  loading.value = true
  errorMessage.value = ''
  result.value = null
  try {
    const res = await fetchJson<any>(`/api/pipeline/analysis-chain?station=${encodeURIComponent(station.value)}`)
    result.value = res
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '跨模块分析失败'
  } finally {
    loading.value = false
  }
}

async function loadDeps() {
  try {
    deps.value = await fetchJson<any>('/api/pipeline/module-dependencies')
  } catch {
    // silently ignore
  }
}

onMounted(() => {
  loadDeps()
  runAnalysis()
})
</script>

<style scoped>
.alerts-section { margin-top: 1.5rem; }
.alerts-section h3 { margin-bottom: 0.5rem; color: var(--color-warning, #c0392b); }
.alert-item { padding: 0.25rem 0; color: var(--color-warning, #c0392b); }

.chain-section { margin-top: 1.5rem; }
.chain-section h3 { margin-bottom: 0.75rem; }
.chain-list { display: flex; flex-direction: column; gap: 0; }
.chain-node { 
  padding: 0.75rem; background: var(--bg-card, #fff); border: 1px solid var(--border, #e0e0e0);
  border-radius: 6px; position: relative; 
}
.chain-node.has-issues { border-color: var(--color-warning, #c0392b); }
.chain-node-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; }
.chain-module { font-weight: 600; }
.chain-status { font-size: 0.85rem; color: var(--text-secondary, #666); }
.chain-node-data { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.25rem; }
.data-item { font-size: 0.85rem; }
.data-item em { font-style: normal; color: var(--text-secondary, #666); }
.chain-badge { 
  display: inline-block; padding: 0.15rem 0.5rem; border-radius: 4px; font-size: 0.8rem;
  margin-bottom: 0.25rem;
}
.badge-danger { background: #fde8e8; color: #c0392b; }
.badge-ok { background: #e8f5e9; color: #2e7d32; }
.chain-issues { margin-top: 0.25rem; }
.issue-tag { 
  display: inline-block; background: #fef3e2; color: #e67e22; padding: 0.1rem 0.4rem; 
  border-radius: 3px; font-size: 0.8rem; margin-right: 0.25rem;
}
.chain-arrow { text-align: center; color: var(--text-secondary, #999); font-size: 1rem; padding: 0.1rem 0; }
.measure-tag {
  display: inline-block; padding: 0.05rem 0.45rem; border-radius: 999px;
  font-size: 0.72rem; white-space: nowrap; margin-right: 0.15rem;
}
.tag-missing { background: #f3e8ff; color: #7c3aed; }
.tag-danger { background: #fde8e8; color: #c0392b; }
.tag-ok { background: #e8f5e9; color: #2e7d32; }
.missing-banner {
  margin-top: 0.35rem; padding: 0.3rem 0.5rem; border-radius: 4px;
  background: #f3e8ff; color: #7c3aed; font-size: 0.8rem;
}
.text-danger { color: #c0392b; }
.text-warning { color: #e67e22; }
.text-ok { color: #2e7d32; }
.error-banner { 
  padding: 0.75rem; background: #fde8e8; color: #c0392b; border-radius: 6px;
  margin-top: 0.75rem;
}
.deps-section { margin-top: 2rem; }
.deps-section h3 { margin-bottom: 0.75rem; }
</style>
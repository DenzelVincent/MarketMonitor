<template>
  <div>
    <div class="card">
      <h2>候选与报告</h2>
      <div class="toolbar">
        <label class="muted">策略</label>
        <select v-model="strategyId" @change="loadAll">
          <option value="">请选择策略</option>
          <option v-for="item in strategies" :key="item.strategy_id" :value="item.strategy_id">
            {{ item.name }}（{{ item.strategy_id }}）
          </option>
        </select>
        <label class="muted">运行 ID</label>
        <input v-model="runId" placeholder="可选" style="width: 160px" />
        <label class="muted">交易日</label>
        <input v-model="tradeDate" type="date" />
        <label class="muted">数量</label>
        <input v-model.number="limit" type="number" min="1" max="500" style="width: 80px" />
        <button :disabled="loading" @click="loadAll">{{ loading ? '加载中…' : '查询' }}</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>交易日</th>
              <th>运行 ID</th>
              <th>标的类型</th>
              <th>代码</th>
              <th>名称</th>
              <th>分级</th>
              <th>理由</th>
              <th>证据</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in candidates" :key="item.candidate_id">
              <td>{{ item.trade_date }}</td>
              <td>{{ item.run_id }}</td>
              <td>{{ item.target_type }}</td>
              <td>{{ item.code }}</td>
              <td>{{ item.name }}</td>
              <td>{{ item.grade }}</td>
              <td>{{ item.reason }}</td>
              <td>
                <pre style="margin: 0">{{ displayJson(item.evidence) }}</pre>
              </td>
            </tr>
            <tr v-if="candidates.length === 0">
              <td colspan="8" class="muted">暂无候选数据。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>最近监测报告</h3>
      <div v-for="item in reports" :key="item.report_id" class="list-item" style="cursor: default">
        <div>
          <strong>{{ item.trade_date }}</strong>
          <span class="muted"> · {{ item.report_time }} · {{ item.run_id }}</span>
        </div>
        <div>{{ item.summary }}</div>
        <div class="muted">变化：{{ displayJson(item.changes_json) }}</div>
        <div class="muted">风险：{{ item.risks }}</div>
      </div>
      <div v-if="reports.length === 0" class="muted">暂无监测报告。</div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorMessage } from '../api'

const route = useRoute()

const strategies = ref([])
const strategyId = ref('')
const runId = ref('')
const tradeDate = ref('')
const limit = ref(100)
const candidates = ref([])
const reports = ref([])
const loading = ref(false)
const error = ref('')

function displayJson(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  if (typeof value === 'string') {
    return value
  }
  return JSON.stringify(value)
}

async function loadAll() {
  error.value = ''
  if (!strategyId.value) {
    candidates.value = []
    reports.value = []
    return
  }
  loading.value = true
  try {
    const [candidateData, reportData] = await Promise.all([
      api.strategyCandidates(strategyId.value, {
        run_id: runId.value.trim(),
        trade_date: tradeDate.value,
        limit: limit.value || 100,
      }),
      api.strategyReports(strategyId.value, 10),
    ])
    candidates.value = candidateData
    reports.value = reportData
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function init() {
  try {
    strategies.value = await api.strategies()
    const queryId = typeof route.query.strategyId === 'string' ? route.query.strategyId : ''
    if (queryId && strategies.value.some((item) => item.strategy_id === queryId)) {
      strategyId.value = queryId
    } else if (strategies.value.length > 0) {
      strategyId.value = strategies.value[0].strategy_id
    }
    await loadAll()
  } catch (err) {
    error.value = errorMessage(err)
  }
}

onMounted(init)
</script>

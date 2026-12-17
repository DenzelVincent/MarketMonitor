<template>
  <div>
    <div class="card">
      <h2>胜率统计</h2>
      <div class="toolbar">
        <label class="muted">策略</label>
        <select v-model="strategyId" @change="loadSummary">
          <option value="">全部策略</option>
          <option v-for="item in strategies" :key="item.strategy_id" :value="item.strategy_id">
            {{ item.name }}（{{ item.strategy_id }}）
          </option>
        </select>
        <label class="muted">持有期</label>
        <select v-model.number="horizonDays" @change="loadSummary">
          <option :value="1">T+1</option>
          <option :value="3">T+3</option>
          <option :value="5">T+5</option>
        </select>
        <button :disabled="loading" @click="loadSummary">{{ loading ? '加载中…' : '刷新' }}</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div ref="chartRef" class="chart"></div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>策略</th>
              <th>版本</th>
              <th>标的类型</th>
              <th>分级</th>
              <th>样本数</th>
              <th>可成交</th>
              <th>无法成交</th>
              <th>正收益胜率</th>
              <th>跑赢基准胜率</th>
              <th>平均收益</th>
              <th>平均超额</th>
              <th>盈亏比</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(group, index) in groups" :key="index">
              <td>{{ group.key.strategy_id }}</td>
              <td>{{ group.key.strategy_version }}</td>
              <td>{{ group.key.target_type }}</td>
              <td>{{ group.key.grade }}</td>
              <td>{{ group.sample_count }}</td>
              <td>{{ group.filled_count }}</td>
              <td>{{ group.unfilled_count }}</td>
              <td>{{ ratio(group.positive_win_rate) }}</td>
              <td>{{ ratio(group.excess_win_rate) }}</td>
              <td>{{ ratio(group.avg_return) }}</td>
              <td>{{ ratio(group.avg_excess_return) }}</td>
              <td>{{ fmt(group.profit_loss_ratio) }}</td>
            </tr>
            <tr v-if="groups.length === 0">
              <td colspan="12" class="muted">暂无回填统计样本。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>最近数据任务</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>任务</th>
              <th>交易日</th>
              <th>状态</th>
              <th>开始</th>
              <th>结束</th>
              <th>错误</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, index) in jobs" :key="index">
              <td>{{ item.job_name }}</td>
              <td>{{ item.trade_date }}</td>
              <td>{{ item.status }}</td>
              <td>{{ item.started_at }}</td>
              <td>{{ item.finished_at }}</td>
              <td>{{ item.error || '-' }}</td>
            </tr>
            <tr v-if="jobs.length === 0">
              <td colspan="6" class="muted">暂无任务记录。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import * as echarts from 'echarts'
import { api, errorMessage } from '../api'

const strategies = ref([])
const strategyId = ref('')
const horizonDays = ref(5)
const groups = ref([])
const jobs = ref([])
const loading = ref(false)
const error = ref('')
const chartRef = ref(null)
let chart = null

function fmt(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(4)
  }
  return String(value)
}

function ratio(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  return `${(Number(value) * 100).toFixed(2)}%`
}

function chartValue(value) {
  if (value === null || value === undefined) {
    return 0
  }
  return Number((Number(value) * 100).toFixed(2))
}

function renderChart() {
  if (!chartRef.value) {
    return
  }
  if (!chart) {
    chart = echarts.init(chartRef.value)
  }
  const labels = groups.value.map((group) => {
    const key = group.key
    return `${key.strategy_id} v${key.strategy_version} ${key.target_type} ${key.grade}`
  })
  chart.setOption({
    title: {
      text: `持有期 ${horizonDays.value} 日胜率与收益（%）`,
      left: 'center',
      textStyle: { fontSize: 14 },
    },
    tooltip: { trigger: 'axis' },
    legend: { top: 26 },
    grid: { left: 60, right: 20, top: 70, bottom: 60 },
    xAxis: {
      type: 'category',
      data: labels,
      axisLabel: { rotate: 25, fontSize: 11 },
    },
    yAxis: { type: 'value', axisLabel: { formatter: '{value}%' } },
    series: [
      {
        name: '正收益胜率',
        type: 'bar',
        data: groups.value.map((group) => chartValue(group.positive_win_rate)),
        itemStyle: { color: '#2f80ed' },
      },
      {
        name: '平均收益',
        type: 'bar',
        data: groups.value.map((group) => chartValue(group.avg_return)),
        itemStyle: { color: '#27ae60' },
      },
      {
        name: '平均超额收益',
        type: 'bar',
        data: groups.value.map((group) => chartValue(group.avg_excess_return)),
        itemStyle: { color: '#f2994a' },
      },
    ],
  })
}

function handleResize() {
  if (chart) {
    chart.resize()
  }
}

async function loadSummary() {
  error.value = ''
  loading.value = true
  try {
    const result = await api.trackingSummary({
      strategy_id: strategyId.value,
      horizon_days: horizonDays.value,
    })
    groups.value = result.groups || []
    await nextTick()
    renderChart()
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function loadJobs() {
  try {
    jobs.value = await api.jobs(10)
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function init() {
  try {
    strategies.value = await api.strategies()
  } catch (err) {
    error.value = errorMessage(err)
  }
  await Promise.all([loadSummary(), loadJobs()])
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  init()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (chart) {
    chart.dispose()
    chart = null
  }
})
</script>

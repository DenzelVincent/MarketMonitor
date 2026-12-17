<template>
  <div>
    <div class="card">
      <h2>市场事实面板</h2>
      <div class="toolbar">
        <label class="muted">交易日</label>
        <input v-model="tradeDate" type="date" />
        <button @click="reload">刷新</button>
        <span v-if="marketMessage" class="muted">{{ marketMessage }}</span>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="market" class="grid">
        <div v-for="item in metrics" :key="item.label" class="metric">
          <div class="metric-label">{{ item.label }}</div>
          <div class="metric-value">{{ item.value }}</div>
        </div>
      </div>
      <p v-else class="muted">暂无市场状态数据。</p>
    </div>

    <div class="card">
      <h3>最新事件</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>日期</th>
              <th>时间</th>
              <th>类型</th>
              <th>标题</th>
              <th>内容</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in events" :key="item.event_id">
              <td>{{ item.trade_date }}</td>
              <td>{{ item.event_time }}</td>
              <td>{{ item.event_type }}</td>
              <td>{{ item.title }}</td>
              <td>{{ item.content }}</td>
            </tr>
            <tr v-if="events.length === 0">
              <td colspan="5" class="muted">暂无事件数据。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>盘中提醒</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>类型</th>
              <th>策略</th>
              <th>交易日</th>
              <th>内容</th>
              <th>去重键</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in alerts" :key="item.alert_id">
              <td>{{ item.created_at }}</td>
              <td>{{ item.alert_type }}</td>
              <td>{{ item.strategy_id || '-' }}</td>
              <td>{{ item.trade_date }}</td>
              <td>{{ item.content }}</td>
              <td>{{ item.dedupe_key }}</td>
            </tr>
            <tr v-if="alerts.length === 0">
              <td colspan="6" class="muted">暂无提醒记录。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>数据任务</h3>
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
              <th>请求标识</th>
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
              <td>{{ item.request_id || '-' }}</td>
            </tr>
            <tr v-if="jobs.length === 0">
              <td colspan="7" class="muted">暂无任务记录。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { api, errorMessage } from '../api'

const tradeDate = ref('')
const market = ref(null)
const events = ref([])
const alerts = ref([])
const jobs = ref([])
const error = ref('')
const marketMessage = ref('')

function fmt(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(4)
  }
  if (typeof value === 'boolean') {
    return value ? '是' : '否'
  }
  return String(value)
}

function ratio(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  return `${(Number(value) * 100).toFixed(2)}%`
}

const metrics = computed(() => {
  const data = market.value
  if (!data) {
    return []
  }
  return [
    { label: '交易日', value: fmt(data.trade_date) },
    { label: '风格标签', value: fmt(data.style_label) },
    { label: '情绪档位', value: fmt(data.sentiment_label) },
    { label: '情绪综合分', value: fmt(data.sentiment_score) },
    { label: '上涨家数占比', value: ratio(data.up_ratio) },
    { label: '涨幅中位数', value: fmt(data.median_pct_chg) },
    { label: '全市场成交额', value: fmt(data.total_turnover) },
    { label: '成交额60日分位', value: fmt(data.turnover_percentile_60d) },
    { label: '涨停数', value: fmt(data.limit_up_count) },
    { label: '跌停数', value: fmt(data.limit_down_count) },
    { label: '炸板数', value: fmt(data.limit_break_count) },
    { label: '封板率', value: ratio(data.seal_rate) },
    { label: '连板高度', value: fmt(data.max_board_height) },
    { label: '涨停晋级率', value: ratio(data.promotion_rate) },
    { label: '沪深300站上20日线', value: fmt(data.hs300_above_ma20) },
    { label: '沪深300站上60日线', value: fmt(data.hs300_above_ma60) },
    { label: '沪深300 20日波动率', value: fmt(data.hs300_vol_20d) },
    { label: '大小盘20日比值', value: fmt(data.small_large_ratio_20d) },
    { label: '成长价值20日比值', value: fmt(data.growth_value_ratio_20d) },
  ]
})

async function loadMarket() {
  error.value = ''
  marketMessage.value = ''
  try {
    market.value = await api.marketState(tradeDate.value)
  } catch (err) {
    if (err && err.status === 404) {
      market.value = null
      marketMessage.value = errorMessage(err)
    } else {
      error.value = errorMessage(err)
    }
  }
}

async function loadLists() {
  const results = await Promise.allSettled([
    api.events({ trade_date: tradeDate.value, limit: 20 }),
    api.alerts(50),
    api.jobs(20),
  ])
  events.value = results[0].status === 'fulfilled' ? results[0].value : []
  alerts.value = results[1].status === 'fulfilled' ? results[1].value : []
  jobs.value = results[2].status === 'fulfilled' ? results[2].value : []
  const failed = results.find((item) => item.status === 'rejected')
  if (failed) {
    error.value = errorMessage(failed.reason)
  }
}

async function reload() {
  await Promise.all([loadMarket(), loadLists()])
}

onMounted(reload)
</script>

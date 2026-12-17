<template>
  <div>
    <div class="card">
      <h2>行业与概念板块</h2>
      <div class="toolbar">
        <label class="muted">交易日</label>
        <input v-model="tradeDate" type="date" />
        <label class="muted">类型</label>
        <select v-model="sectorType">
          <option value="">全部</option>
          <option value="industry">行业</option>
          <option value="concept">概念</option>
        </select>
        <label class="muted">数量</label>
        <input v-model.number="limit" type="number" min="1" max="200" style="width: 80px" />
        <button @click="loadSectors">刷新</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div ref="chartRef" class="chart"></div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>排名</th>
              <th>排名变化</th>
              <th>代码</th>
              <th>名称</th>
              <th>类型</th>
              <th>涨跌幅</th>
              <th>5日</th>
              <th>20日</th>
              <th>60日</th>
              <th>相对强度</th>
              <th>上涨占比</th>
              <th>站上20日线占比</th>
              <th>量能倍数20日</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in sectors"
              :key="item.sector_code"
              class="clickable"
              :style="item.sector_code === selectedCode ? 'background:#f0f5ff' : ''"
              @click="selectSector(item.sector_code)"
            >
              <td>{{ fmt(item.rank_20d) }}</td>
              <td>{{ fmt(item.rank_change_5d) }}</td>
              <td>{{ item.sector_code }}</td>
              <td>{{ item.name }}</td>
              <td>{{ item.sector_type }}</td>
              <td>{{ pct(item.pct_chg) }}</td>
              <td>{{ pct(item.ret_5d) }}</td>
              <td>{{ pct(item.ret_20d) }}</td>
              <td>{{ pct(item.ret_60d) }}</td>
              <td>{{ fmt(item.rel_strength_20d) }}</td>
              <td>{{ ratio(item.up_ratio) }}</td>
              <td>{{ ratio(item.above_ma20_ratio) }}</td>
              <td>{{ fmt(item.vol_multiple_20d) }}</td>
            </tr>
            <tr v-if="sectors.length === 0">
              <td colspan="13" class="muted">暂无板块指标数据。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="detail" class="card">
      <h3>
        {{ detail.sector.name }}（{{ detail.sector.sector_code }}）详情
        <span class="muted">{{ detail.trade_date }}</span>
      </h3>
      <h4>最新成分股指标</h4>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>收盘</th>
              <th>涨跌幅</th>
              <th>5日</th>
              <th>20日</th>
              <th>站上20日线</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in detail.constituents" :key="item.thscode">
              <td>{{ item.thscode }}</td>
              <td>{{ item.name }}</td>
              <td>{{ fmt(item.close) }}</td>
              <td>{{ pct(item.pct_chg) }}</td>
              <td>{{ pct(item.ret_5d) }}</td>
              <td>{{ pct(item.ret_20d) }}</td>
              <td>{{ fmt(item.above_ma20) }}</td>
            </tr>
            <tr v-if="detail.constituents.length === 0">
              <td colspan="7" class="muted">暂无成分股指标。</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h4>对应 ETF</h4>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>收盘</th>
              <th>涨跌幅</th>
              <th>20日</th>
              <th>相对强度</th>
              <th>量能倍数20日</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in detail.etfs" :key="item.thscode">
              <td>{{ item.thscode }}</td>
              <td>{{ item.name }}</td>
              <td>{{ fmt(item.close) }}</td>
              <td>{{ pct(item.pct_chg) }}</td>
              <td>{{ pct(item.ret_20d) }}</td>
              <td>{{ fmt(item.rel_strength_20d) }}</td>
              <td>{{ fmt(item.vol_multiple_20d) }}</td>
            </tr>
            <tr v-if="detail.etfs.length === 0">
              <td colspan="7" class="muted">该板块无对应 ETF 映射或暂无指标。</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h4>龙头股池</h4>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>排名</th>
              <th>代码</th>
              <th>名称</th>
              <th>20日平均成交额</th>
              <th>20日涨幅</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in detail.leaders" :key="item.thscode">
              <td>{{ fmt(item.rank) }}</td>
              <td>{{ item.thscode }}</td>
              <td>{{ item.name }}</td>
              <td>{{ fmt(item.avg_turnover_20d) }}</td>
              <td>{{ pct(item.ret_20d) }}</td>
            </tr>
            <tr v-if="detail.leaders.length === 0">
              <td colspan="5" class="muted">暂无龙头股池数据。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, nextTick } from 'vue'
import * as echarts from 'echarts'
import { api, errorMessage } from '../api'

const tradeDate = ref('')
const sectorType = ref('')
const limit = ref(50)
const sectors = ref([])
const selectedCode = ref('')
const detail = ref(null)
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
  if (typeof value === 'boolean') {
    return value ? '是' : '否'
  }
  return String(value)
}

function pct(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  return `${(Number(value) * 100).toFixed(2)}%`
}

function ratio(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  return `${(Number(value) * 100).toFixed(2)}%`
}

function renderChart() {
  if (!chartRef.value) {
    return
  }
  if (!chart) {
    chart = echarts.init(chartRef.value)
  }
  const top = sectors.value.slice(0, 15)
  chart.setOption({
    title: { text: '板块20日涨幅 Top15', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value) => `${(Number(value) * 100).toFixed(2)}%`,
    },
    grid: { left: 60, right: 20, top: 50, bottom: 60 },
    xAxis: {
      type: 'category',
      data: top.map((item) => item.name || item.sector_code),
      axisLabel: { rotate: 30, fontSize: 11 },
    },
    yAxis: { type: 'value', axisLabel: { formatter: (value) => `${(value * 100).toFixed(0)}%` } },
    series: [
      {
        name: '20日涨幅',
        type: 'bar',
        data: top.map((item) => item.ret_20d ?? 0),
        itemStyle: { color: '#2f80ed' },
      },
    ],
  })
}

function handleResize() {
  if (chart) {
    chart.resize()
  }
}

async function loadSectors() {
  error.value = ''
  try {
    sectors.value = await api.sectors({
      trade_date: tradeDate.value,
      sector_type: sectorType.value,
      limit: limit.value || 50,
    })
    await nextTick()
    renderChart()
    if (selectedCode.value) {
      await loadDetail(selectedCode.value)
    }
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function loadDetail(code) {
  try {
    detail.value = await api.sectorDetail(code, tradeDate.value)
  } catch (err) {
    detail.value = null
    error.value = errorMessage(err)
  }
}

async function selectSector(code) {
  selectedCode.value = code
  await loadDetail(code)
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadSectors()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (chart) {
    chart.dispose()
    chart = null
  }
})
</script>

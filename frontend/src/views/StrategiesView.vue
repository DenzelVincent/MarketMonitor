<template>
  <div class="split">
    <div class="card">
      <h2>策略列表</h2>
      <div class="toolbar">
        <input v-model="createName" placeholder="新策略名称" />
        <button :disabled="creating" @click="createStrategy">新建</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="message" class="muted" style="margin-bottom: 8px">{{ message }}</div>
      <div
        v-for="item in strategies"
        :key="item.strategy_id"
        class="list-item"
        :class="{ active: item.strategy_id === selectedId }"
        @click="selectStrategy(item.strategy_id)"
      >
        <div><strong>{{ item.name }}</strong></div>
        <div class="muted">
          {{ item.strategy_id }} · {{ item.status }} · v{{ item.version }}
        </div>
      </div>
      <div v-if="strategies.length === 0" class="muted">暂无策略，请先新建。</div>
    </div>

    <div>
      <div v-if="!selectedId" class="card">
        <p class="muted">请选择或新建一个策略。</p>
      </div>

      <template v-else>
        <div class="card">
          <h3>策略详情：{{ detail?.strategy.name }}（{{ selectedId }}）</h3>
          <p class="muted">
            状态：{{ detail?.strategy.status }} · 版本：{{ detail?.strategy.version }} ·
            调度：{{ displayJson(detail?.strategy.schedule) }}
          </p>
          <div v-if="detail?.memory" class="muted">记忆摘要</div>
          <pre v-if="detail">{{ JSON.stringify(detail.memory, null, 2) }}</pre>
          <div class="muted">策略定义文件 strategy.yaml</div>
          <pre v-if="detail?.strategy_yaml">{{ detail.strategy_yaml }}</pre>
          <p v-else class="muted">尚未确认，暂无 strategy.yaml。</p>
          <div class="toolbar">
            <button class="secondary" @click="viewCandidates">查看候选</button>
            <button class="secondary" @click="loadDetail">刷新详情</button>
          </div>
        </div>

        <div class="card">
          <h3>策略会话</h3>
          <div class="chat-box">
            <div v-for="(entry, index) in chatEntries" :key="index" class="chat-entry">
              <span class="chat-role">{{ entry.role === 'user' ? '用户' : '模型' }}：</span>
              <span>{{ entry.content }}</span>
              <div v-if="entry.toolCalls && entry.toolCalls.length" class="muted">
                工具调用：{{ entry.toolCalls.map((call) => call.name).join('、') }}
              </div>
            </div>
            <div v-if="chatEntries.length === 0" class="muted">
              尚无会话消息，发送消息与大模型讨论选股策略。
            </div>
          </div>
          <div class="toolbar">
            <input
              v-model="chatInput"
              placeholder="输入消息，例如：帮我梳理行业共振策略"
              style="flex: 1; min-width: 240px"
              @keyup.enter="sendChat"
            />
            <button :disabled="chatting" @click="sendChat">{{ chatting ? '发送中…' : '发送' }}</button>
          </div>
        </div>

        <div class="card">
          <h3>确认策略定义</h3>
          <div class="muted">策略定义（JSON 对象）</div>
          <textarea v-model="definitionText" rows="8" style="width: 100%"></textarea>
          <div class="muted" style="margin-top: 8px">调度配置（JSON 对象或留空）</div>
          <textarea v-model="scheduleText" rows="3" style="width: 100%"></textarea>
          <div class="toolbar" style="margin-top: 8px">
            <button :disabled="confirming" @click="confirmStrategy">
              {{ confirming ? '确认中…' : '确认策略并保存版本' }}
            </button>
          </div>
        </div>

        <div class="card">
          <h3>手动运行</h3>
          <div class="toolbar">
            <label class="muted">交易日</label>
            <input v-model="runDate" type="date" />
            <button :disabled="running" @click="runStrategy">
              {{ running ? '运行中…' : '手动运行' }}
            </button>
          </div>
          <pre v-if="runResult">{{ JSON.stringify(runResult, null, 2) }}</pre>
        </div>

        <div class="card">
          <h3>运行记录</h3>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>运行 ID</th>
                  <th>交易日</th>
                  <th>触发</th>
                  <th>状态</th>
                  <th>版本</th>
                  <th>模型</th>
                  <th>调用次数</th>
                  <th>token</th>
                  <th>摘要</th>
                  <th>错误</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in runs" :key="item.run_id">
                  <td>{{ item.run_id }}</td>
                  <td>{{ item.trade_date }}</td>
                  <td>{{ item.trigger }}</td>
                  <td>{{ item.status }}</td>
                  <td>{{ item.strategy_version }}</td>
                  <td>{{ item.model || '-' }}</td>
                  <td>{{ item.call_count }}</td>
                  <td>{{ (item.prompt_tokens || 0) + (item.completion_tokens || 0) }}</td>
                  <td>{{ item.summary || '-' }}</td>
                  <td>{{ item.error || '-' }}</td>
                </tr>
                <tr v-if="runs.length === 0">
                  <td colspan="10" class="muted">暂无运行记录。</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <h3>监测报告</h3>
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
      </template>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorMessage } from '../api'

const route = useRoute()
const router = useRouter()

const strategies = ref([])
const selectedId = ref('')
const detail = ref(null)
const runs = ref([])
const reports = ref([])
const createName = ref('')
const creating = ref(false)
const chatting = ref(false)
const confirming = ref(false)
const running = ref(false)
const chatInput = ref('')
const chatEntries = ref([])
const runDate = ref('')
const runResult = ref(null)
const error = ref('')
const message = ref('')

const definitionText = ref(
  JSON.stringify(
    {
      goal: '跟踪行业与对应 ETF 共振向上的机会',
      targets: ['industry', 'concept', 'etf', 'stock'],
      criteria: ['20日相对强度领先', '成交额量能放大', '站上20日均线'],
      output: '按观察/关注/候选分级输出，附理由与引用指标',
    },
    null,
    2
  )
)
const scheduleText = ref(JSON.stringify({ cron: '15:45', intraday_monitor: false }, null, 2))

function displayJson(value) {
  if (value === null || value === undefined) {
    return '-'
  }
  if (typeof value === 'string') {
    return value
  }
  return JSON.stringify(value)
}

async function loadStrategies() {
  try {
    strategies.value = await api.strategies()
    if (!selectedId.value && strategies.value.length > 0) {
      const queryId = typeof route.query.strategyId === 'string' ? route.query.strategyId : ''
      const target = strategies.value.find((item) => item.strategy_id === queryId)
      await selectStrategy(target ? target.strategy_id : strategies.value[0].strategy_id)
    }
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function selectStrategy(strategyId) {
  selectedId.value = strategyId
  chatEntries.value = []
  chatInput.value = ''
  runResult.value = null
  error.value = ''
  await loadDetail()
}

async function loadDetail() {
  if (!selectedId.value) {
    return
  }
  error.value = ''
  try {
    const [detailData, runsData, reportsData] = await Promise.all([
      api.strategyDetail(selectedId.value),
      api.strategyRuns(selectedId.value, 20),
      api.strategyReports(selectedId.value, 20),
    ])
    detail.value = detailData
    runs.value = runsData
    reports.value = reportsData
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function createStrategy() {
  error.value = ''
  message.value = ''
  if (!createName.value.trim()) {
    error.value = '策略名称不能为空'
    return
  }
  creating.value = true
  try {
    const created = await api.createStrategy(createName.value.trim())
    createName.value = ''
    message.value = `已创建策略 ${created.name}`
    await loadStrategies()
    await selectStrategy(created.strategy_id)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    creating.value = false
  }
}

async function sendChat() {
  error.value = ''
  const text = chatInput.value.trim()
  if (!text || !selectedId.value) {
    return
  }
  chatEntries.value.push({ role: 'user', content: text, toolCalls: [] })
  chatInput.value = ''
  chatting.value = true
  try {
    const result = await api.chatStrategy(selectedId.value, text)
    chatEntries.value.push({
      role: 'assistant',
      content: result.reply,
      toolCalls: result.tool_calls || [],
    })
    await loadDetail()
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    chatting.value = false
  }
}

function parseJsonInput(text, label, allowEmpty) {
  const trimmed = (text || '').trim()
  if (!trimmed) {
    if (allowEmpty) {
      return null
    }
    throw new Error(`${label}不能为空`)
  }
  try {
    return JSON.parse(trimmed)
  } catch (err) {
    throw new Error(`${label}不是合法 JSON：${err.message}`)
  }
}

async function confirmStrategy() {
  error.value = ''
  message.value = ''
  if (!selectedId.value) {
    return
  }
  let definition
  let schedule
  try {
    definition = parseJsonInput(definitionText.value, '策略定义', false)
    if (!definition || typeof definition !== 'object' || Array.isArray(definition)) {
      throw new Error('策略定义必须是 JSON 对象')
    }
    schedule = parseJsonInput(scheduleText.value, '调度配置', true)
    if (schedule !== null && (typeof schedule !== 'object' || Array.isArray(schedule))) {
      throw new Error('调度配置必须是 JSON 对象或留空')
    }
  } catch (err) {
    error.value = err.message
    return
  }
  confirming.value = true
  try {
    const result = await api.confirmStrategy(selectedId.value, definition, schedule)
    message.value = `策略已确认，当前版本 v${result.version}`
    await loadStrategies()
    await loadDetail()
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    confirming.value = false
  }
}

async function runStrategy() {
  error.value = ''
  message.value = ''
  if (!selectedId.value) {
    return
  }
  running.value = true
  try {
    runResult.value = await api.runStrategy(selectedId.value, runDate.value)
    await loadDetail()
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    running.value = false
  }
}

function viewCandidates() {
  router.push({ name: 'candidates', query: { strategyId: selectedId.value } })
}

onMounted(loadStrategies)
</script>

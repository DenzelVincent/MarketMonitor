<template>
  <div>
    <div class="card">
      <h2>系统配置</h2>
      <div class="muted">
        配置保存在数据卷 runtime_config.yaml，新会话/手动运行立即生效
      </div>
      <div v-if="error" class="error" style="margin-top: 12px">{{ error }}</div>
      <div v-if="loading" class="muted" style="margin-top: 12px">加载中…</div>
      <div v-if="notice" class="muted" style="margin-top: 12px; color: #2f855a">
        {{ notice }}
      </div>
    </div>

    <template v-if="!loading">
      <div class="card">
        <h2>同花顺 API</h2>
        <div class="form-row">
          <label class="muted" for="hithink-base-url">API 地址</label>
          <input
            id="hithink-base-url"
            v-model="form.hithink.api_base_url"
            placeholder="https://fuyao.aicubes.cn"
            style="width: 360px; max-width: 100%"
          />
        </div>
        <div class="form-row">
          <label class="muted" for="hithink-api-key">API Key</label>
          <input
            id="hithink-api-key"
            v-model="form.hithink.api_key"
            type="password"
            autocomplete="new-password"
            :placeholder="meta.hithinkKeySet ? '已配置，留空保持不变' : '请输入同花顺 API Key'"
            style="width: 360px; max-width: 100%"
          />
        </div>
        <div class="form-row">
          <span class="muted">Key 来源：{{ sourceLabel(meta.hithinkSource) }}</span>
        </div>
        <div class="form-actions">
          <button :disabled="savingHithink" @click="saveHithink">
            {{ savingHithink ? '保存中…' : '保存同花顺配置' }}
          </button>
        </div>
      </div>

      <div class="card">
        <h2>大模型配置</h2>
        <div class="form-row">
          <label class="muted" for="llm-provider">厂商</label>
          <select id="llm-provider" v-model="form.llm.provider" @change="onProviderChange">
            <option value="">请选择厂商</option>
            <option v-for="item in meta.providers" :key="item.id" :value="item.id">
              {{ item.name }}
            </option>
          </select>
        </div>
        <div class="form-row">
          <label class="muted" for="llm-base-url">Base URL</label>
          <input
            id="llm-base-url"
            v-model="form.llm.base_url"
            placeholder="https://api.deepseek.com/v1"
            style="width: 360px; max-width: 100%"
          />
        </div>
        <div class="form-row">
          <label class="muted" for="llm-model">模型</label>
          <input
            id="llm-model"
            v-model="form.llm.model"
            list="llm-model-options"
            placeholder="deepseek-chat"
            style="width: 360px; max-width: 100%"
          />
          <datalist id="llm-model-options">
            <option v-for="model in providerModels" :key="model" :value="model" />
          </datalist>
        </div>
        <div class="form-row">
          <label class="muted" for="llm-api-key">API Key</label>
          <input
            id="llm-api-key"
            v-model="form.llm.api_key"
            type="password"
            autocomplete="new-password"
            :placeholder="meta.llmKeySet ? '已配置，留空保持不变' : '请输入大模型 API Key'"
            style="width: 360px; max-width: 100%"
          />
        </div>
        <div class="form-row">
          <span class="muted">Key 来源：{{ sourceLabel(meta.llmSource) }}</span>
        </div>
        <div class="form-row">
          <label class="muted" for="llm-timeout">超时（秒）</label>
          <input
            id="llm-timeout"
            v-model.number="form.llm.timeout_seconds"
            type="number"
            min="1"
            max="600"
            style="width: 120px"
          />
        </div>
        <div class="form-row">
          <label class="muted" for="llm-retries">最大重试次数</label>
          <input
            id="llm-retries"
            v-model.number="form.llm.max_retries"
            type="number"
            min="0"
            max="10"
            style="width: 120px"
          />
        </div>
        <div class="form-actions">
          <button :disabled="savingLlm" @click="saveLlm">
            {{ savingLlm ? '保存中…' : '保存大模型配置' }}
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api, errorMessage } from '../api'

const loading = ref(false)
const error = ref('')
const notice = ref('')
const savingHithink = ref(false)
const savingLlm = ref(false)

const form = reactive({
  hithink: {
    api_base_url: '',
    api_key: '',
  },
  llm: {
    provider: '',
    base_url: '',
    api_key: '',
    model: '',
    timeout_seconds: 60,
    max_retries: 2,
  },
})

const meta = reactive({
  hithinkKeySet: false,
  hithinkSource: 'none',
  llmKeySet: false,
  llmSource: 'none',
  providers: [],
})

const providerModels = computed(() => {
  const provider = meta.providers.find((item) => item.id === form.llm.provider)
  return provider && Array.isArray(provider.models) ? provider.models : []
})

function sourceLabel(source) {
  if (source === 'page') {
    return '页面配置'
  }
  if (source === 'env') {
    return '环境变量'
  }
  return '未配置'
}

function applySettings(data) {
  const hithink = data.hithink || {}
  const llm = data.llm || {}
  meta.providers = Array.isArray(data.providers) ? data.providers : []
  meta.hithinkKeySet = Boolean(hithink.api_key_set)
  meta.hithinkSource = hithink.api_key_source || 'none'
  meta.llmKeySet = Boolean(llm.api_key_set)
  meta.llmSource = llm.api_key_source || 'none'

  form.hithink.api_base_url = hithink.api_base_url || ''
  form.hithink.api_key = ''
  form.llm.provider = llm.provider || ''
  form.llm.base_url = llm.base_url || ''
  form.llm.api_key = ''
  form.llm.model = llm.model || ''
  form.llm.timeout_seconds = llm.timeout_seconds ?? 60
  form.llm.max_retries = llm.max_retries ?? 2
}

function onProviderChange() {
  const provider = meta.providers.find((item) => item.id === form.llm.provider)
  if (!provider) {
    return
  }
  if (provider.base_url) {
    form.llm.base_url = provider.base_url
  }
  if (!form.llm.model && Array.isArray(provider.models) && provider.models.length > 0) {
    form.llm.model = provider.models[0]
  }
}

async function loadSettings() {
  loading.value = true
  error.value = ''
  try {
    const data = await api.settings()
    applySettings(data)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function saveHithink() {
  error.value = ''
  notice.value = ''
  savingHithink.value = true
  try {
    const hithink = { api_base_url: form.hithink.api_base_url }
    const apiKey = form.hithink.api_key.trim()
    if (apiKey) {
      hithink.api_key = apiKey
    }
    const data = await api.updateSettings({ hithink })
    applySettings(data)
    notice.value = '配置已保存'
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    savingHithink.value = false
  }
}

async function saveLlm() {
  error.value = ''
  notice.value = ''
  savingLlm.value = true
  try {
    const llm = {
      provider: form.llm.provider,
      base_url: form.llm.base_url,
      model: form.llm.model,
      timeout_seconds: Number(form.llm.timeout_seconds),
      max_retries: Number(form.llm.max_retries),
    }
    const apiKey = form.llm.api_key.trim()
    if (apiKey) {
      llm.api_key = apiKey
    }
    const data = await api.updateSettings({ llm })
    applySettings(data)
    notice.value = '配置已保存'
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    savingLlm.value = false
  }
}

onMounted(loadSettings)
</script>

<style scoped>
.form-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.form-row label {
  min-width: 110px;
}

.form-actions {
  margin-top: 4px;
}
</style>

const API_BASE = '/api'

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

function buildQuery(params = {}) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') {
      continue
    }
    search.append(key, value)
  }
  const query = search.toString()
  return query ? `?${query}` : ''
}

async function parseResponse(response) {
  const contentType = response.headers.get('content-type') || ''
  let payload = null
  if (contentType.includes('application/json')) {
    payload = await response.json()
  } else {
    const text = await response.text()
    payload = text ? { detail: text } : null
  }
  if (!response.ok) {
    let detail = `请求失败 (HTTP ${response.status})`
    if (payload && typeof payload === 'object' && payload.detail !== undefined) {
      detail =
        typeof payload.detail === 'string'
          ? payload.detail
          : JSON.stringify(payload.detail)
    }
    throw new ApiError(detail, response.status, payload ? payload.detail : detail)
  }
  return payload
}

export async function request(path, options = {}) {
  const { method = 'GET', params, body } = options
  const init = { method, headers: {} }
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  const response = await fetch(`${API_BASE}${path}${buildQuery(params)}`, init)
  return parseResponse(response)
}

export function errorMessage(error) {
  if (!error) {
    return ''
  }
  if (error instanceof ApiError) {
    return error.detail ? String(error.detail) : error.message
  }
  return error.message || String(error)
}

export const api = {
  health() {
    return request('/health')
  },
  settings() {
    return request('/settings')
  },
  updateSettings(payload) {
    return request('/settings', { method: 'PUT', body: payload })
  },
  marketState(tradeDate) {
    return request('/market/state', { params: { trade_date: tradeDate } })
  },
  sectors(params = {}) {
    return request('/sectors', { params })
  },
  sectorDetail(sectorCode, tradeDate) {
    return request(`/sectors/${encodeURIComponent(sectorCode)}`, {
      params: { trade_date: tradeDate },
    })
  },
  etfs(params = {}) {
    return request('/etfs', { params })
  },
  events(params = {}) {
    return request('/events', { params })
  },
  jobs(limit = 20) {
    return request('/jobs', { params: { limit } })
  },
  backfillReturns(date) {
    return request('/jobs/backfill-returns', {
      method: 'POST',
      body: date ? { date } : {},
    })
  },
  alerts(limit = 50) {
    return request('/alerts', { params: { limit } })
  },
  trackingSummary(params = {}) {
    return request('/tracking/summary', { params })
  },
  strategies() {
    return request('/strategies')
  },
  createStrategy(name) {
    return request('/strategies', { method: 'POST', body: { name } })
  },
  strategyDetail(strategyId) {
    return request(`/strategies/${encodeURIComponent(strategyId)}`)
  },
  chatStrategy(strategyId, message) {
    return request(`/strategies/${encodeURIComponent(strategyId)}/chat`, {
      method: 'POST',
      body: { message },
    })
  },
  confirmStrategy(strategyId, definition, schedule) {
    return request(`/strategies/${encodeURIComponent(strategyId)}/confirm`, {
      method: 'POST',
      body: { definition, schedule },
    })
  },
  runStrategy(strategyId, tradeDate) {
    const body = {}
    if (tradeDate) {
      body.trade_date = tradeDate
    }
    return request(`/strategies/${encodeURIComponent(strategyId)}/run`, {
      method: 'POST',
      body,
    })
  },
  strategyRuns(strategyId, limit = 20) {
    return request(`/strategies/${encodeURIComponent(strategyId)}/runs`, {
      params: { limit },
    })
  },
  strategyCandidates(strategyId, params = {}) {
    return request(`/strategies/${encodeURIComponent(strategyId)}/candidates`, {
      params,
    })
  },
  strategyReports(strategyId, limit = 20) {
    return request(`/strategies/${encodeURIComponent(strategyId)}/reports`, {
      params: { limit },
    })
  },
}

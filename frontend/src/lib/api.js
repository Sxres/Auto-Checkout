// Backend integration stubs. Each function is one future API call — replace the
// body with a real fetch once the backend exists. The return shapes are the
// contract the UI consumes; keep them stable when wiring real data.

const stripTrailingSlash = (url) => url?.replace(/\/+$/, '')
const API_URL = stripTrailingSlash(import.meta.env.VITE_API_URL ?? 'http://localhost:8000')
const CAPTURE_URL = stripTrailingSlash(import.meta.env.VITE_CAPTURE_API_URL)
const MONITOR_URL = CAPTURE_URL ?? API_URL

export class RecognizeError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

export async function fetchProducts() {
  // [{ sku, name, category, photos, status, retired, art, thumb, price }] — status/photos derived server-side (#20).
  // Unset capture API: keep the in-browser mock (the wizard seeds PRD-xxx products).
  if (!CAPTURE_URL) return []
  try {
    const response = await fetch(`${CAPTURE_URL}/products`)
    if (!response.ok) return []
    const products = await response.json()
    return products.map((p) => ({ ...p, thumb: p.thumb ?? 'beige' }))
  } catch {
    return []
  }
}

async function productRequest(method, path, body) {
  const response = await fetch(`${CAPTURE_URL}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Product request failed.')
  }
  return payload
}

export const addProduct = (product) => productRequest('POST', '/products', product)
export const editProduct = (sku, changes) => productRequest('PATCH', `/products/${encodeURIComponent(sku)}`, changes)

export function reviewFrameUrl(frameId, { width } = {}) {
  if (!frameId) return null
  const base = `${MONITOR_URL}/review/frames/${encodeURIComponent(frameId)}`
  return width ? `${base}?w=${Math.round(width)}` : base
}

function reviewRow(item) {
  return {
    ...item,
    time: formatTime(item.at) ?? 'Just now',
    imageUrl: reviewFrameUrl(item.frameId),
    thumbUrl: reviewFrameUrl(item.frameId, { width: 160 }),
  }
}

export async function fetchReviewQueue() {
  // { items: [{ id, capture, frameId, label, suggested, suggestedSku, match, time, art, box, reason, imageUrl, thumbUrl }], correctedToday, approvedTotal }
  try {
    const tzOffset = new Date().getTimezoneOffset()
    const data = await getJson(`${MONITOR_URL}/review?tzOffset=${encodeURIComponent(tzOffset)}`)
    return {
      items: (data.items ?? []).map(reviewRow),
      correctedToday: data.correctedToday ?? 0,
      approvedTotal: data.approvedTotal ?? 0,
    }
  } catch {
    return { items: [], correctedToday: 0, approvedTotal: 0 }
  }
}

export async function submitReviewScan(frame, meta = {}) {
  if (!frame) return null
  try {
    const body = new FormData()
    body.append('file', frame, 'frame.jpg')
    body.append('suggested_sku', String(meta.suggestedSku ?? ''))
    body.append('suggested_name', String(meta.suggestedName ?? ''))
    body.append('confidence', String(meta.confidence ?? 0))
    body.append('x', String(meta.box?.x ?? 0))
    body.append('y', String(meta.box?.y ?? 0))
    body.append('w', String(meta.box?.w ?? 0))
    body.append('h', String(meta.box?.h ?? 0))
    body.append('reason', String(meta.reason ?? 'low_confidence'))
    body.append('kiosk_id', String(meta.kioskId ?? ''))
    body.append('kiosk_name', String(meta.kioskName ?? 'Kiosk 01'))
    const response = await fetch(`${MONITOR_URL}/review`, {
      method: 'POST',
      body,
      signal: timeout(8000),
    })
    if (!response.ok) return null
    return reviewRow(await response.json())
  } catch {
    return null
  }
}

export async function resolveReviewItem(id, { action = 'approve', sku = null, useForTraining = true, box = null } = {}) {
  const tzOffset = new Date().getTimezoneOffset()
  let response
  try {
    response = await fetch(
      `${MONITOR_URL}/review/${encodeURIComponent(id)}/resolve?tzOffset=${encodeURIComponent(tzOffset)}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, sku, useForTraining, box }),
        signal: timeout(8000),
      },
    )
  } catch {
    throw new RecognizeError('network', 'Could not reach the review service.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Could not save review.')
  }
  return payload
}

function versionRow(r) {
  // report.json from ml/scripts/retrain.py, plus `latest` from GET /models
  const picked = (r.seeds ?? []).find((s) => s.seed === r.picked_seed)?.swipes ?? { right: 0, wrong: 0, rescan: 0 }
  const clips = picked.right + picked.wrong + picked.rescan
  const t = r.version.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$/, '$1-$2-$3T$4:$5:$6Z')
  return {
    v: r.version,
    created: new Date(t).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }),
    images: (r.images ?? 0).toLocaleString('en-US'),
    rate: clips ? `${Math.round((picked.right / clips) * 100)}%` : '--',
    swipes: picked,
    reasons: r.gate.reasons,
    status: r.latest ? 'Live' : r.gate.passed ? 'Archived' : 'Refused',
  }
}

export async function fetchVersions() {
  // [{ v, created, images, rate, swipes, reasons, status: 'Live' | 'Archived' | 'Refused' }], newest first.
  // From the capture API when set, so history shows while the GPU box is stopped; it reads only the bucket.
  try {
    const response = await fetch(`${CAPTURE_URL ?? API_URL}/models`)
    if (!response.ok) return []
    return (await response.json()).map(versionRow)
  } catch {
    return []
  }
}

async function retrainRequest(method) {
  // { state: idle | running | done | failed, seed, epoch, epochs, version, log }. The capture API starts the
  // training VM (#28); without it (local dev on a GPU laptop) the local API runs the job itself.
  let response
  try {
    response = await fetch(`${CAPTURE_URL ?? API_URL}/retrain`, { method })
  } catch {
    throw new RecognizeError('network', 'Could not reach the training service.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Training request failed.')
  }
  return payload
}

// Roll the kiosk back (or forward) to a stored, gate-passed model: POST /models/{v}/promote rewrites latest.json.
export async function promoteModel(version) {
  let response
  try {
    response = await fetch(`${CAPTURE_URL ?? API_URL}/models/${encodeURIComponent(version)}/promote`, { method: 'POST' })
  } catch {
    throw new RecognizeError('network', 'Could not reach the training service.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Could not switch the live model.')
  }
  return payload
}

export const startRetrain = () => retrainRequest('POST')
export const fetchRetrain = () => retrainRequest('GET')

export async function fetchDataset() {
  // { scans, bySku } — approved review scans available as training data
  try {
    const data = await getJson(`${MONITOR_URL}/dataset`)
    return { scans: data.scans ?? 0, bySku: data.bySku ?? {} }
  } catch {
    return { scans: 0, bySku: {} }
  }
}

const EMPTY_UPTIME = {
  uptimePct: null,
  avgLatencyMs: null,
  labels: [],
  values: [],
  latencies: [],
  strip: [],
}

const EMPTY_OVERVIEW = {
  checkoutsToday: 0,
  revenueToday: 0,
  itemsToday: 0,
  recognitionRate: null,
  recognitionSource: null,
  avgCheckoutSeconds: null,
  correctedToday: 0,
  chart: { labels: [], heights: [], revenues: [], items: [] },
  uptime: EMPTY_UPTIME,
  checkouts: [],
}

function formatCheckoutTime(epochS) {
  if (epochS == null) return '--'
  const d = new Date(epochS * 1000)
  const now = new Date()
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  if (sameDay) return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export async function fetchOverview() {
  try {
    const tzOffset = new Date().getTimezoneOffset()
    const data = await getJson(`${MONITOR_URL}/overview?tzOffset=${encodeURIComponent(tzOffset)}`)
    return {
      ...EMPTY_OVERVIEW,
      ...data,
      chart: {
        labels: data.chart?.labels ?? [],
        heights: data.chart?.heights ?? [],
        revenues: data.chart?.revenues ?? [],
        items: data.chart?.items ?? [],
      },
      uptime: {
        ...EMPTY_UPTIME,
        ...(data.uptime ?? {}),
      },
      checkouts: (data.checkouts ?? []).map((c) => ({ ...c, time: formatCheckoutTime(c.at) })),
    }
  } catch {
    return EMPTY_OVERVIEW
  }
}

export async function recordCheckout(checkout) {
  try {
    const response = await fetch(`${MONITOR_URL}/checkouts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(checkout),
      signal: timeout(5000),
    })
    if (!response.ok) return null
    return response.json()
  } catch {
    return null
  }
}

// Monitoring (#27). The always-on capture API owns heartbeats, failures and alerts; without it (local dev)
// the one local API does. The recognition service's numbers reach the capture API as a snapshot it
// publishes to the bucket; the kiosk laptop can also read them live from VITE_API_URL.

const timeout = (ms) => (typeof AbortSignal !== 'undefined' && AbortSignal.timeout ? AbortSignal.timeout(ms) : undefined)

async function getJson(url, ms = 5000) {
  const response = await fetch(url, { signal: timeout(ms) })
  if (!response.ok) throw new Error(`${response.status}`)
  return response.json()
}

export function formatTime(epochS) {
  if (epochS == null) return null
  const d = new Date(epochS * 1000)
  const minutes = Math.round((Date.now() - d) / 60000)
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

const alertRow = (a) => ({ ...a, detectedAt: a.detected, detected: formatTime(a.detected) })

// Live numbers from the recognition service override the bucket snapshot when this browser can reach it.
function withLiveModel(model, live, thresholds) {
  if (!live) return model
  const m = live.model
  const breached =
    (m.inferences >= 20 && m.latency_p95_ms > thresholds.model_latency) ||
    (m.scans >= 20 && m.low_confidence_rate_pct > thresholds.low_confidence)
  const status = live.model_loaded && !breached ? 'ready' : 'attention'
  return { ...model, status, ready: status === 'ready', latencyMs: m.latency_p95_ms, lowConfidenceRate: m.low_confidence_rate_pct }
}

export async function fetchMonitoring() {
  // Model status: null (no data) | ready | attention | offline. alerts: null when the API is unreachable,
  // so the caller keeps the alerts it already has.
  const [server, live] = await Promise.all([
    getJson(`${MONITOR_URL}/monitoring`).catch(() => null),
    CAPTURE_URL ? getJson(`${API_URL}/metrics/summary`, 3000).catch(() => null) : null,
  ])
  if (!server) {
    const model = live
      ? withLiveModel({}, live, { model_latency: Infinity, low_confidence: Infinity })
      : { status: null, ready: null, latencyMs: null, lowConfidenceRate: null }
    return {
      reachable: false,
      kiosk: { online: null, cameraConnected: null, failures24h: null, name: null },
      api: { healthy: false, latencyMs: null, errorRate: null },
      model,
      alerts: null,
    }
  }
  return {
    reachable: true,
    kiosk: server.kiosk,
    api: server.api,
    model: withLiveModel(server.model, live, server.thresholds),
    alerts: server.alerts.map(alertRow),
  }
}

export async function fetchKioskStatus() {
  try {
    const kiosks = await getJson(`${MONITOR_URL}/kiosks`)
    const kiosk = kiosks.find((k) => k.online) ?? kiosks[0]
    if (!kiosk) return { online: false, cameraConnected: false, lastCheck: null }
    return { online: kiosk.online, cameraConnected: kiosk.cameraConnected, lastCheck: formatTime(kiosk.lastSeen) }
  } catch {
    return { online: false, cameraConnected: false, lastCheck: null }
  }
}

export async function resolveAlert(id) {
  let response
  try {
    response = await fetch(`${MONITOR_URL}/alerts/${encodeURIComponent(id)}/resolve`, { method: 'POST' })
  } catch {
    throw new RecognizeError('network', 'Could not reach the monitoring service.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Could not resolve the alert.')
  }
  return alertRow(payload)
}

// Fire-and-forget: a kiosk must keep scanning even when monitoring is down.
export async function sendHeartbeat(kioskId, name, cameraConnected) {
  try {
    await fetch(`${MONITOR_URL}/kiosks/${encodeURIComponent(kioskId)}/heartbeat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ camera_connected: cameraConnected, name }),
      signal: timeout(5000),
    })
  } catch {
    // offline; the next beat retries
  }
}

export async function reportFailure(kioskId, reason) {
  try {
    await fetch(`${MONITOR_URL}/kiosks/${encodeURIComponent(kioskId)}/failures`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: String(reason).slice(0, 64) }),
      signal: timeout(5000),
    })
  } catch {
    // best effort
  }
}

export async function recognizeItems(frame, { stream, t } = {}) {
  // items: [{ key, name, price, art }]
  // detections: [{ label, x, y, w, h }] — box coords in % of the uploaded frame
  // With a stream id and capture time (ms) the server runs the swipe vote: add (item to charge),
  // review (flag reason) and skipped (a newer frame got there first) come back too.
  const body = new FormData()
  body.append('file', frame, 'frame.jpg')
  if (stream) {
    body.append('stream', stream)
    body.append('t', String(t))
  }

  let response
  try {
    // A streamed frame is stale after 1.5 s: newer ones are already on their way.
    response = await fetch(`${API_URL}/recognize`, { method: 'POST', body, signal: timeout(stream ? 1500 : 5000) })
  } catch {
    throw new RecognizeError('network', 'Could not reach the recognition service.')
  }

  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new RecognizeError(detail?.code ?? 'unknown', detail?.message ?? 'Recognition failed.')
  }
  if (!Array.isArray(payload?.items) || !Array.isArray(payload?.detections)) {
    throw new RecognizeError('invalid_response', 'The recognition service returned an unexpected response.')
  }
  return payload
}

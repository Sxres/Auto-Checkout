import * as api from './api.js'

const KEY = 'avc-console-v1'

function load() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) ?? {}
  } catch {
    return {}
  }
}
const saved = load()

// Stable per-browser kiosk ID for heartbeats (#27); the display name can change, the ID does not.
function newKioskId() {
  const random = globalThis.crypto?.randomUUID?.() ?? Math.random().toString(16).slice(2)
  return `kiosk-${random.replace(/-/g, '').slice(0, 12)}`
}

export const app = $state({
  view: 'landing', // landing | manager | kiosk | complete
  page: 'overview', // overview | review | catalog | retraining | monitoring | settings

  kioskId: saved.kioskId ?? newKioskId(),
  kioskName: saved.kioskName ?? 'Kiosk 01',
  pin: saved.pin ?? '', // empty = any 6-digit PIN opens the console until one is set
  settings: {
    cameraSource: 'Camera 01: Integrated webcam',
    quality: '1080p · 30 fps',
    autoStart: true,
    askHelp: true,
    useCorrections: true,
    retention: '30 days',
    lockAfter: '5 minutes',
    ...(saved.settings ?? {}),
  },

  products: [],
  review: [],
  correctedToday: 0,
  versions: [],
  training: null, // GET /retrain: { state, seed, epoch, epochs, version, log }; null when the box is unreachable
  dataset: { scans: 0 },
  catalogImagesRequest: 0,

  checkouts: [],
  metrics: {
    checkoutsToday: 0,
    recognitionRate: null,
    avgCheckoutSeconds: null,
    chart: { labels: [], heights: [] },
  },
  monitoring: null,
  alerts: [],
  kioskStatus: { online: false, cameraConnected: false, lastCheck: null },

  cart: [], // { key, name, price, art, qty }
  detections: [], // { label, x, y, w, h } in % of the camera frame
  phase: 'empty', // empty | items
  modal: null, // review | help | startover
  lastTotal: 0,

  toast: null, // { message, action?, onAction? }
})

let workspaceLoaded = false
export async function loadWorkspace() {
  if (workspaceLoaded) return
  workspaceLoaded = true
  const [products, review, versions, dataset, overview] = await Promise.all([
    api.fetchProducts(),
    api.fetchReviewQueue(),
    api.fetchVersions(),
    api.fetchDataset(),
    api.fetchOverview(),
    refreshMonitoring(),
  ])
  app.products = products
  app.review = review
  app.versions = versions
  app.dataset = dataset
  app.checkouts = overview.checkouts
  app.correctedToday = overview.correctedToday
  app.metrics = {
    checkoutsToday: overview.checkoutsToday,
    recognitionRate: overview.recognitionRate,
    avgCheckoutSeconds: overview.avgCheckoutSeconds,
    chart: overview.chart,
  }
}

// Monitoring (#27): reloaded on load, on every console tab switch, and every 30 s on the Monitoring page.
let monitoringRequest = null
export function refreshMonitoring() {
  monitoringRequest ??= (async () => {
    try {
      const [monitoring, kioskStatus] = await Promise.all([api.fetchMonitoring(), api.fetchKioskStatus()])
      app.monitoring = monitoring
      if (monitoring.alerts) app.alerts = monitoring.alerts // API unreachable: keep the alerts we have
      if (monitoring.reachable) app.kioskStatus = kioskStatus
    } finally {
      monitoringRequest = null
    }
  })()
  return monitoringRequest
}

export async function resolveAlert(alert) {
  if (alert.status !== 'Active') return
  try {
    const updated = await api.resolveAlert(alert.id)
    app.alerts = app.alerts.map((a) => (a.id === updated.id ? updated : a))
    toast(`Marked “${updated.title}” as resolved.`)
  } catch (error) {
    toast(error.message)
  }
}

export function kioskHeartbeat(cameraConnected) {
  return api.sendHeartbeat(app.kioskId, app.kioskName, cameraConnected)
}

export function persist() {
  localStorage.setItem(
    KEY,
    JSON.stringify({ kioskId: app.kioskId, kioskName: app.kioskName, pin: app.pin, settings: app.settings }),
  )
}
if (!saved.kioskId) {
  try {
    persist()
  } catch {
    // storage unavailable: the ID lasts for this session
  }
}

export function go(view, page) {
  app.view = view
  if (page) app.page = page
  app.modal = null
}

let toastTimer
export function toast(message, action) {
  clearTimeout(toastTimer)
  app.toast = { message, action }
  toastTimer = setTimeout(() => (app.toast = null), 4200)
}
export function dismissToast() {
  clearTimeout(toastTimer)
  app.toast = null
}

// Retraining (#16): the GPU box runs ml/scripts/retrain.py; its gate publishes, so there is no manual step.
let trainTimer
export async function refreshTraining() {
  clearTimeout(trainTimer)
  try {
    app.training = await api.fetchRetrain()
  } catch {
    app.training = null // box stopped or unreachable: nothing to show
    return
  }
  if (app.training.state === 'running') {
    trainTimer = setTimeout(refreshTraining, 3000)
    return
  }
  if (app.training.state === 'idle') return
  app.versions = await api.fetchVersions()
}

export async function startTraining() {
  if (app.training?.state === 'running') return
  try {
    app.training = await api.startRetrain()
  } catch (error) {
    toast(error.message)
    return
  }
  trainTimer = setTimeout(refreshTraining, 3000)
}

export const cartCount = () => app.cart.reduce((n, i) => n + i.qty, 0)
export const cartTotal = () => app.cart.reduce((n, i) => n + i.qty * i.price, 0)

export function startCheckout() {
  app.cart = []
  app.detections = []
  app.phase = 'empty'
  resetSwipe()
  go('kiosk')
}

const SCAN_ERRORS = {
  model_unavailable: 'Recognition is offline — the model is not loaded. Please ask staff for help.',
  network: 'Could not reach the recognition service. Check the connection and try again.',
  invalid_response: 'The recognition service returned an unexpected response. Please try again.',
  invalid_image: 'The camera frame could not be read. Please try scanning again.',
  unsupported_media_type: 'The camera frame could not be read. Please try scanning again.',
  image_too_large: 'The camera frame was too large. Please try scanning again.',
}

// Each frame's top box adds its confidence to its product, and the first to reach VOTE_TO_ADD
// is charged. Higher VOTE_TO_ADD demands more sustained, confident agreement before charging,
// so a fleeting false positive doesn't ring up.
// The retrain gate (ml/scripts/gate.py) charges swipe clips the same way: change both together.
const VOTE_TO_ADD = 2.0 // 2.5 left 7 of 25 swipe clips unrung at 11 fps; below 2.0 rescans turn into wrong charges (ml/README.md)
// Time-based, not frame-count-based, so re-arming does not speed up with the poll rate
// and a brief detection dropout cannot charge the same item twice. Also used by ml/scripts/gate.py.
const REARM_EMPTY_MS = 450

let votes = new Map()
let emptySince = null
let charged = false
let observing = false
let lastError = null

function resetSwipe() {
  votes.clear()
  emptySince = null
  charged = false
  lastError = null
}

const scannerBeep = new Audio('/sounds/scanner-beep.wav')

function addToBasket(item) {
  const existing = app.cart.find((i) => i.key === item.key)
  if (existing) existing.qty += 1
  else app.cart.push({ ...item, qty: 1 })
  app.phase = 'items'
  scannerBeep.currentTime = 0
  // Rejected until the first user gesture; the kiosk start tap unlocks it.
  scannerBeep.play().catch(() => {})
}

export async function observe(frame) {
  if (observing) return
  observing = true
  try {
    const result = await api.recognizeItems(frame)
    lastError = null
    app.detections = result.detections
    const top = result.items[0]

    if (!top) {
      emptySince ??= performance.now()
      // The item has left the frame, so the next swipe can be charged.
      if (performance.now() - emptySince >= REARM_EMPTY_MS) {
        votes.clear()
        charged = false
      }
      return
    }

    emptySince = null
    if (charged) return

    votes.set(top.key, (votes.get(top.key) ?? 0) + result.detections[0].confidence)
    const leader = [...votes.entries()].reduce((a, b) => (b[1] > a[1] ? b : a))
    if (leader[1] >= VOTE_TO_ADD) {
      addToBasket(top)
      charged = true
      votes.clear()
    }
  } catch (error) {
    app.detections = []
    // Polling repeats several times a second; only announce a change of failure.
    if (lastError !== error.code) {
      lastError = error.code
      toast(SCAN_ERRORS[error.code] ?? 'Recognition failed. Retrying…')
      api.reportFailure(app.kioskId, error.code ?? 'unknown') // one per failure episode, not per frame
    }
  } finally {
    observing = false
  }
}

export function setQty(key, delta) {
  const item = app.cart.find((i) => i.key === key)
  if (!item) return
  item.qty += delta
  if (item.qty <= 0) removeItem(key)
}

export function removeItem(key) {
  app.cart = app.cart.filter((i) => i.key !== key)
  if (app.cart.length === 0) app.phase = 'empty'
}

export function confirmCheckout() {
  app.lastTotal = cartTotal()
  app.modal = null
  go('complete')
}

export function clearBasket() {
  app.cart = []
  app.detections = []
  app.phase = 'empty'
  app.modal = null
  resetSwipe()
}

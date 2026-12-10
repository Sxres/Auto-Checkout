import { tick } from 'svelte'
import * as api from './api.js'
import { DEFAULT_THEME, applyTheme, isValidTheme } from './themes.js'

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
  theme: isValidTheme(saved.theme) ? saved.theme : DEFAULT_THEME,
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
    revenueToday: 0,
    itemsToday: 0,
    recognitionRate: null,
    recognitionSource: null,
    avgCheckoutSeconds: null,
    chart: { labels: [], heights: [], revenues: [], items: [] },
    uptime: { uptimePct: null, avgLatencyMs: null, labels: [], values: [], latencies: [], strip: [] },
  },
  monitoring: null,
  workspaceStatus: 'loading', // loading | live | offline
  alerts: [],
  kioskStatus: { online: false, cameraConnected: false, lastCheck: null },

  cart: [], // { key, name, price, art, qty }
  detections: [], // { label, x, y, w, h } in % of the camera frame
  phase: 'empty', // empty | items
  modal: null, // review | help | startover
  managerGateOpen: false,
  lastTotal: 0,

  toast: null, // { message, action?, onAction? }
})

let workspaceLoaded = false
export async function loadWorkspace() {
  if (workspaceLoaded) return
  workspaceLoaded = true
  const [products, reviewData, versions, dataset, overview] = await Promise.all([
    api.fetchProducts(),
    api.fetchReviewQueue(),
    api.fetchVersions(),
    api.fetchDataset(),
    api.fetchOverview(),
    refreshMonitoring(),
  ])
  app.products = products
  app.review = reviewData.items
  app.correctedToday = reviewData.correctedToday
  app.versions = versions
  app.dataset = { scans: dataset.scans || reviewData.approvedTotal || 0, bySku: dataset.bySku ?? {} }
  applyOverview(overview)
  app.workspaceStatus = app.monitoring?.reachable || products.length > 0 ? 'live' : 'offline'
}

function applyOverview(overview) {
  app.checkouts = overview.checkouts ?? []
  app.metrics = {
    checkoutsToday: overview.checkoutsToday ?? 0,
    revenueToday: overview.revenueToday ?? 0,
    itemsToday: overview.itemsToday ?? 0,
    recognitionRate: overview.recognitionRate ?? null,
    recognitionSource: overview.recognitionSource ?? null,
    avgCheckoutSeconds: overview.avgCheckoutSeconds ?? null,
    chart: overview.chart ?? { labels: [], heights: [], revenues: [], items: [] },
    uptime: overview.uptime ?? { uptimePct: null, avgLatencyMs: null, labels: [], values: [], latencies: [], strip: [] },
  }
}

let reviewRequest = null
export function refreshReviewQueue() {
  reviewRequest ??= (async () => {
    try {
      const data = await api.fetchReviewQueue()
      app.review = data.items
      app.correctedToday = data.correctedToday
      app.dataset = { ...app.dataset, scans: data.approvedTotal }
    } finally {
      reviewRequest = null
    }
  })()
  return reviewRequest
}

export async function refreshDataset() {
  const data = await api.fetchDataset()
  app.dataset = data
}

export async function resolveReview(item, { action = 'approve', sku = null, box = null } = {}) {
  const res = await api.resolveReviewItem(item.id, {
    action,
    sku,
    box,
    useForTraining: app.settings.useCorrections,
  })
  app.review = app.review.filter((r) => r.id !== item.id)
  app.correctedToday = res.correctedToday ?? app.correctedToday
  if (res.approvedTotal != null) {
    app.dataset = { ...app.dataset, scans: res.approvedTotal }
  }
  if (action === 'dismiss') {
    toast(`Dismissed ${item.id}.`)
  } else if (action === 'no_product') {
    toast(res.trained ? `Saved ${item.id} as “no product” for the next retraining run.` : `Marked ${item.id} as no product.`)
  } else if (res.trained) {
    toast(`Saved “${res.productName ?? sku}” for the next retraining run.`)
  } else {
    toast(`Confirmed “${res.productName ?? sku}”.`)
  }
  return res
}

let overviewRequest = null
export function refreshOverview() {
  overviewRequest ??= (async () => {
    try {
      applyOverview(await api.fetchOverview())
    } finally {
      overviewRequest = null
    }
  })()
  return overviewRequest
}

// Monitoring (#27): reloaded on load, on every console tab switch, and every 30 s on the Monitoring page.
let monitoringRequest = null
export function refreshMonitoring() {
  monitoringRequest ??= (async () => {
    try {
      const [monitoring, kioskStatus] = await Promise.all([api.fetchMonitoring(), api.fetchKioskStatus()])
      app.monitoring = monitoring
      if (monitoring.alerts) app.alerts = monitoring.alerts // API unreachable: keep the alerts we have
      if (monitoring.reachable) {
        app.kioskStatus = kioskStatus
        app.workspaceStatus = 'live'
      } else if (app.workspaceStatus === 'loading') {
        app.workspaceStatus = 'offline'
      }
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
    JSON.stringify({
      kioskId: app.kioskId,
      kioskName: app.kioskName,
      theme: app.theme,
      pin: app.pin,
      settings: app.settings,
    }),
  )
}
function commitTheme(valid, onCommit) {
  app.theme = applyTheme(valid)
  onCommit?.()
  try {
    persist()
  } catch {
    // storage unavailable: theme applies for this session
  }
}

function resolveThemeOrigin(origin) {
  if (origin && typeof origin.x === 'number' && typeof origin.y === 'number') {
    return { x: origin.x, y: origin.y }
  }
  if (origin && typeof origin.clientX === 'number' && typeof origin.clientY === 'number') {
    if (origin.clientX !== 0 || origin.clientY !== 0) {
      return { x: origin.clientX, y: origin.clientY }
    }
    if (origin.currentTarget?.getBoundingClientRect) {
      const rect = origin.currentTarget.getBoundingClientRect()
      if (rect.width > 0 || rect.height > 0) {
        return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
      }
    }
  }
  if (origin && typeof origin.getBoundingClientRect === 'function') {
    const rect = origin.getBoundingClientRect()
    if (rect.width > 0 || rect.height > 0) {
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
    }
  }
  if (typeof document !== 'undefined' && document.activeElement?.getBoundingClientRect) {
    const rect = document.activeElement.getBoundingClientRect()
    if (rect.width > 0 && rect.height > 0) {
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
    }
  }
  return {
    x: typeof window !== 'undefined' ? window.innerWidth * 0.8 : 0,
    y: 28,
  }
}

let activeThemeTransition = null
let activeThemeAnimation = null
let themeTransitionAborted = false
let clearInterrupts = null

function endThemeWashCleanup() {
  clearInterrupts?.()
  clearInterrupts = null
  activeThemeAnimation = null
  activeThemeTransition = null
  themeTransitionAborted = false
  if (typeof document !== 'undefined') {
    document.documentElement.classList.remove('theme-transitioning')
  }
}

function finishThemeTransition() {
  clearInterrupts?.()
  clearInterrupts = null
  themeTransitionAborted = true
  if (activeThemeAnimation) {
    const anim = activeThemeAnimation
    activeThemeAnimation = null
    try {
      anim.finish()
    } catch {
      // ignore if already finished
    }
  }
}

export function setTheme(id, origin = null, onCommit = null) {
  const valid = isValidTheme(id) ? id : DEFAULT_THEME
  if (valid === app.theme) {
    onCommit?.()
    return
  }

  const reduced =
    typeof window !== 'undefined' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches

  if (typeof document === 'undefined' || reduced || typeof document.startViewTransition !== 'function') {
    commitTheme(valid, onCommit)
    return
  }

  const { x, y } = resolveThemeOrigin(origin)
  const endRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y),
  )

  finishThemeTransition()

  const root = document.documentElement
  root.classList.add('theme-transitioning')

  // Immediately yield control if the user scrolls or swipes mid-transition
  const onWheel = (e) => {
    const scroller = document.querySelector('.view-layer.scrollable')
    const before = scroller?.scrollTop ?? 0
    finishThemeTransition()
    if (scroller && e.deltaY) {
      requestAnimationFrame(() => {
        if (scroller.scrollTop === before) {
          scroller.scrollBy({ top: e.deltaY, behavior: 'instant' })
        }
      })
    }
  }
  const onInterrupt = () => finishThemeTransition()
  window.addEventListener('wheel', onWheel, { passive: true, once: true })
  window.addEventListener('touchmove', onInterrupt, { passive: true, once: true })
  clearInterrupts = () => {
    window.removeEventListener('wheel', onWheel)
    window.removeEventListener('touchmove', onInterrupt)
  }

  themeTransitionAborted = false
  const transition = document.startViewTransition(async () => {
    commitTheme(valid, onCommit)
    await tick()
  })
  activeThemeTransition = transition

  transition.ready
    .then(() => {
      if (activeThemeTransition !== transition || themeTransitionAborted) return
      activeThemeAnimation = root.animate(
        {
          clipPath: [
            `circle(0px at ${x}px ${y}px)`,
            `circle(${endRadius}px at ${x}px ${y}px)`,
          ],
        },
        {
          duration: 360,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          pseudoElement: '::view-transition-new(root)',
        },
      )
    })
    .catch(() => {})

  transition.finished
    .catch(() => {})
    .finally(() => {
      if (activeThemeTransition === transition) {
        endThemeWashCleanup()
      }
    })
}
applyTheme(app.theme)
if (!saved.kioskId) {
  try {
    persist()
  } catch {
    // storage unavailable: the ID lasts for this session
  }
}

export function openManagerGate() {
  finishThemeTransition()
  app.managerGateOpen = true
}
export function closeManagerGate() {
  app.managerGateOpen = false
}

export function go(view, page, opts = {}) {
  finishThemeTransition()
  app.view = view
  if (page) app.page = page
  app.modal = null
  app.managerGateOpen = Boolean(opts.openGate)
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

export async function promoteVersion(version) {
  try {
    await api.promoteModel(version)
  } catch (error) {
    toast(error.message)
    return false
  }
  toast(`Version ${version} is now live. Kiosks switch to it within a minute.`)
  app.versions = await api.fetchVersions()
  return true
}

export const cartCount = () => app.cart.reduce((n, i) => n + i.qty, 0)
export const cartTotal = () => app.cart.reduce((n, i) => n + i.qty * i.price, 0)

let checkoutOpenedAt = null
let checkoutFirstScanAt = null
let basketEdited = false
let staffCalledDuringCheckout = false

export function markStaffCalled() {
  staffCalledDuringCheckout = true
}

export function startCheckout() {
  app.cart = []
  app.detections = []
  app.phase = 'empty'
  checkoutOpenedAt = Date.now()
  checkoutFirstScanAt = null
  basketEdited = false
  staffCalledDuringCheckout = false
  lastScanByKey.clear()
  resetSwipe()
  go('kiosk')
}

const SCAN_ERRORS = {
  model_unavailable: 'Recognition is offline because the model is not loaded. Please ask staff for help.',
  network: 'Could not reach the recognition service. Check the connection and try again.',
  invalid_response: 'The recognition service returned an unexpected response. Please try again.',
  invalid_image: 'The camera frame could not be read. Please try scanning again.',
  unsupported_media_type: 'The camera frame could not be read. Please try scanning again.',
  image_too_large: 'The camera frame was too large. Please try scanning again.',
}

// Fallback for a recognition server without the server-side vote (backend/app/streams.py). Each frame's
// top box adds its confidence to its product, and the first to reach VOTE_TO_ADD is charged; votes reset
// once the frame has been empty for REARM_EMPTY_MS. Same rule as ml/scripts/swipe.py.
// shortcut: delete the client vote once every recognition box runs the stream-aware /recognize.
const VOTE_TO_ADD = 2.0
const REARM_EMPTY_MS = 450
const LOW_CONF_THRESHOLD = 0.6 // matches AVC_LOW_CONFIDENCE in backend/app/telemetry.py
const REVIEW_COOLDOWN_MS = 10_000
const REMOVED_SCAN_WINDOW_MS = 120_000

// The kiosk sends ~15 frames a second with up to MAX_IN_FLIGHT awaiting replies; replies can come back
// out of order, so only the newest frame's boxes are shown, but every reply's add is charged.
const MAX_IN_FLIGHT = 3
const newStreamId = () => (globalThis.crypto?.randomUUID?.() ?? `${Math.random()}`).replace(/[^a-z0-9]/gi, '').slice(0, 32)
let streamId = newStreamId()
let inFlight = 0
let newestShownT = -Infinity
let chargesSeen = 0 // the server's charge count for this stream

let votes = new Map()
let emptySince = null
let charged = false
let lastError = null
let swipeFlagged = false
let lastReviewFlagAt = 0
const lastScanByKey = new Map()

function resetSwipe() {
  streamId = newStreamId() // a fresh server-side vote; replies to the old stream are dropped
  newestShownT = -Infinity
  chargesSeen = 0
  votes.clear()
  emptySince = null
  charged = false
  swipeFlagged = false
  lastError = null
}

function queueUncertainScan(frame, detection, item, reason) {
  api.submitReviewScan(frame, {
    suggestedSku: item?.sku ?? item?.key ?? detection?.sku ?? '',
    suggestedName: item?.name ?? detection?.label ?? '',
    confidence: detection?.confidence ?? 0,
    box: detection,
    reason,
    kioskId: app.kioskId,
    kioskName: app.kioskName,
  })
}

const scannerBeep = new Audio('/sounds/scanner-beep.wav')

function addToBasket(item) {
  checkoutFirstScanAt ??= Date.now()
  const existing = app.cart.find((i) => i.key === item.key)
  if (existing) existing.qty += 1
  else app.cart.push({ ...item, qty: 1 })
  app.phase = 'items'
  scannerBeep.currentTime = 0
  // Rejected until the first user gesture; the kiosk start tap unlocks it.
  scannerBeep.play().catch(() => {})
}

function chargeScan(frame, detection, item) {
  addToBasket(item)
  lastScanByKey.set(item.key, { frame, detection, item, at: Date.now() })
}

// Quietly capture one uncertain frame per swipe (throttled) for human review.
function flagForReview(frame, detection, item, reason) {
  const nowMs = Date.now()
  if (nowMs - lastReviewFlagAt < REVIEW_COOLDOWN_MS) return false
  lastReviewFlagAt = nowMs
  queueUncertainScan(frame, detection, item, reason)
  return true
}

// t: the frame's capture time (performance.now()).
export async function observe(frame, t) {
  if (inFlight >= MAX_IN_FLIGHT) return
  inFlight += 1
  const stream = streamId
  try {
    const result = await api.recognizeItems(frame, { stream, t })
    if (stream !== streamId) return // basket cleared or checkout restarted meanwhile
    lastError = null
    if (result.skipped) return

    const serverVote = 'skipped' in result
    if (serverVote && result.add && result.charge > chargesSeen) {
      chargesSeen = result.charge
      chargeScan(frame, result.detections[0], result.add)
    }
    if (t < newestShownT) return // a newer frame's reply already came back
    newestShownT = t
    app.detections = result.detections
    const top = result.items[0]
    const topDet = result.detections[0]

    if (serverVote) {
      if (result.review) flagForReview(frame, topDet, top, result.review)
      return
    }

    if (!top) {
      emptySince ??= t
      // The item has left the frame, so the next swipe can be charged.
      if (t - emptySince >= REARM_EMPTY_MS) {
        votes.clear()
        charged = false
        swipeFlagged = false
      }
      return
    }

    emptySince = null
    if (charged) return

    votes.set(top.key, (votes.get(top.key) ?? 0) + topDet.confidence)

    if (!swipeFlagged) {
      if (votes.size >= 2) swipeFlagged = flagForReview(frame, topDet, top, 'ambiguous')
      else if (topDet.confidence < LOW_CONF_THRESHOLD) swipeFlagged = flagForReview(frame, topDet, top, 'low_confidence')
    }

    const leader = [...votes.entries()].reduce((a, b) => (b[1] > a[1] ? b : a))
    if (leader[1] >= VOTE_TO_ADD) {
      chargeScan(frame, topDet, top)
      charged = true
      votes.clear()
    }
  } catch (error) {
    if (stream !== streamId) return
    app.detections = []
    // Frames go out ~15 times a second; only announce a change of failure.
    if (lastError !== error.code) {
      lastError = error.code
      toast(SCAN_ERRORS[error.code] ?? 'Recognition failed. Retrying…')
      api.reportFailure(app.kioskId, error.code ?? 'unknown') // one per failure episode, not per frame
    }
  } finally {
    inFlight -= 1
  }
}

export function setQty(key, delta) {
  const item = app.cart.find((i) => i.key === key)
  if (!item) return
  basketEdited = true
  item.qty += delta
  if (item.qty <= 0) removeItem(key)
}

// Set an exact quantity (used by the cart dropdown); 0 or less removes the item.
export function setQuantity(key, qty) {
  const item = app.cart.find((i) => i.key === key)
  if (!item) return
  const next = Math.floor(Number(qty))
  if (!Number.isFinite(next) || next === item.qty) return
  basketEdited = true
  item.qty = next
  if (item.qty <= 0) removeItem(key)
}

export function removeItem(key) {
  basketEdited = true
  const scan = lastScanByKey.get(key)
  if (scan) {
    lastScanByKey.delete(key)
    if (Date.now() - scan.at <= REMOVED_SCAN_WINDOW_MS) {
      queueUncertainScan(scan.frame, scan.detection, scan.item, 'removed_at_kiosk')
    }
  }
  app.cart = app.cart.filter((i) => i.key !== key)
  if (app.cart.length === 0) app.phase = 'empty'
}

export function confirmCheckout() {
  const items = app.cart.map((i) => ({
    sku: i.sku ?? i.key ?? '',
    name: i.name,
    qty: i.qty,
    price: i.price,
  }))
  const started = checkoutFirstScanAt ?? checkoutOpenedAt ?? Date.now()
  const durationSeconds = Math.max(1, Math.round((Date.now() - started) / 1000))
  const payload = {
    kioskId: app.kioskId,
    kioskName: app.kioskName,
    items,
    durationSeconds,
    edited: basketEdited,
    staffAssisted: staffCalledDuringCheckout,
  }
  app.lastTotal = cartTotal()
  app.modal = null
  checkoutFirstScanAt = null
  basketEdited = false
  staffCalledDuringCheckout = false
  lastScanByKey.clear()
  go('complete')
  if (items.length > 0) {
    api.recordCheckout(payload).then((saved) => {
      if (saved) refreshOverview()
    })
  }
}

export function clearBasket() {
  app.cart = []
  app.detections = []
  app.phase = 'empty'
  app.modal = null
  checkoutOpenedAt = Date.now()
  checkoutFirstScanAt = null
  basketEdited = false
  staffCalledDuringCheckout = false
  lastScanByKey.clear()
  resetSwipe()
}

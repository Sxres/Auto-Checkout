// Capture service client for the guided capture flow (issue #18). Mirrors the
// API contract documented in ml/README.md (implemented server-side in #14):
//
//   GET  /products          -> catalog products
//   POST /captures {sku,kind} -> {capture_id, upload:{url, fields, expires_in}}
//   GET  /captures/{id}     -> {capture_id, sku, kind, status, frames, created_at, images}
//   GET  /captures?sku=     -> that product's captures
//   GET  /captures/{id}/images/{name} -> annotated frame JPEG
//
// kind = train|val|swipe; status = awaiting_upload|processing|ready. A failed
// annotation stays "processing" (its error is in the logs) — there is no
// "failed" API status. frames = {sampled, labelled}, null before ready; a swipe
// manifest has labelled: 0. images = frame JPEG names, listed only once ready
// (swipes save no frames).
//
// Set VITE_CAPTURE_API_URL to talk to the real #14 backend. Unset, an in-browser
// mock simulates the whole contract so the flow is demonstrable now. The mock
// lives in a module-level Map: it survives closing the modal but resets on page
// reload. The real API persists server-side.
//
// Catalog seam: the mock validates SKUs against the UI catalog (app.products,
// PRD-xxx). The real GET /products returns backend/app/catalog.json (COKE-330,
// ...). When #14 lands, wire fetchProducts() to the capture API so both converge.

import { app } from './state.svelte.js'
import { extFor } from './record.js'

const CAPTURE_URL = import.meta.env.VITE_CAPTURE_API_URL?.replace(/\/+$/, '')
const KINDS = ['train', 'val', 'swipe']

export class CaptureError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// --- Mock implementation -----------------------------------------------------

const store = new Map()

const mockFrames = (kind) =>
  kind === 'train' ? { sampled: 90, labelled: 88 } : kind === 'val' ? { sampled: 45, labelled: 44 } : { sampled: 9, labelled: 0 }

const mockRefresh = (record) => {
  if (record.status === 'processing' && record.readyAt && Date.now() >= record.readyAt) {
    record.status = 'ready'
    record.frames = mockFrames(record.kind)
  }
  return record
}

const mock = {
  async fetchCaptureProducts() {
    return app.products.map((p) => ({ sku: p.sku, name: p.name, category: p.category, price: p.price }))
  },

  async createCapture(sku, kind) {
    if (!KINDS.includes(kind)) throw new CaptureError('invalid_kind', `Unknown capture kind "${kind}".`)
    if (!app.products.some((p) => p.sku === sku)) throw new CaptureError('invalid_sku', `SKU "${sku}" is not in the catalog.`)
    await delay(150)
    const capture_id = crypto.randomUUID().replaceAll('-', '')
    const record = { capture_id, sku, kind, status: 'awaiting_upload', frames: null, blob: null, readyAt: null, created_at: new Date().toISOString() }
    store.set(capture_id, record)
    return {
      capture_id,
      upload: {
        url: 'https://mock-capture.local/upload',
        fields: {
          key: `raw/${capture_id}/source.webm`,
          'Content-Type': 'video/webm',
          policy: 'mock',
          'x-goog-signature': 'mock',
        },
        expires_in: 300,
      },
    }
  },

  async uploadCapture(capture, blob, { onProgress, signal } = {}) {
    const record = store.get(capture.capture_id)
    if (!record) throw new CaptureError('not_found', 'Capture not found.')
    const ticks = 10
    for (let i = 1; i <= ticks; i++) {
      if (signal?.aborted) throw new CaptureError('aborted', 'Upload cancelled.')
      await delay(120)
      onProgress?.(i / ticks)
    }
    if (signal?.aborted) throw new CaptureError('aborted', 'Upload cancelled.')
    record.blob = blob
    record.status = 'processing'
    // Compressed stand-in for the real annotator (~25-60 s per video).
    record.readyAt = Date.now() + 4000
  },

  async getCapture(id) {
    const record = store.get(id)
    if (!record) throw new CaptureError('not_found', 'Capture not found.')
    mockRefresh(record)
    const { capture_id, sku, kind, status, frames, created_at } = record
    return { capture_id, sku, kind, status, frames, created_at, images: [] }
  },

  async listCaptures(sku) {
    return [...store.values()]
      .filter((r) => r.sku === sku)
      .map(mockRefresh)
      .map((r) => ({
        capture_id: r.capture_id,
        sku: r.sku,
        kind: r.kind,
        status: r.status,
        frames: r.frames,
        created_at: r.created_at,
        images: [],
      }))
  },
}

// --- HTTP implementation (dormant until #14 deploys) -------------------------

async function request(path, options) {
  let response
  try {
    response = await fetch(`${CAPTURE_URL}${path}`, options)
  } catch {
    throw new CaptureError('network', 'Could not reach the capture service.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new CaptureError(detail?.code ?? 'unknown', detail?.message ?? 'Capture request failed.')
  }
  return payload
}

const http = {
  fetchCaptureProducts() {
    return request('/products')
  },

  createCapture(sku, kind) {
    return request('/captures', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sku, kind }),
    })
  },

  getCapture(id) {
    return request(`/captures/${id}`)
  },

  listCaptures(sku) {
    return request(`/captures?sku=${encodeURIComponent(sku)}`)
  },

  // Signed GCS POST. XMLHttpRequest is the only way to report real upload
  // progress (fetch cannot). Fields go first, then the file, per the GCS POST contract.
  uploadCapture(capture, blob, { onProgress, signal } = {}) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      const form = new FormData()
      for (const [key, value] of Object.entries(capture.upload.fields)) form.append(key, value)
      form.append('file', blob, `source.${extFor(blob.type)}`)

      const onAbort = () => xhr.abort()
      signal?.addEventListener('abort', onAbort, { once: true })

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress?.(event.loaded / event.total)
      }
      xhr.onload = () => {
        signal?.removeEventListener('abort', onAbort)
        if (xhr.status === 201 || xhr.status === 204 || xhr.status === 200) {
          onProgress?.(1)
          resolve()
        } else {
          reject(new CaptureError('upload_failed', `Upload failed (${xhr.status}).`))
        }
      }
      xhr.onerror = () => {
        signal?.removeEventListener('abort', onAbort)
        reject(new CaptureError('network', 'Could not reach the upload endpoint.'))
      }
      xhr.onabort = () => {
        signal?.removeEventListener('abort', onAbort)
        reject(new CaptureError('aborted', 'Upload cancelled.'))
      }
      // VITE_UPLOAD_PROXY (dev pass-through, vite.config.js) sends the signed GCS POST via the dev server.
      const proxy = import.meta.env.VITE_UPLOAD_PROXY
      xhr.open('POST', proxy ? capture.upload.url.replace('https://storage.googleapis.com', proxy) : capture.upload.url)
      xhr.send(form)
    })
  },
}

const impl = CAPTURE_URL ? http : mock

const capturesCache = new Map()
const capturesInFlight = new Map()
const preloadedImages = new Map()
const MAX_PRELOADED_IMAGES = 200

export const fetchCaptureProducts = (...args) => impl.fetchCaptureProducts(...args)
export const createCapture = (...args) => impl.createCapture(...args)
export const uploadCapture = (...args) => impl.uploadCapture(...args)
export const getCapture = (...args) => impl.getCapture(...args)

export function getCachedCaptures(sku) {
  return capturesCache.get(sku) ?? null
}

export function invalidateCaptures(sku) {
  if (sku) capturesCache.delete(sku)
  else capturesCache.clear()
}

export function listCaptures(sku, { fresh = false } = {}) {
  if (!fresh && capturesCache.has(sku)) return Promise.resolve(capturesCache.get(sku))
  if (!fresh && capturesInFlight.has(sku)) return capturesInFlight.get(sku)

  const promise = impl
    .listCaptures(sku)
    .then((rows) => {
      capturesCache.set(sku, rows)
      return rows
    })
    .finally(() => {
      if (capturesInFlight.get(sku) === promise) capturesInFlight.delete(sku)
    })

  capturesInFlight.set(sku, promise)
  return promise
}

// Frame image URL for the catalog viewer. The mock has no frame JPEGs.
// Pass { width } (e.g. 220) to request a lightweight resized thumbnail for strips.
export function captureImageUrl(captureId, name, { width } = {}) {
  if (!CAPTURE_URL) return null
  const base = `${CAPTURE_URL}/captures/${captureId}/images/${encodeURIComponent(name)}`
  return width ? `${base}?w=${width}` : base
}

// The annotator's box for one frame, YOLO-normalized { cx, cy, w, h }, or null. Labels never change.
const boxCache = new Map()
export function fetchCaptureBox(captureId, name) {
  if (!CAPTURE_URL) return Promise.resolve(null)
  const key = `${captureId}/${name}`
  if (!boxCache.has(key)) {
    const promise = request(`/captures/${captureId}/labels/${encodeURIComponent(name)}`).catch(() => {
      boxCache.delete(key) // retry next time; a missing label just shows no box
      return null
    })
    boxCache.set(key, promise)
  }
  return boxCache.get(key)
}

export const framesSupported = Boolean(CAPTURE_URL)
export const THUMB_WIDTH = 220

export function preloadImage(url, { priority = 'low' } = {}) {
  if (!url || typeof Image === 'undefined') return
  if (preloadedImages.has(url)) {
    const img = preloadedImages.get(url)
    preloadedImages.delete(url)
    preloadedImages.set(url, img)
    return
  }
  const img = new Image()
  img.decoding = 'async'
  if ('fetchPriority' in img) img.fetchPriority = priority
  img.onload = () => {
    img.decode?.().catch(() => {})
  }
  img.src = url
  preloadedImages.set(url, img)
  if (preloadedImages.size > MAX_PRELOADED_IMAGES) {
    preloadedImages.delete(preloadedImages.keys().next().value)
  }
}

export function prefetchProductMedia(sku, { frames = 4, thumbs = 6 } = {}) {
  if (!framesSupported || !sku) return Promise.resolve()
  return listCaptures(sku)
    .then((rows) => {
      const sorted = [...rows].sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
      const first = sorted.find((c) => c.images?.length > 0)
      if (!first) return
      for (const name of first.images.slice(0, frames)) {
        preloadImage(captureImageUrl(first.capture_id, name), { priority: 'low' })
      }
      for (const name of first.images.slice(0, thumbs)) {
        preloadImage(captureImageUrl(first.capture_id, name, { width: THUMB_WIDTH }), { priority: 'low' })
      }
    })
    .catch(() => {})
}

// Gentle background prefetch queue for visible catalog rows so opening any product's
// media modal feels instantaneous without saturating connections on initial render.
const bgQueue = []
const bgQueued = new Set()
let bgActive = 0
const BG_CONCURRENCY = 2

function scheduleIdle(fn) {
  if (typeof requestIdleCallback === 'function') requestIdleCallback(fn, { timeout: 600 })
  else setTimeout(fn, 80)
}

function drainBgQueue() {
  while (bgActive < BG_CONCURRENCY && bgQueue.length > 0) {
    const sku = bgQueue.shift()
    bgQueued.delete(sku)
    if (capturesCache.has(sku)) continue
    bgActive += 1
    prefetchProductMedia(sku, { frames: 2, thumbs: 4 }).finally(() => {
      bgActive -= 1
      if (bgQueue.length > 0) scheduleIdle(drainBgQueue)
    })
  }
}

export function prefetchCatalogRows(skus) {
  if (!framesSupported || !skus?.length) return
  let added = false
  for (const sku of skus) {
    if (!sku || capturesCache.has(sku) || capturesInFlight.has(sku) || bgQueued.has(sku)) continue
    bgQueued.add(sku)
    bgQueue.push(sku)
    added = true
  }
  if (added && bgActive < BG_CONCURRENCY) scheduleIdle(drainBgQueue)
}
// Low-latency kiosk scanner beep. Uses a single unlocked Web Audio AudioContext with a
// pre-decoded PCM AudioBuffer so scans fire immediately without HTMLAudioElement seek lag,
// hardware wake-up clipping, or Safari/iOS/Firefox autoplay rejections.

const BEEP_URL = `${import.meta.env?.BASE_URL ?? '/'}sounds/scanner-beep.wav`
// If awaiting resume/decode takes longer than this (e.g. autoplay was blocked until a much
// later unrelated click), drop the stale beep so phantom sounds never fire out of nowhere.
const MAX_STALE_MS = 450

let audioCtx = null
let rawBytes = null
let bytesPromise = null
let beepBuffer = null
let decodePromise = null
let iosPrimed = false
let fallbackPool = null
let fallbackIdx = 0

function getAudioContextCtor() {
  if (typeof window === 'undefined') return null
  return window.AudioContext ?? window.webkitAudioContext ?? null
}

function fetchBeepBytes() {
  if (rawBytes) return Promise.resolve(rawBytes)
  if (typeof fetch !== 'function') return Promise.resolve(null)
  if (!bytesPromise) {
    bytesPromise = fetch(BEEP_URL)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.arrayBuffer()
      })
      .then((buf) => {
        rawBytes = buf
        return buf
      })
      .catch(() => {
        bytesPromise = null
        return null
      })
  }
  return bytesPromise
}

function decodeAudio(ctx, arrayBuffer) {
  return new Promise((resolve, reject) => {
    try {
      const maybePromise = ctx.decodeAudioData(arrayBuffer, resolve, reject)
      if (maybePromise && typeof maybePromise.then === 'function') {
        maybePromise.then(resolve, reject)
      }
    } catch (err) {
      reject(err)
    }
  })
}

function ensureContext() {
  const Ctor = getAudioContextCtor()
  if (!Ctor) return null
  if (audioCtx && audioCtx.state !== 'closed') return audioCtx
  beepBuffer = null
  decodePromise = null
  iosPrimed = false
  try {
    audioCtx = new Ctor({ latencyHint: 'interactive' })
  } catch {
    audioCtx = new Ctor()
  }
  return audioCtx
}

function ensureBuffer(ctx) {
  if (beepBuffer) return Promise.resolve(beepBuffer)
  if (!decodePromise) {
    decodePromise = fetchBeepBytes()
      .then((bytes) => {
        if (!bytes || ctx.state === 'closed') return null
        return decodeAudio(ctx, bytes.slice(0))
      })
      .then((decoded) => {
        if (decoded) beepBuffer = decoded
        else decodePromise = null
        return decoded
      })
      .catch(() => {
        decodePromise = null
        return null
      })
  }
  return decodePromise
}

function triggerBuffer(ctx, buffer) {
  const src = ctx.createBufferSource()
  const gain = ctx.createGain()
  src.buffer = buffer
  gain.gain.value = 1
  src.connect(gain)
  gain.connect(ctx.destination)
  src.onended = () => {
    try {
      src.disconnect()
      gain.disconnect()
    } catch {
      // already disconnected
    }
  }
  src.start(0)
}

// Synthesized fallback (~2740 Hz, matching scanner-beep.wav) if the WAV asset failed to
// fetch or decode, so a scan never goes silent.
function triggerSynthBeep(ctx) {
  const now = ctx.currentTime
  const osc = ctx.createOscillator()
  const gain = ctx.createGain()
  osc.type = 'sine'
  osc.frequency.value = 2740
  gain.gain.setValueAtTime(0.0001, now)
  gain.gain.linearRampToValueAtTime(0.35, now + 0.004)
  gain.gain.setValueAtTime(0.35, now + 0.16)
  gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.21)
  osc.connect(gain)
  gain.connect(ctx.destination)
  osc.onended = () => {
    try {
      osc.disconnect()
      gain.disconnect()
    } catch {
      // already disconnected
    }
  }
  osc.start(now)
  osc.stop(now + 0.22)
}

function playFallbackElement() {
  if (typeof Audio === 'undefined') return
  if (!fallbackPool) {
    fallbackPool = Array.from({ length: 3 }, () => {
      const el = new Audio(BEEP_URL)
      el.preload = 'auto'
      return el
    })
  }
  const el = fallbackPool[fallbackIdx]
  fallbackIdx = (fallbackIdx + 1) % fallbackPool.length
  try {
    el.currentTime = 0
  } catch {
    // not seekable yet
  }
  el.play().catch(() => {})
}

// Prefetch WAV bytes without touching AudioContext (avoids autoplay console warnings on load).
export function preloadScannerBeep() {
  if (typeof window === 'undefined') return
  fetchBeepBytes()
}

// Call synchronously inside a user gesture (e.g. "Launch kiosk" or "Start camera") to
// unlock Web Audio across Safari, iOS, Firefox, and Chrome and pre-decode the WAV.
export function unlockScannerBeep() {
  const ctx = ensureContext()
  if (!ctx) {
    preloadScannerBeep()
    return
  }
  const needsPrime = !iosPrimed || ctx.state !== 'running'
  if (ctx.state !== 'running') {
    ctx.resume().catch(() => {})
  }
  if (needsPrime) {
    iosPrimed = true
    try {
      const silent = ctx.createBuffer(1, 1, 22050)
      const src = ctx.createBufferSource()
      src.buffer = silent
      src.connect(ctx.destination)
      src.onended = () => {
        try {
          src.disconnect()
        } catch {
          // already disconnected
        }
      }
      src.start(0)
    } catch {
      iosPrimed = false
    }
  }
  ensureBuffer(ctx)
}

// Keep audio unlocked while the kiosk is active (recovers from tab switches, sleep, or
// iOS interruptions, and catches any tap/keypress inside the kiosk). Returns cleanup.
export function keepScannerAudioReady() {
  if (typeof window === 'undefined') return () => {}
  preloadScannerBeep()
  const onGesture = () => {
    if (!audioCtx || audioCtx.state !== 'running' || !beepBuffer) {
      unlockScannerBeep()
    }
  }
  const onVisible = () => {
    if (document.visibilityState === 'visible' && audioCtx && audioCtx.state !== 'running') {
      audioCtx.resume().catch(() => {})
    }
  }
  const events = ['pointerdown', 'touchstart', 'keydown', 'click']
  for (const ev of events) {
    window.addEventListener(ev, onGesture, { capture: true, passive: true })
  }
  document.addEventListener('visibilitychange', onVisible)
  return () => {
    for (const ev of events) {
      window.removeEventListener(ev, onGesture, { capture: true })
    }
    document.removeEventListener('visibilitychange', onVisible)
  }
}

export function playScannerBeep() {
  const ctx = ensureContext()
  if (!ctx) {
    playFallbackElement()
    return
  }

  // Synchronous fast path: context running + PCM buffer already decoded (< 2 ms latency).
  if (ctx.state === 'running' && beepBuffer) {
    triggerBuffer(ctx, beepBuffer)
    return
  }

  // Slow path: first scan before decode finished, or OS suspended the AudioContext.
  const requestedAt = performance.now()
  const ready = ctx.state === 'running' ? Promise.resolve() : ctx.resume().catch(() => {})
  Promise.all([ready, ensureBuffer(ctx)]).then(([, buffer]) => {
    if (performance.now() - requestedAt > MAX_STALE_MS) return
    if (ctx.state !== 'running') return
    if (buffer) triggerBuffer(ctx, buffer)
    else triggerSynthBeep(ctx)
  })
}

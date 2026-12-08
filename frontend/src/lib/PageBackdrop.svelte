<script>
  import { onMount } from 'svelte'

  let canvas = $state()

  onMount(() => {
    const art = canvas
    if (!art) return
    const ctx = art.getContext('2d')
    if (!ctx) return

    const SEED = 2147
    const ZOOM = 0.72
    const FRAME_MS = 50

    const layers = [
      {
        shape: 'Rectangle',
        mode: 'Drift',
        role: 'a',
        fill: '#18462b',
        size: 15,
        gap: -1,
        range: 0,
        density: 91,
        x: 0,
        y: 0,
        aspect: 1,
        rounding: 0,
        speed: 1,
        phase: 201.47875199996494,
        scale: 74,
        cut: 42,
        visible: true,
        zone: 'Diagonal',
        salt: 0,
      },
      {
        shape: 'Rectangle',
        mode: 'Snakes',
        role: 'b',
        fill: '#8ba366',
        size: 6,
        gap: 1,
        range: 0,
        density: 100,
        x: 0,
        y: 0,
        aspect: 1,
        rounding: 0,
        speed: 1,
        phase: 201.47875199996494,
        scale: 155,
        cut: 66,
        visible: true,
        zone: 'Full canvas',
        salt: 101,
      },
      {
        shape: 'Dot',
        mode: 'Connected blobs',
        role: 'a',
        fill: '#18462b',
        size: 6,
        gap: 2,
        range: 32,
        density: 100,
        x: 0,
        y: 0,
        aspect: 1,
        rounding: 0,
        speed: 1,
        phase: 201.47875199996494,
        scale: 72,
        cut: 46,
        visible: true,
        zone: 'Lower island',
        salt: 202,
      },
      {
        shape: 'Triangle',
        mode: 'Fractal',
        role: 'a',
        fill: '#18462b',
        size: 24,
        gap: -4,
        range: 0,
        density: 69,
        x: 0,
        y: 0,
        aspect: 1,
        rounding: 0,
        speed: 1,
        phase: 201.47875199996494,
        scale: 120,
        cut: 46,
        visible: true,
        zone: 'Crosscurrent',
        salt: 303,
      },
      {
        shape: 'Dot',
        mode: 'Smooth noise',
        role: 'b',
        fill: '#8ba366',
        size: 19,
        gap: 2,
        range: 0,
        density: 45,
        x: 9,
        y: 8,
        aspect: 1,
        rounding: 0,
        speed: 1,
        phase: 201.47875199996494,
        scale: 105,
        cut: 57,
        visible: true,
        zone: 'Crosscurrent',
        salt: 404,
      },
    ]

    const cache = new WeakMap()
    const dirty = new WeakSet()
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let playing = !motion.matches && !document.hidden
    let frame = 0
    let lastPaint = 0
    let needsDraw = true
    let hasPainted = false

    const clamp = (v) => Math.max(0, Math.min(1, v))

    function hash(x, y, s) {
      let v = Math.imul(x, 374761393) + Math.imul(y, 668265263) + Math.imul(s, 144269)
      v = Math.imul(v ^ (v >>> 13), 1274126177)
      return ((v ^ (v >>> 16)) >>> 0) / 4294967296
    }

    function noise(x, y, s) {
      const i = Math.floor(x)
      const j = Math.floor(y)
      let u = x - i
      let v = y - j
      u = u * u * (3 - 2 * u)
      v = v * v * (3 - 2 * v)
      const a = hash(i, j, s)
      const b = hash(i + 1, j, s)
      const c = hash(i, j + 1, s)
      const d = hash(i + 1, j + 1, s)
      return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v
    }

    function field(l, x, y, s, i, j, viewH) {
      if (l.mode === 'Random') return hash(i, j, s + 19)
      const u = x / l.scale + l.phase
      const v = y / l.scale + l.phase * 0.41
      const n = noise(u, v, s)
      switch (l.mode) {
        case 'Smooth noise':
          return n
        case 'Fractal':
          return n * 0.62 + noise(u * 2, v * 2, s + 8) * 0.26 + noise(u * 4, v * 4, s + 12) * 0.12
        case 'Connected blobs':
          return clamp((n + 0.25 * noise(u * 2, v * 2, s + 3) - 0.41) * 2.3)
        case 'Snakes':
          return clamp(1 - Math.abs(n + 0.16 * noise(u * 2, v * 2, s + 9) - 0.56) * 6)
        case 'Drift':
          return clamp(0.55 + 0.33 * Math.sin(3 * v + u + 5 * n) + 0.35 * (n - 0.5))
        case 'Gradient':
          return clamp(1.18 - (1.55 * y) / viewH + 1.15 * (n - 0.5))
        default:
          return 0
      }
    }

    function inside(l, x, y, s, viewW, viewH) {
      if (l.zone === 'Full canvas') return true
      let u = x / viewW
      let v = y / viewH
      const wobble = 0.085 * (noise(u * 7, v * 7, s) - 0.5)
      u += wobble
      v += wobble
      switch (l.zone) {
        case 'Diagonal':
          return Math.abs(v - (0.19 + 0.65 * u + 0.1 * Math.sin(u * 8))) < 0.06 + 0.1 * Math.sin(u * 3) ** 2
        case 'Upper island':
          return ((u - 0.43) / 0.41) ** 2 + ((v - 0.2) / 0.22) ** 2 < 1
        case 'Lower island':
          return ((u - 0.51) / 0.39) ** 2 + ((v - 0.71) / 0.19) ** 2 < 1
        case 'Crosscurrent':
          return Math.abs(v - (0.64 - 0.28 * u + 0.11 * Math.sin(u * 9))) < 0.1
        case 'Orbit':
          return ((u - 0.51) / 0.42) ** 2 + ((v - 0.48) / 0.34) ** 2 < 1
        default:
          return true
      }
    }

    function zoneRowBounds(zone, viewH) {
      if (zone === 'Lower island') return [viewH * 0.45, viewH * 0.97]
      if (zone === 'Crosscurrent') return [viewH * 0.1, viewH * 0.9]
      return [0, viewH]
    }

    function mark(p, l, x, y, w, h) {
      const a = w / 2
      const b = h / 2
      switch (l.shape) {
        case 'Dot':
          p.moveTo(x + a, y)
          p.arc(x, y, a, 0, Math.PI * 2)
          break
        case 'Triangle':
          p.moveTo(x, y - b)
          p.lineTo(x + a, y + b)
          p.lineTo(x - a, y + b)
          p.closePath()
          break
        case 'Rectangle':
          if (l.rounding) p.roundRect(x - a, y - b, w, h, (Math.min(w, h) * l.rounding) / 200)
          else p.rect(x - a, y - b, w, h)
          break
      }
    }

    function renderLayer(l) {
      let c = cache.get(l)
      if (!c) {
        c = document.createElement('canvas')
        cache.set(l, c)
      }
      if (c.width !== art.width || c.height !== art.height) {
        c.width = art.width
        c.height = art.height
      }
      const g = c.getContext('2d')
      g.setTransform(1, 0, 0, 1, 0, 0)
      g.clearRect(0, 0, c.width, c.height)

      const viewW = c.width / ZOOM
      const viewH = c.height / ZOOM
      g.setTransform(ZOOM, 0, 0, ZOOM, 0, 0)
      g.globalCompositeOperation = 'source-over'
      if (!l.density) return c

      const s = SEED + l.salt
      const w = l.size * (l.shape === 'Rectangle' ? l.aspect : 1)
      const h = l.size
      const dx = Math.max(3, w + l.gap)
      const dy = Math.max(3, h + l.gap)
      g.fillStyle = l.fill
      g.lineJoin = 'round'

      const density = l.density / 100
      const cut = l.cut / 100
      const [yMin, yMax] = zoneRowBounds(l.zone, viewH)
      const jStart = Math.floor((yMin - h - l.y) / dy)
      const jEnd = Math.ceil((yMax + h - l.y) / dy)
      const iStart = Math.floor((-w - l.x) / dx)
      const iEnd = Math.ceil((viewW + w - l.x) / dx)

      const batches = []
      let path = new Path2D()
      let count = 0

      for (let j = jStart; j <= jEnd; j++) {
        const y = j * dy + l.y
        for (let i = iStart; i <= iEnd; i++) {
          const x = i * dx + l.x
          if (!inside(l, x, y, s, viewW, viewH)) continue
          if (hash(i, j, s + 1) >= density) continue
          const f = field(l, x, y, s, i, j, viewH)
          if (f < cut) continue
          const k = 1 - ((1 - f) * l.range) / 100
          if (h * k < 0.35) continue
          mark(path, l, x, y, w * k, h * k)
          if (++count % 400 === 0) {
            batches.push(path)
            path = new Path2D()
          }
        }
      }
      batches.push(path)
      for (const p of batches) g.fill(p)
      return c
    }

    function recolorCachedLayer(l) {
      const c = cache.get(l)
      if (!c || !c.width || !c.height) return false
      const g = c.getContext('2d')
      g.setTransform(1, 0, 0, 1, 0, 0)
      g.globalCompositeOperation = 'source-in'
      g.fillStyle = l.fill
      g.fillRect(0, 0, c.width, c.height)
      g.globalCompositeOperation = 'source-over'
      return true
    }

    function animated(l) {
      return l.visible && l.speed > 0 && l.density > 0 && (l.cut > 0 || l.range > 0)
    }

    function syncPalette(immediate = false) {
      const style = getComputedStyle(document.documentElement)
      const patA = style.getPropertyValue('--pat-a').trim() || '#18462b'
      const patB = style.getPropertyValue('--pat-b').trim() || '#8ba366'
      let changed = false

      for (const l of layers) {
        const nextFill = l.role === 'a' ? patA : patB
        if (l.fill !== nextFill) {
          l.fill = nextFill
          changed = true
          if (hasPainted && !dirty.has(l) && recolorCachedLayer(l)) {
            continue
          }
          dirty.add(l)
        }
      }

      if (!changed && !immediate) return
      if (immediate && art.width && art.height) {
        draw()
      } else {
        schedule()
      }
    }

    function draw() {
      if (!art.width || !art.height) return
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.clearRect(0, 0, art.width, art.height)
      for (const layer of layers) {
        if (!layer.visible) continue
        if (dirty.has(layer) || !cache.has(layer)) renderLayer(layer)
        dirty.delete(layer)
        ctx.drawImage(cache.get(layer), 0, 0)
      }
      hasPainted = true
      needsDraw = false
    }

    function tick(now) {
      frame = 0
      const moving = playing && layers.some(animated)
      if (needsDraw || (moving && now - lastPaint >= FRAME_MS)) {
        const dt = lastPaint ? Math.min((now - lastPaint) / 1000, 0.1) : 0
        if (moving) {
          for (const l of layers) {
            if (animated(l)) {
              l.phase += dt * l.speed * 0.32
              dirty.add(l)
            }
          }
        }
        draw()
        lastPaint = now
      }
      if (moving) frame = requestAnimationFrame(tick)
    }

    function schedule() {
      needsDraw = true
      if (!frame) frame = requestAnimationFrame(tick)
    }

    function fit() {
      const nextW = Math.max(1, Math.round(art.clientWidth))
      const nextH = Math.max(1, Math.round(art.clientHeight))
      if (art.width !== nextW || art.height !== nextH) {
        art.width = nextW
        art.height = nextH
        hasPainted = false
        for (const l of layers) dirty.add(l)
      }
      schedule()
    }

    const onMotion = () => {
      playing = !motion.matches && !document.hidden
      lastPaint = 0
      schedule()
    }
    const onVisibility = () => {
      playing = !motion.matches && !document.hidden
      lastPaint = 0
      if (playing) schedule()
    }
    const onThemeEvent = () => syncPalette(true)

    const ro = new ResizeObserver(fit)
    ro.observe(art)

    const mo = new MutationObserver(() => syncPalette(false))
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })

    motion.addEventListener('change', onMotion)
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('avc-theme-change', onThemeEvent)

    syncPalette(false)
    fit()

    return () => {
      if (frame) cancelAnimationFrame(frame)
      ro.disconnect()
      mo.disconnect()
      motion.removeEventListener('change', onMotion)
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('avc-theme-change', onThemeEvent)
    }
  })
</script>

<canvas bind:this={canvas} class="page-backdrop" aria-hidden="true"></canvas>

<style>
  .page-backdrop {
    position: fixed;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
    z-index: 0;
    opacity: var(--pat-opacity, 0.5);
  }
</style>

<script>
  import { app } from './state.svelte.js'
  let { text = 'AUTO', anchor = null } = $props()

  let canvas = $state()

  // Compact geometric dot-matrix glyphs designed for big size-28 dots
  const FONT = {
    A: ['0110', '1001', '1001', '1111', '1001', '1001'],
    B: ['1110', '1001', '1110', '1001', '1001', '1110'],
    C: ['0110', '1001', '1000', '1000', '1001', '0110'],
    D: ['1110', '1001', '1001', '1001', '1001', '1110'],
    E: ['1111', '1000', '1110', '1000', '1000', '1111'],
    F: ['1111', '1000', '1110', '1000', '1000', '1000'],
    G: ['0110', '1000', '1011', '1001', '1001', '0110'],
    H: ['1001', '1001', '1111', '1001', '1001', '1001'],
    I: ['111', '010', '010', '010', '010', '111'],
    J: ['0011', '0001', '0001', '1001', '1001', '0110'],
    K: ['1001', '1010', '1100', '1010', '1001', '1001'],
    L: ['1000', '1000', '1000', '1000', '1000', '1111'],
    M: ['10001', '11011', '10101', '10001', '10001', '10001'],
    N: ['1001', '1101', '1011', '1001', '1001', '1001'],
    O: ['0110', '1001', '1001', '1001', '1001', '0110'],
    P: ['1110', '1001', '1110', '1000', '1000', '1000'],
    Q: ['0110', '1001', '1001', '1011', '1001', '0111'],
    R: ['1110', '1001', '1110', '1010', '1001', '1001'],
    S: ['0111', '1000', '0110', '0001', '0001', '1110'],
    T: ['11111', '00100', '00100', '00100', '00100', '00100'],
    U: ['1001', '1001', '1001', '1001', '1001', '0110'],
    V: ['1001', '1001', '1001', '1001', '0110', '0110'],
    W: ['10001', '10001', '10001', '10101', '11011', '10001'],
    X: ['1001', '1001', '0110', '0110', '1001', '1001'],
    Y: ['10001', '10001', '01010', '00100', '00100', '00100'],
    Z: ['1111', '0001', '0010', '0100', '1000', '1111'],
    0: ['0110', '1001', '1011', '1101', '1001', '0110'],
    1: ['010', '110', '010', '010', '010', '111'],
    2: ['0110', '1001', '0010', '0100', '1000', '1111'],
    3: ['1110', '0001', '0110', '0001', '0001', '1110'],
    4: ['1001', '1001', '1111', '0001', '0001', '0001'],
    5: ['1111', '1000', '1110', '0001', '0001', '1110'],
    6: ['0110', '1000', '1110', '1001', '1001', '0110'],
    7: ['1111', '0001', '0010', '0100', '0100', '0100'],
    8: ['0110', '1001', '0110', '1001', '1001', '0110'],
    9: ['0110', '1001', '0111', '0001', '0001', '0110'],
    ' ': ['00', '00', '00', '00', '00', '00'],
  }

  function buildWordDots(rawText, W, centerY, visibleW = W, visibleH = 768) {
    const lines = String(rawText || '')
      .toUpperCase()
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
    if (!lines.length) return { points: [], size: 32, bounds: null }

    const glyphRows = 6
    const letterGapCols = 1.45
    const lineGapRows = 1.8

    const lineSpecs = lines.map((line) => {
      const chars = Array.from(line)
      const glyphs = chars.map((ch) => FONT[ch] || FONT[' '])
      let colSpan = 0
      const offsets = glyphs.map((glyph, idx) => {
        const start = colSpan
        colSpan += glyph[0].length + (idx < glyphs.length - 1 ? letterGapCols : 0)
        return start
      })
      return { glyphs, offsets, colSpan }
    })

    const maxCols = Math.max(...lineSpecs.map((s) => s.colSpan), 1)
    const totalRows = lines.length * glyphRows + (lines.length - 1) * lineGapRows

    // Fill the unobstructed hero art window generously with clean breathing room
    const maxW = visibleW * 0.8
    const maxH = visibleH * 0.72
    const pitch = Math.min(52, maxW / Math.max(1, maxCols), maxH / Math.max(1, totalRows))
    const size = Math.min(44, pitch * 0.86)
    const totalH = (totalRows - 1) * pitch
    const startY = centerY - totalH / 2

    const points = []
    lineSpecs.forEach(({ glyphs, offsets, colSpan }, lineIdx) => {
      const lineW = (colSpan - 1) * pitch
      const startX = W / 2 - lineW / 2
      const rowOffset = lineIdx * (glyphRows + lineGapRows)
      glyphs.forEach((glyph, gIdx) => {
        const baseCol = offsets[gIdx]
        const width = glyph[0].length
        for (let r = 0; r < glyphRows; r++) {
          for (let c = 0; c < width; c++) {
            if (glyph[r][c] !== '1') continue
            points.push({
              i: Math.round(baseCol + c),
              j: rowOffset + r,
              x: startX + (baseCol + c) * pitch,
              y: startY + (rowOffset + r) * pitch,
            })
          }
        }
      })
    })

    return { points, size }
  }

  $effect(() => {
    const art = canvas
    const currentText = text
    const currentAnchor = anchor
    app.theme // re-read theme tokens whenever the active theme changes
    if (!art) return
    const ctx = art.getContext('2d')
    if (!ctx) return

    const css = getComputedStyle(document.documentElement)
    const token = (name, fallback) => css.getPropertyValue(name).trim() || fallback

    const bgColor = token('--hero-bg', '#171717')
    const bitsColor = token('--hero-bits', '#6a7065')
    const barsColor = token('--hero-bars', '#cdd1ca')
    const dotsColor = token('--hero-dots', '#d4402b')

    const W = 1024
    const H = 768
    let wordLayout = buildWordDots(currentText, W, H * 0.5)

    const state = {
      W,
      H,
      background: bgColor,
      seed: 134930,
      playing: true,
      layers: [
        {
          shape: 'Binary',
          mode: 'Drift',
          fill: bitsColor,
          stroke: bitsColor,
          width: 0,
          union: false,
          hollow: false,
          size: 12,
          gap: 3,
          range: 30,
          density: 100,
          x: 5,
          y: 5,
          aspect: 1,
          speed: 1.59,
          phase: 15.842424192000175,
          scale: 259,
          cut: 57,
          visible: true,
          chars: '/\\|',
          zone: 'Full canvas',
          name: 'Drifting bits',
          salt: 600046,
          image: null,
        },
        {
          shape: 'Rectangle',
          mode: 'Drift',
          fill: barsColor,
          stroke: barsColor,
          width: 0,
          union: false,
          hollow: false,
          size: 22,
          gap: 9,
          range: 0,
          density: 72,
          x: 6,
          y: 9,
          aspect: 0.29,
          speed: 1.16,
          phase: 11.557995007999946,
          scale: 243,
          cut: 49,
          visible: true,
          chars: '#+=-.',
          zone: 'Full canvas',
          name: 'Drifting bars',
          salt: 633866,
          image: null,
        },
        {
          shape: 'Dot',
          mode: 'Fractal',
          fill: dotsColor,
          stroke: dotsColor,
          width: 0,
          union: false,
          hollow: false,
          size: wordLayout.size,
          gap: 16,
          range: 34,
          density: 100,
          x: 5,
          y: 18,
          aspect: 1,
          speed: 1.35,
          phase: 7.9710310400001045,
          scale: 34,
          cut: 16,
          visible: true,
          chars: '#+=-.',
          zone: 'Word',
          name: 'Fractal dots',
          salt: 520577,
          image: null,
        },
      ],
    }

    const { background, seed } = state
    const images = new WeakMap()
    const cache = new WeakMap()
    const dirty = new WeakSet()

    const clamp = (v) => Math.max(0, Math.min(1, v))

    function restoreLayers(saved) {
      return saved.map(({ image, ...l }) => {
        if (image) {
          images.set(l, {
            w: image.w,
            h: image.h,
            data: Uint8Array.from(atob(image.data), (c) => c.charCodeAt(0)),
          })
        }
        return l
      })
    }

    const layers = restoreLayers(state.layers)
    const motion = matchMedia('(prefers-reduced-motion: reduce)')
    let playing = state.playing && !motion.matches
    let frame = 0
    let lastPaint = 0
    let needsDraw = true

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

    function field(l, x, y, s, i, j) {
      const u = x / l.scale + l.phase
      const v = y / l.scale + l.phase * 0.41
      const n = noise(u, v, s)
      switch (l.mode) {
        case 'Random':
          return hash(i, j, s + 19)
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
          return clamp(1.18 - (1.55 * y) / H + 1.15 * (n - 0.5))
        case 'Image': {
          const im = images.get(l)
          if (!im) return 0
          return (
            im.data[
              Math.min(im.h - 1, Math.max(0, Math.floor((y / H) * im.h))) * im.w +
                Math.min(im.w - 1, Math.max(0, Math.floor((x / W) * im.w)))
            ] / 255
          )
        }
      }
    }

    function inside(l, x, y, s) {
      if (l.zone === 'Full canvas') return true
      let u = x / W
      let v = y / H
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
      }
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
          p.rect(x - a, y - b, w, h)
          break
        case 'Rounded square':
          p.roundRect(x - a, y - b, w, h, w * 0.28)
          break
        case 'Rounded star':
          p.moveTo(x - a * 0.12, y - b * 0.9)
          p.quadraticCurveTo(x, y - b * 1.09, x + a * 0.12, y - b * 0.9)
          p.quadraticCurveTo(x + a * 0.19, y - b * 0.2, x + a * 0.9, y - b * 0.12)
          p.quadraticCurveTo(x + a * 1.09, y, x + a * 0.9, y + b * 0.12)
          p.quadraticCurveTo(x + a * 0.2, y + b * 0.19, x + a * 0.12, y + b * 0.9)
          p.quadraticCurveTo(x, y + b * 1.09, x - a * 0.12, y + b * 0.9)
          p.quadraticCurveTo(x - a * 0.19, y + b * 0.2, x - a * 0.9, y + b * 0.12)
          p.quadraticCurveTo(x - a * 1.09, y, x - a * 0.9, y - b * 0.12)
          p.quadraticCurveTo(x - a * 0.2, y - b * 0.19, x - a * 0.12, y - b * 0.9)
          p.closePath()
          break
      }
    }

    function renderLayer(l, target) {
      let c = target || cache.get(l)
      if (!c) {
        c = document.createElement('canvas')
        cache.set(l, c)
      }
      if (!target && (c.width !== art.width || c.height !== art.height)) {
        c.width = art.width
        c.height = art.height
      }
      const g = c.getContext('2d')
      g.setTransform(1, 0, 0, 1, 0, 0)
      g.clearRect(0, 0, c.width, c.height)
      const zoom = Math.max(c.width / W, c.height / H)
      g.setTransform(zoom, 0, 0, zoom, (c.width - W * zoom) / 2, (c.height - H * zoom) / 2)
      g.globalCompositeOperation = 'source-over'
      if (!l.density || (l.mode === 'Image' && !images.has(l))) return c

      const s = seed + l.salt

      if (l.zone === 'Word') {
        const bright = new Path2D()
        const dim = new Path2D()
        const faint = new Path2D()
        for (const pt of wordLayout.points) {
          const f = field(l, pt.x, pt.y, s, pt.i, pt.j)
          // Subtle futuristic LED-matrix flicker: dots gently pulse/dim while keeping AUTO crisp and legible
          const flick = hash(pt.i, pt.j, s + Math.floor(l.phase * 7))
          const isStatic = !playing
          const k = isStatic ? 0.95 : 1 - ((1 - f) * l.range) / 100
          const d = wordLayout.size * k
          if (d < 0.35) continue
          if (isStatic || (f > 0.36 && flick > 0.12)) {
            mark(bright, l, pt.x, pt.y, d, d)
          } else if (f > 0.22 || flick > 0.05) {
            mark(dim, l, pt.x, pt.y, d * 0.94, d * 0.94)
          } else {
            mark(faint, l, pt.x, pt.y, d * 0.85, d * 0.85)
          }
        }
        g.fillStyle = l.fill
        g.globalAlpha = 1
        g.fill(bright)
        g.globalAlpha = 0.45
        g.fill(dim)
        g.globalAlpha = 0.16
        g.fill(faint)
        g.globalAlpha = 1
        return c
      }

      const w = l.size * (l.shape === 'Rectangle' || l.shape === 'ASCII' ? l.aspect : 1)
      const h = l.size
      const dx = Math.max(3, w + l.gap)
      const dy = Math.max(3, h + l.gap)

      g.lineWidth = l.width || 1
      g.strokeStyle = l.stroke
      g.fillStyle = l.fill
      g.lineJoin = 'round'
      g.textAlign = 'center'
      g.textBaseline = 'middle'

      const glyph = l.shape === 'Binary' || l.shape === 'ASCII'
      const chars = Array.from(l.shape === 'Binary' ? '01' : l.chars || '@')
      const batches = []
      const texts = []
      let path = new Path2D()
      let count = 0

      function paint(p) {
        if (l.width) g.stroke(p)
        if (!l.hollow) g.fill(p)
      }

      for (let j = Math.floor((-h - l.y) / dy); j <= (H + h - l.y) / dy; j++) {
        const y = j * dy + l.y
        for (let i = Math.floor((-w - l.x) / dx); i <= (W + w - l.x) / dx; i++) {
          const x = i * dx + l.x
          if (!inside(l, x, y, s) || hash(i, j, s + 1) >= l.density / 100) continue
          const f = field(l, x, y, s, i, j)
          if (f < l.cut / 100) continue
          const k = 1 - ((1 - f) * l.range) / 100
          if (h * k < 0.35) continue
          if (glyph) {
            texts.push([chars[Math.floor(hash(i, j, s + 34) * chars.length)], x, y, Math.max(1, Math.round(h * k)), w * k])
            continue
          }
          mark(path, l, x, y, w * k, h * k)
          if (l.width && !l.union) {
            paint(path)
            path = new Path2D()
          } else if (++count % 400 === 0) {
            batches.push(path)
            path = new Path2D()
          }
        }
      }
      batches.push(path)

      function pass(op) {
        for (const p of batches) g[op](p)
        let last = 0
        for (const [ch, x, y, chH, chW] of texts) {
          if (chH !== last) {
            g.font = 'bold ' + chH + 'px monospace'
            last = chH
          }
          g[op + 'Text'](ch, x, y, chW)
        }
      }

      if (glyph && !l.union) {
        let last = 0
        for (const [ch, x, y, chH, chW] of texts) {
          if (chH !== last) {
            g.font = 'bold ' + chH + 'px monospace'
            last = chH
          }
          if (l.width) g.strokeText(ch, x, y, chW)
          if (!l.hollow) g.fillText(ch, x, y, chW)
        }
      } else if (l.union && l.width) {
        pass('stroke')
        if (l.hollow) g.globalCompositeOperation = 'destination-out'
        pass('fill')
      } else if (!l.hollow) {
        pass('fill')
      }
      return c
    }

    function animated(l) {
      return (
        l.visible &&
        l.speed > 0 &&
        l.density > 0 &&
        (l.cut > 0 || l.range > 0) &&
        l.mode !== 'Random' &&
        l.mode !== 'Image'
      )
    }

    function draw() {
      if (!art.width || !art.height) return
      ctx.fillStyle = background
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.fillRect(0, 0, art.width, art.height)
      for (const layer of layers) {
        if (!layer.visible) continue
        if (dirty.has(layer) || !cache.has(layer)) renderLayer(layer)
        dirty.delete(layer)
        ctx.drawImage(cache.get(layer), 0, 0)
      }
      needsDraw = false
    }

    function tick(now) {
      frame = 0
      const moving = playing && layers.some(animated)
      if (needsDraw || (moving && now - lastPaint >= 32)) {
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

    function schedule(l) {
      if (l) dirty.add(l)
      needsDraw = true
      if (!frame) frame = requestAnimationFrame(tick)
    }

    function fit() {
      const dpr = Math.min(devicePixelRatio || 1, 2)
      art.width = Math.max(1, Math.round(art.clientWidth * dpr))
      art.height = Math.max(1, Math.round(art.clientHeight * dpr))
      const zoom = Math.max(art.width / W, art.height / H)
      const visibleW = art.width / zoom
      const visibleH = art.height / zoom
      let targetCenterY = H * 0.5
      let targetW = visibleW
      let targetH = visibleH
      if (currentAnchor && art.clientWidth > 0 && art.clientHeight > 0) {
        const artRect = art.getBoundingClientRect()
        const winRect = currentAnchor.getBoundingClientRect()
        if (winRect.width > 0 && winRect.height > 0) {
          const relCenterY = (winRect.top + winRect.height / 2 - artRect.top) * dpr
          const offsetY = (art.height - H * zoom) / 2
          targetCenterY = (relCenterY - offsetY) / zoom
          targetW = (winRect.width * dpr) / zoom
          targetH = (winRect.height * dpr) / zoom
        }
      }
      wordLayout = buildWordDots(currentText, W, targetCenterY, targetW, targetH)
      layers.forEach((l) => {
        if (l.zone === 'Word') l.size = wordLayout.size
        dirty.add(l)
      })
      schedule()
    }

    const onMotion = () => {
      playing = state.playing && !motion.matches
      lastPaint = 0
      schedule()
    }

    const ro = new ResizeObserver(fit)
    ro.observe(art)
    if (currentAnchor) ro.observe(currentAnchor)
    motion.addEventListener('change', onMotion)
    fit()

    return () => {
      if (frame) cancelAnimationFrame(frame)
      ro.disconnect()
      motion.removeEventListener('change', onMotion)
    }
  })
</script>

<canvas bind:this={canvas} class="dot-pattern" aria-hidden="true"></canvas>

<style>
  .dot-pattern {
    position: absolute;
    inset: 0;
    display: block;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }
</style>

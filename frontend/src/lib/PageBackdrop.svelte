<script>
  const INITIAL_PHASE = 201.47875199996494

  let canvas = $state()
  let force2d = $state(false)
  let sharedPhase = INITIAL_PHASE

  $effect(() => {
    const art = canvas
    const use2dOnly = force2d
    if (!art) return

    const SEED = 2147
    const ZOOM = 0.72

    const layers = [
      {
        shape: 'Rectangle',
        shapeCode: 0,
        mode: 'Drift',
        role: 'a',
        fill: '#18462b',
        rgb: [0x18 / 255, 0x46 / 255, 0x2b / 255],
        size: 15,
        gap: -1,
        range: 0,
        density: 91,
        x: 0,
        y: 0,
        speed: 1,
        scale: 74,
        cut: 42,
        zone: 'Diagonal',
        salt: 0,
      },
      {
        shape: 'Rectangle',
        shapeCode: 0,
        mode: 'Snakes',
        role: 'b',
        fill: '#8ba366',
        rgb: [0x8b / 255, 0xa3 / 255, 0x66 / 255],
        size: 6,
        gap: 1,
        range: 0,
        density: 100,
        x: 0,
        y: 0,
        speed: 1,
        scale: 155,
        cut: 66,
        zone: 'Full canvas',
        salt: 101,
      },
      {
        shape: 'Dot',
        shapeCode: 1,
        mode: 'Connected blobs',
        role: 'a',
        fill: '#18462b',
        rgb: [0x18 / 255, 0x46 / 255, 0x2b / 255],
        size: 6,
        gap: 2,
        range: 32,
        density: 100,
        x: 0,
        y: 0,
        speed: 1,
        scale: 72,
        cut: 46,
        zone: 'Lower island',
        salt: 202,
      },
      {
        shape: 'Triangle',
        shapeCode: 2,
        mode: 'Fractal',
        role: 'a',
        fill: '#18462b',
        rgb: [0x18 / 255, 0x46 / 255, 0x2b / 255],
        size: 24,
        gap: -4,
        range: 0,
        density: 69,
        x: 0,
        y: 0,
        speed: 1,
        scale: 120,
        cut: 46,
        zone: 'Crosscurrent',
        salt: 303,
      },
      {
        shape: 'Dot',
        shapeCode: 1,
        mode: 'Smooth noise',
        role: 'b',
        fill: '#8ba366',
        rgb: [0x8b / 255, 0xa3 / 255, 0x66 / 255],
        size: 19,
        gap: 2,
        range: 0,
        density: 45,
        x: 9,
        y: 8,
        speed: 1,
        scale: 105,
        cut: 57,
        zone: 'Crosscurrent',
        salt: 404,
      },
    ]

    function parseColorToRgb(value, fallback) {
      const s = value.trim()
      if (s.startsWith('#')) {
        const hex = s.slice(1)
        if (hex.length === 3) {
          return [
            parseInt(hex[0] + hex[0], 16) / 255,
            parseInt(hex[1] + hex[1], 16) / 255,
            parseInt(hex[2] + hex[2], 16) / 255,
          ]
        }
        if (hex.length >= 6) {
          return [
            parseInt(hex.slice(0, 2), 16) / 255,
            parseInt(hex.slice(2, 4), 16) / 255,
            parseInt(hex.slice(4, 6), 16) / 255,
          ]
        }
      }
      const m = s.match(/rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)/i)
      if (m) return [+m[1] / 255, +m[2] / 255, +m[3] / 255]
      return fallback
    }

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
        case 'Lower island':
          return ((u - 0.51) / 0.39) ** 2 + ((v - 0.71) / 0.19) ** 2 < 1
        case 'Crosscurrent':
          return Math.abs(v - (0.64 - 0.28 * u + 0.11 * Math.sin(u * 9))) < 0.1
        default:
          return true
      }
    }

    function zoneRowBounds(zone, viewH) {
      if (zone === 'Lower island') return [viewH * 0.45, viewH * 0.97]
      if (zone === 'Crosscurrent') return [viewH * 0.1, viewH * 0.9]
      return [0, viewH]
    }

    function fillNoiseGrid(slot, uMin, uMax, vMin, vMax, s) {
      const i0 = Math.floor(uMin)
      const i1 = Math.floor(uMax) + 1
      const j0 = Math.floor(vMin)
      const j1 = Math.floor(vMax) + 1
      const w = i1 - i0 + 1
      const h = j1 - j0 + 1
      const need = w * h
      if (slot.grid.length < need) slot.grid = new Float64Array(need)
      const grid = slot.grid
      for (let jj = 0; jj < h; jj++) {
        const gy = j0 + jj
        const off = jj * w
        for (let ii = 0; ii < w; ii++) {
          grid[off + ii] = hash(i0 + ii, gy, s)
        }
      }
      slot.i0 = i0
      slot.j0 = j0
      slot.w = w
      return slot
    }

    function sampleGrid(slot, u, v) {
      const i = Math.floor(u)
      const j = Math.floor(v)
      let fu = u - i
      let fv = v - j
      fu = fu * fu * (3 - 2 * fu)
      fv = fv * fv * (3 - 2 * fv)
      const w = slot.w
      const idx = (j - slot.j0) * w + (i - slot.i0)
      const gr = slot.grid
      const a = gr[idx]
      const b = gr[idx + 1]
      const c = gr[idx + w]
      const d = gr[idx + w + 1]
      return (a + (b - a) * fu) * (1 - fv) + (c + (d - c) * fu) * fv
    }

    // Reusable noise-grid slots (zero per-frame allocations)
    const gridSlot1 = { i0: 0, j0: 0, w: 0, grid: new Float64Array(0) }
    const gridSlot2 = { i0: 0, j0: 0, w: 0, grid: new Float64Array(0) }
    const gridSlot3 = { i0: 0, j0: 0, w: 0, grid: new Float64Array(0) }

    // Precomputed static zone & density geometry per viewport size
    let preLayers = []
    let instanceBuf = new Float32Array(0)
    const layerRanges = layers.map((l) => ({ start: 0, count: 0, layer: l }))
    let totalInstances = 0
    let computedPhase = NaN
    let viewW = 1
    let viewH = 1

    function rebuildGeometry(width, height) {
      viewW = width / ZOOM
      viewH = height / ZOOM

      preLayers = layers.map((l) => {
        const s = SEED + l.salt
        const w = l.size
        const h = l.size
        const dx = Math.max(3, w + l.gap)
        const dy = Math.max(3, h + l.gap)
        const density = l.density / 100
        const [yMin, yMax] = zoneRowBounds(l.zone, viewH)
        const jStart = Math.floor((yMin - h - l.y) / dy)
        const jEnd = Math.ceil((yMax + h - l.y) / dy)
        const iStart = Math.floor((-w - l.x) / dx)
        const iEnd = Math.ceil((viewW + w - l.x) / dx)
        const nCols = Math.max(0, iEnd - iStart + 1)
        const nRows = Math.max(0, jEnd - jStart + 1)

        let xs = null
        let ys = null
        let us = null
        let vs = null
        if (l.mode !== 'Snakes') {
          const tx = []
          const ty = []
          const tu = []
          const tv = []
          for (let j = jStart; j <= jEnd; j++) {
            const y = j * dy + l.y
            for (let i = iStart; i <= iEnd; i++) {
              const x = i * dx + l.x
              if (!inside(l, x, y, s, viewW, viewH)) continue
              if (hash(i, j, s + 1) >= density) continue
              tx.push(x)
              ty.push(y)
              tu.push(x / l.scale)
              tv.push(y / l.scale)
            }
          }
          xs = new Float64Array(tx)
          ys = new Float64Array(ty)
          us = new Float64Array(tu)
          vs = new Float64Array(tv)
        }

        const maxW1 = Math.ceil((viewW + 2 * w) / l.scale) + 8
        const maxW2 = maxW1 * 2 + 8

        return {
          l,
          s,
          dx,
          dy,
          iStart,
          jStart,
          nCols,
          nRows,
          xs,
          ys,
          us,
          vs,
          uMin: (iStart * dx + l.x) / l.scale,
          uMax: (iEnd * dx + l.x) / l.scale,
          vMin: (jStart * dy + l.y) / l.scale,
          vMax: (jEnd * dy + l.y) / l.scale,
          colG1: l.mode === 'Snakes' ? new Int32Array(nCols) : null,
          colU1: l.mode === 'Snakes' ? new Float64Array(nCols) : null,
          colG2: l.mode === 'Snakes' ? new Int32Array(nCols) : null,
          colU2: l.mode === 'Snakes' ? new Float64Array(nCols) : null,
          colX:
            l.mode === 'Snakes'
              ? Float64Array.from({ length: nCols }, (_, ci) => (iStart + ci) * dx + l.x)
              : null,
          rowBase1: l.mode === 'Snakes' ? new Float64Array(maxW1) : null,
          rowDiff1: l.mode === 'Snakes' ? new Float64Array(maxW1) : null,
          rowBase2: l.mode === 'Snakes' ? new Float64Array(maxW2) : null,
          rowDiff2: l.mode === 'Snakes' ? new Float64Array(maxW2) : null,
        }
      })

      const maxShapes = preLayers.reduce(
        (sum, p) => sum + (p.l.mode === 'Snakes' ? p.nCols * p.nRows : p.xs.length),
        0,
      )
      if (instanceBuf.length < maxShapes * 4) {
        instanceBuf = new Float32Array(maxShapes * 4)
      }
      computedPhase = NaN
    }

    function computeInstances(ph) {
      if (computedPhase === ph) return
      const phV = ph * 0.41
      const buf = instanceBuf
      let ptr = 0

      for (let li = 0; li < preLayers.length; li++) {
        const p = preLayers[li]
        const l = p.l
        const start = ptr
        const half = l.size * 0.5
        const g1 = fillNoiseGrid(gridSlot1, p.uMin + ph, p.uMax + ph, p.vMin + phV, p.vMax + phV, p.s)

        if (l.mode === 'Drift') {
          const xs = p.xs
          const ys = p.ys
          const us = p.us
          const vs = p.vs
          const len = us.length
          const cut = l.cut / 100
          for (let k = 0; k < len; k++) {
            const u = us[k] + ph
            const v = vs[k] + phV
            const n = sampleGrid(g1, u, v)
            if (0.55 + 0.33 * Math.sin(3 * v + u + 5 * n) + 0.35 * (n - 0.5) >= cut) {
              const o = ptr++ * 4
              buf[o] = xs[k]
              buf[o + 1] = ys[k]
              buf[o + 2] = half
              buf[o + 3] = 0
            }
          }
        } else if (l.mode === 'Snakes') {
          const g2 = fillNoiseGrid(
            gridSlot2,
            (p.uMin + ph) * 2,
            (p.uMax + ph) * 2,
            (p.vMin + phV) * 2,
            (p.vMax + phV) * 2,
            p.s + 9,
          )
          const invS = 1 / l.scale
          const { colG1, colU1, colG2, colU2, colX, rowBase1, rowDiff1, rowBase2, rowDiff2 } = p
          const nCols = p.nCols
          const nRows = p.nRows

          for (let ci = 0; ci < nCols; ci++) {
            const u = colX[ci] * invS + ph
            const gi = Math.floor(u)
            let fu = u - gi
            fu = fu * fu * (3 - 2 * fu)
            colG1[ci] = gi - g1.i0
            colU1[ci] = fu

            const u2 = u * 2
            const gi2 = Math.floor(u2)
            let fu2 = u2 - gi2
            fu2 = fu2 * fu2 * (3 - 2 * fu2)
            colG2[ci] = gi2 - g2.i0
            colU2[ci] = fu2
          }

          const thresh = (1 - l.cut / 100) / 6
          const nLo = 0.56 - 0.16 - thresh
          const nHi = 0.56 + thresh
          const w1 = g1.w
          const gr1 = g1.grid
          const w2 = g2.w
          const gr2 = g2.grid

          for (let ri = 0; ri < nRows; ri++) {
            const y = (p.jStart + ri) * p.dy + l.y
            const v = y * invS + phV
            const gj = Math.floor(v)
            let fv = v - gj
            fv = fv * fv * (3 - 2 * fv)
            const off1 = (gj - g1.j0) * w1
            for (let k = 0; k < w1 - 1; k++) {
              const A = gr1[off1 + k] + (gr1[off1 + w1 + k] - gr1[off1 + k]) * fv
              const B = gr1[off1 + k + 1] + (gr1[off1 + w1 + k + 1] - gr1[off1 + k + 1]) * fv
              rowBase1[k] = A
              rowDiff1[k] = B - A
            }

            const v2 = v * 2
            const gj2 = Math.floor(v2)
            let fv2 = v2 - gj2
            fv2 = fv2 * fv2 * (3 - 2 * fv2)
            const off2 = (gj2 - g2.j0) * w2
            for (let k = 0; k < w2 - 1; k++) {
              const A = gr2[off2 + k] + (gr2[off2 + w2 + k] - gr2[off2 + k]) * fv2
              const B = gr2[off2 + k + 1] + (gr2[off2 + w2 + k + 1] - gr2[off2 + k + 1]) * fv2
              rowBase2[k] = A
              rowDiff2[k] = B - A
            }

            for (let ci = 0; ci < nCols; ci++) {
              const k1 = colG1[ci]
              const n = rowBase1[k1] + rowDiff1[k1] * colU1[ci]
              if (n < nLo || n > nHi) continue
              const k2 = colG2[ci]
              const n2 = rowBase2[k2] + rowDiff2[k2] * colU2[ci]
              const d = n + 0.16 * n2 - 0.56
              if (d >= -thresh && d <= thresh) {
                const o = ptr++ * 4
                buf[o] = colX[ci]
                buf[o + 1] = y
                buf[o + 2] = half
                buf[o + 3] = 0
              }
            }
          }
        } else if (l.mode === 'Connected blobs') {
          const g2 = fillNoiseGrid(
            gridSlot2,
            (p.uMin + ph) * 2,
            (p.uMax + ph) * 2,
            (p.vMin + phV) * 2,
            (p.vMax + phV) * 2,
            p.s + 3,
          )
          const xs = p.xs
          const ys = p.ys
          const us = p.us
          const vs = p.vs
          const len = us.length
          const cut = l.cut / 100
          const minRaw = 0.41 + cut / 2.3
          const nMin = minRaw - 0.25
          const rangeFrac = l.range / 100
          for (let k = 0; k < len; k++) {
            const u = us[k] + ph
            const v = vs[k] + phV
            const n = sampleGrid(g1, u, v)
            if (n < nMin) continue
            const n2 = sampleGrid(g2, u * 2, v * 2)
            const raw = n + 0.25 * n2
            if (raw < minRaw) continue
            const f = Math.min(1, (raw - 0.41) * 2.3)
            const r = half * (1 - (1 - f) * rangeFrac)
            if (r * 2 < 0.35) continue
            const o = ptr++ * 4
            buf[o] = xs[k]
            buf[o + 1] = ys[k]
            buf[o + 2] = r
            buf[o + 3] = 1
          }
        } else if (l.mode === 'Fractal') {
          const g2 = fillNoiseGrid(
            gridSlot2,
            (p.uMin + ph) * 2,
            (p.uMax + ph) * 2,
            (p.vMin + phV) * 2,
            (p.vMax + phV) * 2,
            p.s + 8,
          )
          const g3 = fillNoiseGrid(
            gridSlot3,
            (p.uMin + ph) * 4,
            (p.uMax + ph) * 4,
            (p.vMin + phV) * 4,
            (p.vMax + phV) * 4,
            p.s + 12,
          )
          const xs = p.xs
          const ys = p.ys
          const us = p.us
          const vs = p.vs
          const len = us.length
          const cut = l.cut / 100
          for (let k = 0; k < len; k++) {
            const u = us[k] + ph
            const v = vs[k] + phV
            const n = sampleGrid(g1, u, v)
            if (n * 0.62 + 0.38 < cut) continue
            const n2 = sampleGrid(g2, u * 2, v * 2)
            if (n * 0.62 + n2 * 0.26 + 0.12 < cut) continue
            const n3 = sampleGrid(g3, u * 4, v * 4)
            if (n * 0.62 + n2 * 0.26 + n3 * 0.12 >= cut) {
              const o = ptr++ * 4
              buf[o] = xs[k]
              buf[o + 1] = ys[k]
              buf[o + 2] = half
              buf[o + 3] = 2
            }
          }
        } else if (l.mode === 'Smooth noise') {
          const xs = p.xs
          const ys = p.ys
          const us = p.us
          const vs = p.vs
          const len = us.length
          const cut = l.cut / 100
          for (let k = 0; k < len; k++) {
            if (sampleGrid(g1, us[k] + ph, vs[k] + phV) >= cut) {
              const o = ptr++ * 4
              buf[o] = xs[k]
              buf[o + 1] = ys[k]
              buf[o + 2] = half
              buf[o + 3] = 1
            }
          }
        }

        layerRanges[li].start = start
        layerRanges[li].count = ptr - start
      }

      totalInstances = ptr
      computedPhase = ph
    }

    // Prefer hardware-accelerated WebGL2 instanced rendering; fall back to Canvas 2D if unavailable
    let gl = null
    let glState = null
    let ctx2d = null
    let contextLost = false

    const VS_SRC = `#version 300 es
      layout(location = 0) in vec2 a_quad;
      layout(location = 1) in vec4 a_inst;
      uniform vec2 u_view;
      uniform float u_aa;
      out vec2 v_local;
      out float v_half;
      flat out float v_shape;
      void main() {
        float pad = a_inst.z + u_aa;
        vec2 p = a_inst.xy + a_quad * pad;
        vec2 ndc = (p / u_view) * 2.0 - 1.0;
        ndc.y = -ndc.y;
        gl_Position = vec4(ndc, 0.0, 1.0);
        v_local = a_quad * pad;
        v_half = a_inst.z;
        v_shape = a_inst.w;
      }`

    const FS_SRC = `#version 300 es
      precision highp float;
      in vec2 v_local;
      in float v_half;
      flat in float v_shape;
      uniform vec3 u_color;
      uniform float u_aa;
      out vec4 outColor;
      void main() {
        float a;
        if (v_shape < 0.5) {
          vec2 q = v_half - abs(v_local);
          vec2 c = clamp(q / u_aa + 0.5, 0.0, 1.0);
          a = c.x * c.y;
        } else if (v_shape < 1.5) {
          a = clamp((v_half - length(v_local)) / u_aa + 0.5, 0.0, 1.0);
        } else {
          float sB = v_half - v_local.y;
          float sS = (v_half + v_local.y - 2.0 * abs(v_local.x)) * 0.4472135955;
          a = clamp(min(sB, sS) / u_aa + 0.5, 0.0, 1.0);
        }
        if (a <= 0.0) discard;
        outColor = vec4(u_color * a, a);
      }`

    function initGlProgram(context) {
      const compile = (type, src) => {
        const sh = context.createShader(type)
        if (!sh) return null
        context.shaderSource(sh, src)
        context.compileShader(sh)
        if (!context.getShaderParameter(sh, context.COMPILE_STATUS)) {
          context.deleteShader(sh)
          return null
        }
        return sh
      }
      const vs = compile(context.VERTEX_SHADER, VS_SRC)
      const fs = compile(context.FRAGMENT_SHADER, FS_SRC)
      if (!vs || !fs) return null
      const prog = context.createProgram()
      if (!prog) return null
      context.attachShader(prog, vs)
      context.attachShader(prog, fs)
      context.linkProgram(prog)
      context.deleteShader(vs)
      context.deleteShader(fs)
      if (!context.getProgramParameter(prog, context.LINK_STATUS)) {
        context.deleteProgram(prog)
        return null
      }

      context.useProgram(prog)
      const quadBuf = context.createBuffer()
      context.bindBuffer(context.ARRAY_BUFFER, quadBuf)
      context.bufferData(context.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), context.STATIC_DRAW)
      context.enableVertexAttribArray(0)
      context.vertexAttribPointer(0, 2, context.FLOAT, false, 0, 0)

      const instBuf = context.createBuffer()
      context.bindBuffer(context.ARRAY_BUFFER, instBuf)
      context.enableVertexAttribArray(1)
      context.vertexAttribDivisor(1, 1)

      context.enable(context.BLEND)
      context.blendFunc(context.ONE, context.ONE_MINUS_SRC_ALPHA)
      context.uniform1f(context.getUniformLocation(prog, 'u_aa'), 1 / ZOOM)

      return {
        prog,
        quadBuf,
        instBuf,
        instCapacity: 0,
        uploadedPhase: NaN,
        uView: context.getUniformLocation(prog, 'u_view'),
        uColor: context.getUniformLocation(prog, 'u_color'),
      }
    }

    function isSoftwareRenderer(context) {
      try {
        const dbg = context.getExtension('WEBGL_debug_renderer_info')
        const renderer = String(
          (dbg ? context.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : context.getParameter(context.RENDERER)) || '',
        )
        return /swiftshader|llvmpipe|softpipe|microsoft basic render|software/i.test(renderer)
      } catch {
        return false
      }
    }

    if (!use2dOnly) {
      try {
        gl = art.getContext('webgl2', {
          alpha: true,
          antialias: false,
          depth: false,
          stencil: false,
          premultipliedAlpha: true,
          failIfMajorPerformanceCaveat: true,
        })
        if (gl) {
          if (isSoftwareRenderer(gl)) {
            gl = null
            force2d = true
            return
          }
          glState = initGlProgram(gl)
          if (!glState) {
            gl = null
            force2d = true
            return
          }
        }
      } catch {
        gl = null
      }
    }

    if (!gl) {
      ctx2d = art.getContext('2d')
      if (!ctx2d) {
        if (!use2dOnly) force2d = true
        return
      }
    }

    // Native display refresh rate on GPU; capped on Canvas 2D fallback so CPU stays responsive
    const FRAME_MS = gl ? 0 : 40

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let playing = !motion.matches && !document.hidden
    let phase = sharedPhase
    let frame = 0
    let lastPaint = 0
    let needsDraw = true
    let contextLostTimer = 0

    function drawGl() {
      if (!gl || !glState || contextLost || !art.width || !art.height) return
      computeInstances(phase)
      gl.viewport(0, 0, art.width, art.height)
      gl.uniform2f(glState.uView, viewW, viewH)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT)
      if (!totalInstances) return

      gl.bindBuffer(gl.ARRAY_BUFFER, glState.instBuf)
      if (glState.uploadedPhase !== computedPhase) {
        const bytesNeeded = instanceBuf.byteLength
        if (glState.instCapacity < bytesNeeded) {
          gl.bufferData(gl.ARRAY_BUFFER, bytesNeeded, gl.DYNAMIC_DRAW)
          glState.instCapacity = bytesNeeded
        }
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, instanceBuf.subarray(0, totalInstances * 4))
        glState.uploadedPhase = computedPhase
      }

      for (const r of layerRanges) {
        if (!r.count) continue
        const [cr, cg, cb] = r.layer.rgb
        gl.uniform3f(glState.uColor, cr, cg, cb)
        gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 16, r.start * 16)
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, r.count)
      }
    }

    function draw2d() {
      if (!ctx2d || !art.width || !art.height) return
      computeInstances(phase)
      ctx2d.setTransform(1, 0, 0, 1, 0, 0)
      ctx2d.clearRect(0, 0, art.width, art.height)
      ctx2d.setTransform(ZOOM, 0, 0, ZOOM, 0, 0)
      ctx2d.lineJoin = 'round'

      const buf = instanceBuf
      for (const r of layerRanges) {
        if (!r.count) continue
        const l = r.layer
        ctx2d.fillStyle = l.fill
        const end = r.start + r.count
        ctx2d.beginPath()
        let batch = 0
        if (l.shapeCode === 0) {
          for (let i = r.start; i < end; i++) {
            const o = i * 4
            const a = buf[o + 2]
            ctx2d.rect(buf[o] - a, buf[o + 1] - a, a * 2, a * 2)
            if (++batch === 400) {
              ctx2d.fill()
              ctx2d.beginPath()
              batch = 0
            }
          }
        } else if (l.shapeCode === 1) {
          for (let i = r.start; i < end; i++) {
            const o = i * 4
            const x = buf[o]
            const y = buf[o + 1]
            const a = buf[o + 2]
            ctx2d.moveTo(x + a, y)
            ctx2d.arc(x, y, a, 0, Math.PI * 2)
            if (++batch === 400) {
              ctx2d.fill()
              ctx2d.beginPath()
              batch = 0
            }
          }
        } else {
          for (let i = r.start; i < end; i++) {
            const o = i * 4
            const x = buf[o]
            const y = buf[o + 1]
            const a = buf[o + 2]
            ctx2d.moveTo(x, y - a)
            ctx2d.lineTo(x + a, y + a)
            ctx2d.lineTo(x - a, y + a)
            ctx2d.closePath()
            if (++batch === 400) {
              ctx2d.fill()
              ctx2d.beginPath()
              batch = 0
            }
          }
        }
        if (batch) ctx2d.fill()
      }
    }

    function draw() {
      if (!art.width || !art.height) return
      if (gl) drawGl()
      else draw2d()
      needsDraw = false
    }

    function syncPalette(immediate = false) {
      const style = getComputedStyle(document.documentElement)
      const patA = style.getPropertyValue('--pat-a').trim() || '#18462b'
      const patB = style.getPropertyValue('--pat-b').trim() || '#8ba366'
      const rgbA = parseColorToRgb(patA, [0x18 / 255, 0x46 / 255, 0x2b / 255])
      const rgbB = parseColorToRgb(patB, [0x8b / 255, 0xa3 / 255, 0x66 / 255])
      let changed = false

      for (const l of layers) {
        const nextFill = l.role === 'a' ? patA : patB
        if (l.fill !== nextFill) {
          l.fill = nextFill
          l.rgb = l.role === 'a' ? rgbA : rgbB
          changed = true
        }
      }

      if (!changed && !immediate) return
      if (immediate && art.width && art.height && preLayers.length) {
        draw()
      } else {
        schedule()
      }
    }

    function tick(now) {
      frame = 0
      if (needsDraw || (playing && (FRAME_MS === 0 || now - lastPaint >= FRAME_MS))) {
        const dt = lastPaint ? Math.min((now - lastPaint) / 1000, 0.1) : 0
        if (playing && dt > 0) {
          phase += dt * 0.32
          sharedPhase = phase
        }
        draw()
        lastPaint = now
      }
      if (playing) frame = requestAnimationFrame(tick)
    }

    function schedule() {
      needsDraw = true
      if (!frame) frame = requestAnimationFrame(tick)
    }

    function fit() {
      const nextW = Math.max(1, Math.round(art.clientWidth))
      const nextH = Math.max(1, Math.round(art.clientHeight))
      if (art.width !== nextW || art.height !== nextH || preLayers.length === 0) {
        art.width = nextW
        art.height = nextH
        rebuildGeometry(nextW, nextH)
        if (glState) glState.uploadedPhase = NaN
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
      if (!document.hidden) schedule()
    }
    const onThemeEvent = () => syncPalette(true)
    const onContextLost = (e) => {
      e.preventDefault()
      contextLost = true
      clearTimeout(contextLostTimer)
      // If the GPU driver doesn't restore the WebGL2 context quickly, fall back cleanly to Canvas 2D
      contextLostTimer = window.setTimeout(() => {
        if (contextLost) force2d = true
      }, 400)
    }
    const onContextRestored = () => {
      clearTimeout(contextLostTimer)
      contextLost = false
      if (gl) {
        glState = initGlProgram(gl)
        if (!glState) {
          force2d = true
          return
        }
        glState.uploadedPhase = NaN
        schedule()
      }
    }

    const ro = new ResizeObserver(fit)
    ro.observe(art)

    const mo = new MutationObserver(() => syncPalette(false))
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })

    motion.addEventListener('change', onMotion)
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('avc-theme-change', onThemeEvent)
    if (gl) {
      art.addEventListener('webglcontextlost', onContextLost)
      art.addEventListener('webglcontextrestored', onContextRestored)
    }

    syncPalette(false)
    fit()

    return () => {
      clearTimeout(contextLostTimer)
      if (frame) cancelAnimationFrame(frame)
      ro.disconnect()
      mo.disconnect()
      motion.removeEventListener('change', onMotion)
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('avc-theme-change', onThemeEvent)
      if (gl) {
        art.removeEventListener('webglcontextlost', onContextLost)
        art.removeEventListener('webglcontextrestored', onContextRestored)
        if (glState) {
          gl.deleteBuffer(glState.quadBuf)
          gl.deleteBuffer(glState.instBuf)
          gl.deleteProgram(glState.prog)
        }
      }
    }
  })
</script>

{#key force2d}
  <canvas bind:this={canvas} class="page-backdrop" aria-hidden="true"></canvas>
{/key}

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

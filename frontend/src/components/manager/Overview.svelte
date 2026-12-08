<script>
  import Icon from '../../lib/Icon.svelte'
  import PageHead from './PageHead.svelte'
  import ManagerByte from './ManagerByte.svelte'
  import { app, go } from '../../lib/state.svelte.js'
  import { money } from '../../lib/data.js'

  const activeAlerts = $derived(app.alerts.filter((a) => a.status === 'Active').length)
  let hoveredBar = $state(-1)
  let hoveredUptime = $state(-1)

  const recNumeric = $derived(
    app.metrics.recognitionRate ? Number.parseFloat(app.metrics.recognitionRate) : null,
  )

  const stats = $derived([
    {
      label: 'Checkouts today',
      value: String(app.metrics.checkoutsToday),
      delta:
        app.metrics.checkoutsToday > 0
          ? `${money(app.metrics.revenueToday)} · ${app.metrics.itemsToday} ${app.metrics.itemsToday === 1 ? 'item' : 'items'}`
          : 'No checkouts yet',
      tone: app.metrics.checkoutsToday > 0 ? 'green' : 'muted',
      icon: 'basket',
      page: 'monitoring',
    },
    {
      label: 'Recognition rate',
      value: app.metrics.recognitionRate ?? '--',
      delta:
        app.metrics.recognitionSource === 'live'
          ? 'Live model confidence'
          : app.metrics.recognitionSource === 'checkouts'
            ? 'Clean scans without edits'
            : 'No data yet',
      tone: recNumeric == null ? 'muted' : recNumeric >= 90 ? 'green' : 'amber',
      icon: 'eye',
      page: 'review',
    },
    {
      label: 'Waiting for review',
      value: String(app.review.length),
      delta: app.review.length ? 'Needs a human check' : 'Queue is clear',
      tone: app.review.length ? 'amber' : 'muted',
      icon: 'inbox',
      page: 'review',
    },
    {
      label: 'Avg. checkout time',
      value: app.metrics.avgCheckoutSeconds != null ? `${app.metrics.avgCheckoutSeconds}s` : '--',
      delta:
        app.metrics.avgCheckoutSeconds != null
          ? `Across ${app.metrics.checkoutsToday} ${app.metrics.checkoutsToday === 1 ? 'checkout' : 'checkouts'}`
          : 'No data yet',
      tone: 'muted',
      icon: 'clock',
      page: 'monitoring',
    },
  ])

  const live = $derived(app.versions.find((v) => v.status === 'Live'))
  const readyCount = $derived(app.products.filter((p) => p.status === 'Ready').length)
  const needCount = $derived(app.products.length - readyCount)
  const statusRows = $derived([
    {
      icon: 'camera',
      label: 'Camera',
      value: app.kioskStatus.cameraConnected ? 'Connected' : 'Not connected',
      ok: app.kioskStatus.cameraConnected,
      page: 'monitoring',
    },
    { icon: 'box', label: 'Current version', value: live?.v ?? '--', ok: !!live, page: 'retraining' },
    {
      icon: 'checkCircle',
      label: 'Products ready',
      value: `${readyCount} of ${app.products.length}`,
      ok: app.products.length > 0 && needCount === 0,
      page: 'catalog',
    },
  ])
  const statusNote = $derived(
    app.products.length === 0
      ? 'No products in the catalog yet.'
      : needCount > 0
        ? `${needCount} ${needCount === 1 ? 'product needs' : 'products need'} more images.`
        : 'All products have enough images.',
  )

  // --- Checkouts bar chart ---------------------------------------------------
  const heights = $derived(app.metrics.chart.heights ?? [])
  const revenues = $derived(app.metrics.chart.revenues ?? [])
  const barLabels = $derived(app.metrics.chart.labels ?? [])
  const chartMax = $derived(heights.length ? Math.max(...heights, 1) : 1)
  const peakIndex = $derived(heights.length ? heights.indexOf(Math.max(...heights)) : -1)

  function pickAxisTicks(labels, maxTicks = 4) {
    if (labels.length <= maxTicks) return labels.map((label, i) => ({ i, label }))
    const last = labels.length - 1
    const indices = new Set([0, last])
    const steps = maxTicks - 1
    for (let s = 1; s < steps; s++) {
      indices.add(Math.round((s / steps) * last))
    }
    return [...indices].sort((a, b) => a - b).map((i) => ({ i, label: labels[i] }))
  }

  const barTicks = $derived(pickAxisTicks(barLabels, 4))

  // --- System uptime smooth SVG line chart -----------------------------------
  const uptime = $derived(
    app.metrics.uptime ?? { uptimePct: null, avgLatencyMs: null, labels: [], values: [], latencies: [], strip: [] },
  )
  const uptimeValues = $derived(uptime.values ?? [])
  const uptimeLabels = $derived(uptime.labels ?? [])
  const uptimeLatencies = $derived(uptime.latencies ?? [])
  const uptimeStrip = $derived(uptime.strip ?? [])
  const hasUptimeData = $derived(uptimeValues.some((v) => v != null))
  const uptimeTicks = $derived(pickAxisTicks(uptimeLabels, 4))

  const SVG_W = 320
  const SVG_H = 100
  const PAD_Y = 8

  const uptimePoints = $derived.by(() => {
    const n = uptimeValues.length
    if (!n) return []
    return uptimeValues.map((val, i) => {
      const xPct = n === 1 ? 50 : ((i + 0.5) / n) * 100
      const x = (xPct / 100) * SVG_W
      if (val == null) return { i, val: null, x, y: null, xPct, yPct: null }
      const clamped = Math.max(0, Math.min(100, val))
      const y = PAD_Y + (1 - clamped / 100) * (SVG_H - PAD_Y * 2)
      const yPct = (y / SVG_H) * 100
      return { i, val: clamped, x, y, xPct, yPct }
    })
  })

  // Smooth monotone-safe cubic S-curve segments (never overshoots 0% or 100%).
  const uptimePaths = $derived.by(() => {
    const segments = []
    let seg = []
    for (const pt of uptimePoints) {
      if (pt.val == null) {
        if (seg.length) {
          segments.push(seg)
          seg = []
        }
      } else {
        seg.push(pt)
      }
    }
    if (seg.length) segments.push(seg)

    const lineParts = []
    const areaParts = []
    const baseY = SVG_H - PAD_Y
    for (const s of segments) {
      if (s.length < 2) continue
      let d = `M ${s[0].x.toFixed(1)} ${s[0].y.toFixed(1)}`
      for (let k = 1; k < s.length; k++) {
        const p0 = s[k - 1]
        const p1 = s[k]
        const cx = ((p0.x + p1.x) / 2).toFixed(1)
        d += ` C ${cx} ${p0.y.toFixed(1)}, ${cx} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`
      }
      lineParts.push(d)
      areaParts.push(`${d} L ${s[s.length - 1].x.toFixed(1)} ${baseY} L ${s[0].x.toFixed(1)} ${baseY} Z`)
    }
    return { line: lineParts.join(' '), area: areaParts.join(' ') }
  })

  const hoveredUptimePoint = $derived(hoveredUptime >= 0 ? uptimePoints[hoveredUptime] ?? null : null)
  const uptimeTone = $derived(
    uptime.uptimePct == null ? 'pill-gray' : uptime.uptimePct >= 95 ? 'pill-green' : 'pill-amber',
  )
</script>

<div class="page">
  <PageHead title="Overview" subtitle="A clear view of today's checkout activity.">
    <button class="btn-line health-btn" onclick={() => go('manager', 'monitoring')}>
      <span>System health</span>
      <span class="health-alert" class:quiet={activeAlerts === 0}>
        {activeAlerts === 0 ? 'No active alerts' : `${activeAlerts} active ${activeAlerts === 1 ? 'alert' : 'alerts'}`}
      </span>
      <Icon name="chevronRight" size={14} />
    </button>
    <button class="btn-red review-btn" onclick={() => go('manager', 'review')}>
      Review {app.review.length} items
    </button>
  </PageHead>

  <!-- Stat cards -->
  <div class="stats">
    {#each stats as s}
      <button class="card stat" onclick={() => go('manager', s.page)} title="Open {s.page}">
        <span class="stat-label">{s.label}</span>
        <span class="stat-value tnum">{s.value}</span>
        <span class="stat-delta {s.tone}">{s.delta}</span>
        <span class="icon-chip stat-icon"><Icon name={s.icon} size={14} /></span>
        <span class="stat-go"><Icon name="chevronRight" size={14} /></span>
      </button>
    {/each}
  </div>

  <div class="mid">
    <!-- Checkouts bar chart -->
    <div class="card chart-card">
      <div class="chart-head">
        <span class="chart-title">Checkouts</span>
        <span class="chart-range tnum">
          {app.metrics.revenueToday > 0 ? `Today · ${money(app.metrics.revenueToday)}` : 'Today'}
        </span>
      </div>
      {#if heights.length}
        <div class="plot">
          <div class="y-axis tnum">
            <span>{chartMax}</span>
            <span>{Math.max(1, Math.round(chartMax / 2))}</span>
            <span>0</span>
          </div>
          <div class="plot-area">
            {#each [0, 1, 2] as i}
              <div class="gridline" style="top: {i * 50}%"></div>
            {/each}
            <div class="bars">
              {#each heights as h, i}
                <div
                  class="bar-col"
                  class:hovered={hoveredBar === i}
                  role="presentation"
                  onpointerenter={() => (hoveredBar = i)}
                  onpointerleave={() => (hoveredBar = -1)}
                >
                  {#if hoveredBar === i}
                    <div
                      class="chart-tip tnum"
                      class:tip-left={i <= 1}
                      class:tip-right={i >= heights.length - 2}
                    >
                      <strong>{barLabels[i]}</strong>
                      <span>{h} {h === 1 ? 'checkout' : 'checkouts'}</span>
                      {#if (revenues[i] ?? 0) > 0}
                        <span class="tip-accent">{money(revenues[i])}</span>
                      {/if}
                    </div>
                  {/if}
                  <div
                    class="bar"
                    class:zero={h === 0}
                    class:dark={h > 0 && i === peakIndex}
                    style="height: {h > 0 ? Math.max(8, (h / chartMax) * 100) : 0}%; animation-delay: {i * 0.025}s"
                  ></div>
                </div>
              {/each}
            </div>
          </div>
        </div>
        <div class="x-axis tnum">
          {#each barTicks as tick}
            <span class:active-label={hoveredBar === tick.i}>{tick.label}</span>
          {/each}
        </div>
        <p class="chart-caption tnum">
          {app.metrics.checkoutsToday} {app.metrics.checkoutsToday === 1 ? 'checkout' : 'checkouts'} · {app.metrics.itemsToday} {app.metrics.itemsToday === 1 ? 'item' : 'items'} today
        </p>
      {:else}
        <div class="empty-state chart-empty">
          <span class="icon-chip"><Icon name="basket" size={18} /></span>
          <p class="empty-title">No checkout activity yet.</p>
          <p class="empty-sub">Hourly checkouts will chart here throughout the day.</p>
        </div>
      {/if}
    </div>

    <!-- System uptime line chart -->
    <div class="card chart-card">
      <div class="chart-head">
        <span class="chart-title">System uptime</span>
        {#if uptime.uptimePct != null}
          <span class="pill uptime-pill tnum {uptimeTone}">{uptime.uptimePct}%</span>
        {:else}
          <span class="chart-range">Last 12h</span>
        {/if}
      </div>
      {#if hasUptimeData}
        <div class="plot">
          <div class="y-axis y-axis-wide tnum">
            <span>100%</span>
            <span>50%</span>
            <span>0%</span>
          </div>
          <div class="plot-area">
            {#each [8, 50, 92] as topPct}
              <div class="gridline" style="top: {topPct}%"></div>
            {/each}
            <svg class="line-svg" viewBox="0 0 {SVG_W} {SVG_H}" preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <linearGradient id="uptimeFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stop-color="var(--green)" stop-opacity="0.28" />
                  <stop offset="100%" stop-color="var(--green)" stop-opacity="0.02" />
                </linearGradient>
              </defs>
              {#if uptimePaths.area}
                <path d={uptimePaths.area} fill="url(#uptimeFill)" />
              {/if}
              {#if uptimePaths.line}
                <path
                  d={uptimePaths.line}
                  fill="none"
                  stroke="var(--green)"
                  stroke-width="2.25"
                  vector-effect="non-scaling-stroke"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              {/if}
            </svg>

            <div class="line-overlay">
              {#if hoveredUptimePoint && hoveredUptimePoint.val != null}
                <div class="hover-guide" style="left: {hoveredUptimePoint.xPct}%"></div>
              {/if}

              {#each uptimePoints as pt}
                {#if pt.val != null}
                  <span
                    class="line-dot"
                    class:active={hoveredUptime === pt.i}
                    class:warn={pt.val < 100}
                    style="left: {pt.xPct}%; top: {pt.yPct}%"
                  ></span>
                {/if}
              {/each}

              <div class="hit-cols">
                {#each uptimePoints as pt}
                  <div
                    class="hit-col"
                    role="presentation"
                    onpointerenter={() => (hoveredUptime = pt.i)}
                    onpointerleave={() => (hoveredUptime = -1)}
                  >
                    {#if hoveredUptime === pt.i}
                      <div
                        class="chart-tip tnum"
                        class:tip-left={pt.i <= 1}
                        class:tip-right={pt.i >= uptimePoints.length - 2}
                      >
                        <strong>{uptimeLabels[pt.i]}</strong>
                        <span>{pt.val == null ? 'No data' : `${pt.val}% up`}</span>
                        {#if uptimeLatencies[pt.i] != null}
                          <span class="tip-green">{uptimeLatencies[pt.i]} ms</span>
                        {/if}
                      </div>
                    {/if}
                  </div>
                {/each}
              </div>
            </div>
          </div>
        </div>
        <div class="x-axis x-axis-wide tnum">
          {#each uptimeTicks as tick}
            <span class:active-label={hoveredUptime === tick.i}>{tick.label}</span>
          {/each}
        </div>
        <p class="chart-caption tnum">
          {#if uptime.avgLatencyMs != null}
            Avg. latency {uptime.avgLatencyMs} ms · Last 12 hours
          {:else}
            Kiosk &amp; API availability · Last 12 hours
          {/if}
        </p>
      {:else}
        <div class="empty-state chart-empty">
          <span class="icon-chip"><Icon name="activity" size={18} /></span>
          <p class="empty-title">No uptime history yet.</p>
          <p class="empty-sub">Kiosk heartbeats will trend here over the last 12 hours.</p>
        </div>
      {/if}
    </div>

    <!-- Kiosk status -->
    <div class="card status-card">
      <div class="status-head">
        <span class="card-title">Kiosk status</span>
        <span class="pill online-pill {app.kioskStatus.online ? 'pill-green' : 'pill-gray'}">
          {app.kioskStatus.online ? 'Online' : 'Offline'}
        </span>
      </div>
      <div class="status-rows">
        {#each statusRows as r}
          <button class="status-row" onclick={() => go('manager', r.page)} title="Open {r.page}">
            <span class="row-icon" class:ok={r.ok}><Icon name={r.icon} size={16} /></span>
            <span class="row-label">{r.label}</span>
            <span class="row-value tnum">{r.value}</span>
            <span class="row-go"><Icon name="chevronRight" size={13} /></span>
          </button>
        {/each}
      </div>

      {#if uptimeStrip.length}
        <div class="uptime-strip-wrap">
          <div class="strip-meta">
            <span class="strip-label">12-hour status</span>
            <span class="strip-pct tnum">{uptime.uptimePct != null ? `${uptime.uptimePct}%` : '--'}</span>
          </div>
          <div class="uptime-strip" aria-label="12-hour kiosk status">
            {#each uptimeStrip as slot}
              <span
                class="strip-seg {slot.state}"
                title="{slot.label}: {slot.pct == null ? 'No data' : `${slot.pct}% online`}"
              ></span>
            {/each}
          </div>
        </div>
      {/if}

      <div class="status-foot">
        <div class="divider"></div>
        <span class="status-note">{statusNote}</span>
        <button class="btn-line catalog-btn" onclick={() => go('manager', 'catalog')}>View product catalog</button>
      </div>
    </div>
  </div>

  <!-- Recent checkouts -->
  <div class="card recent-card">
    <span class="card-title">Recent checkouts</span>
    <div class="table" class:has-rows={app.checkouts.length > 0}>
      <div class="trow thead">
        {#each ['Checkout', 'Time', 'Items', 'Total', 'Duration', 'Status'] as h}
          <span class="th">{h}</span>
        {/each}
      </div>
      {#each app.checkouts.slice(0, 5) as c (c.id)}
        <div class="trow">
          <span class="td bold tnum">{c.id}</span>
          <span class="td tnum">{c.time}</span>
          <span class="td" title={c.items}>{c.items}</span>
          <span class="td bold tnum">{money(c.total ?? 0)}</span>
          <span class="td tnum">{c.duration}</span>
          <span class="td status-text {c.status === 'Completed' ? 'green' : 'amber'}">{c.status}</span>
        </div>
      {:else}
        <div class="empty-state table-empty">
          <span class="icon-chip"><Icon name="basket" size={18} /></span>
          <p class="empty-title">No checkouts yet.</p>
          <p class="empty-sub">Completed checkouts will appear here.</p>
        </div>
      {/each}
    </div>
  </div>

  <ManagerByte />
</div>

<style>
  .page {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    animation: fadeIn 0.25s ease both;
  }

  .health-btn {
    height: 40px;
    padding: 0 14px;
    font-size: 12px;
    gap: 8px;
  }
  .health-alert {
    color: var(--amber);
    font-weight: 600;
  }
  .health-alert.quiet {
    color: var(--muted);
  }
  .review-btn {
    height: 40px;
    padding: 0 18px;
    font-size: 12px;
    white-space: nowrap;
  }

  .stats {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: clamp(12px, 1.6vw, 20px);
    flex-shrink: 0;
  }
  .stat {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: clamp(5px, 0.8vh, 9px);
    padding: clamp(12px, 1.5vh, 16px) clamp(14px, 1.5vw, 18px);
    text-align: left;
    transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
  }
  .stat:hover {
    transform: translateY(-2px);
    border-color: var(--border-strong);
    box-shadow: var(--shadow-sm);
  }
  .stat-go {
    position: absolute;
    right: 14px;
    bottom: 12px;
    display: flex;
    color: var(--muted);
    opacity: 0;
    transform: translateX(-4px);
    transition: opacity 0.15s ease, transform 0.15s ease;
  }
  .stat:hover .stat-go,
  .stat:focus-visible .stat-go {
    opacity: 1;
    transform: translateX(0);
  }
  .stat-label {
    font-size: 13px;
    line-height: 1.35;
    color: var(--muted);
    padding-right: 34px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stat-value {
    font-size: clamp(20px, 2.4vh, 24px);
    line-height: 1.2;
    font-weight: 700;
    letter-spacing: -0.3px;
  }
  .stat-delta {
    display: block;
    font-size: 12px;
    line-height: 1.35;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stat-delta.green {
    color: var(--green);
  }
  .stat-delta.amber {
    color: var(--amber);
  }
  .stat-delta.muted {
    color: var(--muted);
    font-weight: 500;
  }
  .stat-icon {
    position: absolute;
    right: 14px;
    top: clamp(10px, 1.4vh, 16px);
  }

  .mid {
    flex: 1.22;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(260px, 320px);
    gap: clamp(12px, 1.5vw, 18px);
    margin: clamp(10px, 1.4vh, 16px) 0;
  }

  .card-title {
    font-size: 13px;
    line-height: 1.3;
    font-weight: 700;
  }

  .chart-card {
    position: relative;
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 18px) 20px clamp(12px, 1.5vh, 16px);
    overflow: hidden;
  }
  .chart-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-shrink: 0;
  }
  .chart-title {
    font-size: 13px;
    line-height: 1.3;
    font-weight: 700;
  }
  .chart-range {
    font-size: 12px;
    line-height: 1.3;
    color: var(--muted);
    white-space: nowrap;
  }
  .uptime-pill {
    height: 22px;
    padding: 0 10px;
    font-size: 11px;
  }
  .chart-empty {
    flex: 1;
    padding: 16px;
  }
  .plot {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: 10px;
    margin-top: 24px;
  }
  .y-axis {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    align-items: flex-end;
    font-size: 11px;
    line-height: 1.25;
    color: var(--muted);
    width: 20px;
    flex-shrink: 0;
  }
  .y-axis-wide {
    width: 32px;
  }
  .plot-area {
    position: relative;
    flex: 1;
    min-width: 0;
  }
  .gridline {
    position: absolute;
    left: 0;
    right: 0;
    height: 1px;
    background: var(--border);
    opacity: 0.85;
  }

  /* Bar chart */
  .bars {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 5px;
    padding: 0 2px;
  }
  .bar-col {
    position: relative;
    flex: 1;
    height: 100%;
    display: flex;
    align-items: flex-end;
    justify-content: center;
    border-radius: 5px 5px 0 0;
    transition: background-color 0.14s ease;
  }
  .bar-col.hovered {
    background: color-mix(in srgb, var(--chip) 60%, transparent);
  }
  .bar {
    width: 100%;
    max-width: 24px;
    min-width: 5px;
    background: var(--accent);
    border-radius: 4px 4px 0 0;
    animation: fadeUp 0.38s ease both;
    transition: filter 0.14s ease;
  }
  .bar-col.hovered .bar:not(.zero) {
    filter: brightness(1.12);
  }
  .bar.zero {
    min-height: 3px;
    background: var(--border);
    opacity: 0.7;
    border-radius: 3px;
  }
  .bar.dark {
    background: var(--ink);
  }

  /* Uptime SVG line chart */
  .line-svg {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    overflow: visible;
    pointer-events: none;
  }
  .line-overlay {
    position: absolute;
    inset: 0;
  }
  .hover-guide {
    position: absolute;
    top: 4%;
    bottom: 4%;
    width: 1px;
    background: var(--border-strong);
    pointer-events: none;
  }
  .line-dot {
    position: absolute;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--green);
    border: 1.5px solid var(--surface);
    transform: translate(-50%, -50%);
    pointer-events: none;
    transition: transform 0.14s ease, box-shadow 0.14s ease;
  }
  .line-dot.warn {
    background: var(--amber);
  }
  .line-dot.active {
    transform: translate(-50%, -50%) scale(1.55);
    box-shadow: 0 0 0 4px color-mix(in srgb, var(--green) 24%, transparent);
  }
  .line-dot.warn.active {
    box-shadow: 0 0 0 4px color-mix(in srgb, var(--amber) 24%, transparent);
  }
  .hit-cols {
    position: absolute;
    inset: 0;
    display: flex;
  }
  .hit-col {
    position: relative;
    flex: 1;
    height: 100%;
  }

  /* Shared chart tooltip & axis */
  .chart-tip {
    position: absolute;
    top: -5px;
    left: 50%;
    transform: translate(-50%, -100%);
    z-index: 15;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 4px 9px;
    border-radius: 7px;
    background: var(--toast-bg);
    color: var(--toast-ink);
    border: 1px solid var(--toast-border);
    box-shadow: var(--shadow-sm);
    font-size: 11px;
    line-height: 1.3;
    white-space: nowrap;
    pointer-events: none;
    animation: fadeIn 0.12s ease both;
  }
  .chart-tip.tip-left {
    left: 0;
    transform: translate(0, -100%);
  }
  .chart-tip.tip-right {
    left: auto;
    right: 0;
    transform: translate(0, -100%);
  }
  .tip-accent {
    color: var(--accent);
    font-weight: 700;
  }
  .tip-green {
    color: var(--green);
    font-weight: 700;
  }

  .x-axis {
    display: flex;
    justify-content: space-between;
    margin-top: 9px;
    padding-left: 30px;
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
    flex-shrink: 0;
  }
  .x-axis-wide {
    padding-left: 42px;
  }
  .x-axis > span {
    white-space: nowrap;
    transition: color 0.14s ease;
  }
  .x-axis > span.active-label {
    color: var(--ink);
    font-weight: 700;
  }
  .chart-caption {
    margin-top: 8px;
    font-size: 11px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    flex-shrink: 0;
  }

  /* Kiosk status card + mini 12h status strip */
  .status-card {
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(12px, 1.6vh, 18px) 20px clamp(12px, 1.5vh, 16px);
    overflow: hidden;
  }
  .status-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-shrink: 0;
  }
  .online-pill {
    height: 24px;
    padding: 0 12px;
    font-size: 11px;
  }
  .status-rows {
    display: flex;
    flex-direction: column;
    gap: clamp(2px, 0.5vh, 6px);
    margin-top: clamp(8px, 1.2vh, 14px);
  }
  .status-row {
    width: calc(100% + 14px);
    margin: 0 -7px;
    height: clamp(26px, 3.3vh, 32px);
    padding: 0 7px;
    display: flex;
    align-items: center;
    border-radius: 8px;
    text-align: left;
    transition: background-color 0.15s ease;
  }
  .status-row:hover {
    background: var(--chip);
  }
  .row-go {
    display: flex;
    margin-left: 6px;
    color: var(--muted);
    opacity: 0;
    transition: opacity 0.15s ease;
  }
  .status-row:hover .row-go,
  .status-row:focus-visible .row-go {
    opacity: 1;
  }
  .row-icon {
    display: flex;
    color: var(--muted);
    flex-shrink: 0;
  }
  .row-icon.ok {
    color: var(--green);
  }
  .row-label {
    margin-left: 11px;
    font-size: 12.5px;
    line-height: 1.3;
    color: var(--muted);
    white-space: nowrap;
  }
  .row-value {
    margin-left: auto;
    padding-left: 8px;
    font-size: 12.5px;
    line-height: 1.3;
    font-weight: 700;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .uptime-strip-wrap {
    margin-top: clamp(8px, 1.2vh, 14px);
    display: flex;
    flex-direction: column;
    gap: 5px;
    flex-shrink: 0;
  }
  .strip-meta {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
  }
  .strip-pct {
    font-weight: 700;
    color: var(--ink);
  }
  .uptime-strip {
    display: grid;
    grid-template-columns: repeat(12, minmax(0, 1fr));
    gap: 4px;
    height: 14px;
  }
  .strip-seg {
    border-radius: 4px;
    background: var(--chip);
    transition: transform 0.12s ease, filter 0.12s ease;
  }
  .strip-seg:hover {
    transform: scaleY(1.18);
    filter: brightness(1.08);
  }
  .strip-seg.up {
    background: var(--green);
  }
  .strip-seg.degraded {
    background: var(--amber);
  }
  .strip-seg.down {
    background: var(--danger);
    opacity: 0.75;
  }

  .status-foot {
    margin-top: auto;
    padding-top: clamp(8px, 1vh, 12px);
    display: flex;
    flex-direction: column;
    gap: clamp(7px, 1vh, 10px);
    flex-shrink: 0;
  }
  .status-note {
    font-size: 11px;
    line-height: 1.35;
    color: var(--muted);
  }
  .catalog-btn {
    width: 100%;
    height: clamp(32px, 3.8vh, 36px);
    font-size: 12.5px;
  }

  .recent-card {
    flex: 0.88;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 18px) 22px clamp(12px, 1.6vh, 16px);
    overflow: hidden;
  }
  .table {
    margin-top: clamp(10px, 1.4vh, 16px);
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .trow {
    display: grid;
    grid-template-columns: 0.95fr 0.85fr 2fr 0.75fr 0.7fr 0.85fr;
    align-items: center;
    gap: 12px;
    flex: 1;
    min-height: 30px;
    max-height: 39px;
  }
  .trow + .trow {
    border-top: 1px solid var(--border);
  }
  .thead {
    flex: 0 0 auto;
    min-height: 0;
    height: 28px;
  }
  .th {
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
  }
  .td {
    font-size: 13px;
    line-height: 1.35;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .td.bold {
    font-weight: 700;
  }
  .status-text {
    font-size: 12px;
    font-weight: 700;
  }
  .status-text.green {
    color: var(--green);
  }
  .status-text.amber {
    color: var(--amber);
  }
  .table-empty {
    flex: 1;
    padding: 12px 24px;
  }

  @media (max-width: 1080px) {
    .mid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .status-card {
      grid-column: 1 / -1;
    }
  }
  @media (max-width: 860px) {
    .stats {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .mid {
      grid-template-columns: 1fr;
    }
  }
  @media (max-width: 640px) {
    .stats {
      grid-template-columns: 1fr;
    }
    .trow {
      grid-template-columns: 1fr 1.5fr 0.8fr;
    }
    .trow > :nth-child(2),
    .trow > :nth-child(5),
    .trow > :nth-child(6) {
      display: none;
    }
  }
</style>

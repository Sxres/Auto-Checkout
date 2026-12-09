<script>
  import { onMount } from 'svelte'
  import Icon from '../../lib/Icon.svelte'
  import PageHead from './PageHead.svelte'
  import { app, refreshMonitoring, resolveAlert } from '../../lib/state.svelte.js'

  const REFRESH_MS = 30_000
  onMount(() => {
    const timer = setInterval(refreshMonitoring, REFRESH_MS)
    return () => clearInterval(timer)
  })

  const mon = $derived(app.monitoring)
  const activeCount = $derived(app.alerts.filter((a) => a.status === 'Active').length)
  const MIN_ALERT_H = 58
  let tbodyEl = $state()
  let tbodyHeight = $state(0)
  let alertPage = $state(0)

  $effect(() => {
    if (!tbodyEl) return
    const measure = () => {
      tbodyHeight = tbodyEl.clientHeight
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(tbodyEl)
    return () => ro.disconnect()
  })

  const alertsPerPage = $derived(tbodyHeight > 0 ? Math.max(3, Math.floor(tbodyHeight / MIN_ALERT_H)) : 5)
  const alertRowH = $derived(
    tbodyHeight > 0 ? Math.min(72, Math.max(MIN_ALERT_H, Math.floor(tbodyHeight / alertsPerPage))) : 62,
  )
  const alertPages = $derived(Math.max(1, Math.ceil(app.alerts.length / alertsPerPage)))
  const visibleAlerts = $derived(app.alerts.slice(alertPage * alertsPerPage, (alertPage + 1) * alertsPerPage))
  const alertPageItems = $derived.by(() => {
    if (alertPages <= 7) return Array.from({ length: alertPages }, (_, i) => i)
    const last = alertPages - 1
    if (alertPage <= 3) return [0, 1, 2, 3, 4, '…', last]
    if (alertPage >= last - 3) return [0, '…', last - 4, last - 3, last - 2, last - 1, last]
    return [0, '…', alertPage - 1, alertPage, alertPage + 1, '…', last]
  })
  $effect(() => {
    if (alertPage >= alertPages) alertPage = alertPages - 1
  })

  const ms = (n) => (n != null ? `${n} ms` : '--')
  const pct = (n) => (n != null ? `${n}%` : '--')

  const kioskBadge = $derived.by(() => {
    const k = mon?.kiosk
    if (k?.online == null || (!k.online && k.lastSeen == null)) return ['No data', 'gray']
    if (!k.online) return ['Offline', 'gray']
    return k.cameraConnected ? ['Online', 'green'] : ['Camera off', 'amber']
  })
  const apiBadge = $derived(
    mon == null ? ['No data', 'gray'] : mon.api.healthy ? ['Healthy', 'green'] : ['Unreachable', 'amber'],
  )
  const MODEL_BADGES = {
    ready: ['Ready', 'green'],
    attention: ['Needs attention', 'amber'],
    offline: ['Offline', 'amber'],
  }
  const modelBadge = $derived(MODEL_BADGES[mon?.model.status] ?? ['No data', 'gray'])

  const cards = $derived([
    {
      title: 'Kiosk & camera',
      sub: mon?.kiosk.name ?? app.kioskName,
      badge: kioskBadge[0],
      tone: kioskBadge[1],
      rows: [
        ['Camera connection', mon?.kiosk.online ? (mon.kiosk.cameraConnected ? 'Connected' : 'Not connected') : '--'],
        ['Checkout failures (24h)', mon?.kiosk.failures24h ?? '--'],
      ],
    },
    {
      title: 'Application API',
      sub: mon?.api.healthy === false ? 'Not responding' : 'Last 15 minutes',
      badge: apiBadge[0],
      tone: apiBadge[1],
      rows: [
        ['Request latency (p95)', ms(mon?.api.latencyMs)],
        ['Request error rate', pct(mon?.api.errorRate)],
      ],
    },
    {
      title: 'Model inference',
      sub: mon?.model.status === 'offline' ? 'Recognition service not reporting' : 'Last 15 minutes',
      badge: modelBadge[0],
      tone: modelBadge[1],
      rows: [
        ['Inference latency (p95)', ms(mon?.model.latencyMs)],
        ['Low-confidence rate', pct(mon?.model.lowConfidenceRate)],
      ],
    },
  ])
</script>

<div class="page">
  <PageHead title="Monitoring" subtitle="System health and recent alerts for the checkout stack.">
    <span class="pill pill-amber alert-count" class:invisible={activeCount === 0}>
      {activeCount} active alert{activeCount === 1 ? '' : 's'}
    </span>
  </PageHead>

  <h2 class="section-title">System health</h2>

  <div class="health-grid">
    {#each cards as c}
      <div class="card health-card">
        <div class="health-head">
          <div class="health-heading">
            <span class="health-title">{c.title}</span>
            <span class="health-sub">{c.sub}</span>
          </div>
          <span class="pill health-badge pill-{c.tone}">{c.badge}</span>
        </div>
        <div class="health-rows">
          {#each c.rows as row}
            <div class="health-row">
              <span class="row-label">{row[0]}</span>
              <span class="row-value tnum">{row[1]}</span>
            </div>
          {/each}
        </div>
      </div>
    {/each}
  </div>

  <div class="card alerts-card">
    <div class="alerts-head">
      <h2 class="alerts-title">Recent alerts</h2>
      <span class="alerts-count tnum">{app.alerts.length} alerts</span>
    </div>
    <p class="alerts-sub">Events from the last 24 hours.</p>

    {#if app.alerts.length > 0}
      <div class="table">
        <div class="trow thead">
          {#each ['Alert', 'Source', 'Detected', 'Status'] as h}
            <span class="th">{h}</span>
          {/each}
        </div>
        <div class="tbody" bind:this={tbodyEl} style="--row-h: {alertRowH}px">
          {#each visibleAlerts as a (a.id)}
            <div class="trow">
              <span class="alert-main">
                <span class="alert-title">{a.title}</span>
                <span class="alert-desc">{a.desc}</span>
              </span>
              <span class="alert-cell">{a.source}</span>
              <span class="alert-cell col-detected">{a.detected}</span>
              {#if a.status === 'Active'}
                <button class="pill pill-amber alert-badge clickable" onclick={() => resolveAlert(a)} title="Mark as resolved">
                  Active
                </button>
              {:else}
                <span class="pill pill-green alert-badge">Resolved</span>
              {/if}
            </div>
          {/each}
        </div>
      </div>
      {#if alertPages > 1}
        <div class="alerts-footer">
          <span class="alerts-range tnum">
            Showing {alertPage * alertsPerPage + 1}–{Math.min(app.alerts.length, (alertPage + 1) * alertsPerPage)} of {app.alerts.length} alerts
          </span>
          <nav class="pagination" aria-label="Alerts pages">
            <button class="page-btn" aria-label="Previous page" disabled={alertPage === 0} onclick={() => (alertPage = alertPage - 1)}>‹</button>
            {#each alertPageItems as item}
              {#if item === '…'}
                <span class="page-ellipsis" aria-hidden="true">…</span>
              {:else}
                <button
                  class="page-btn tnum"
                  class:active={item === alertPage}
                  aria-label="Page {item + 1}"
                  aria-current={item === alertPage ? 'page' : undefined}
                  onclick={() => (alertPage = item)}
                >
                  {item + 1}
                </button>
              {/if}
            {/each}
            <button class="page-btn" aria-label="Next page" disabled={alertPage === alertPages - 1} onclick={() => (alertPage = alertPage + 1)}>›</button>
          </nav>
        </div>
      {/if}
    {:else}
      <div class="empty-state alerts-empty">
        <span class="icon-chip"><Icon name="checkCircle" size={18} /></span>
        <p class="empty-title">No alerts in the last 24 hours.</p>
        <p class="empty-sub">Camera, API, and model events will show up here.</p>
      </div>
    {/if}
  </div>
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
  .alert-count {
    height: 26px;
    padding: 0 13px;
    font-size: 12px;
  }
  .alert-count.invisible {
    visibility: hidden;
  }
  .section-title {
    margin: 0 0 clamp(8px, 1.2vh, 12px);
    font-size: 16px;
    line-height: 1.25;
    font-weight: 700;
    flex-shrink: 0;
  }

  .health-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: clamp(12px, 1.8vw, 22px);
    flex-shrink: 0;
  }
  .health-card {
    display: flex;
    flex-direction: column;
    gap: clamp(12px, 1.8vh, 20px);
    padding: clamp(14px, 1.8vh, 20px) 20px;
  }
  .health-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }
  .health-heading {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .health-title {
    font-size: 16px;
    line-height: 1.3;
    font-weight: 700;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .health-badge {
    height: 24px;
    padding: 0 11px;
    font-size: 11px;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .health-sub {
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .health-rows {
    display: flex;
    flex-direction: column;
    gap: clamp(8px, 1.2vh, 12px);
  }
  .health-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
  }
  .row-label {
    font-size: 13px;
    line-height: 1.35;
    color: var(--muted);
  }
  .row-value {
    font-size: 13px;
    line-height: 1.35;
    font-weight: 700;
    flex-shrink: 0;
  }

  .alerts-card {
    flex: 1;
    min-height: 0;
    margin-top: clamp(12px, 1.8vh, 22px);
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 20px) 22px clamp(12px, 1.6vh, 18px);
    overflow: hidden;
  }
  .alerts-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 16px;
    flex-shrink: 0;
  }
  .alerts-title {
    font-size: 17px;
    line-height: 1.25;
    font-weight: 700;
  }
  .alerts-count {
    font-size: 13px;
    line-height: 1.3;
    color: var(--muted);
  }
  .alerts-sub {
    margin-top: 6px;
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
    flex-shrink: 0;
  }
  .table {
    margin-top: clamp(10px, 1.5vh, 18px);
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .tbody {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .trow {
    display: grid;
    grid-template-columns: 2.6fr 1fr 1fr 110px;
    align-items: center;
    gap: 12px;
    flex: 0 0 auto;
    height: var(--row-h, 62px);
    padding: 6px 0;
  }
  .tbody > .trow + .trow {
    border-top: 1px solid var(--border);
  }
  .thead {
    flex: 0 0 auto;
    height: 28px;
    padding: 0;
    border-bottom: 1px solid var(--border);
  }
  .th {
    font-size: 12px;
    line-height: 1.3;
    color: var(--muted);
  }
  .alert-main {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .alert-title {
    font-size: 13px;
    line-height: 1.35;
    font-weight: 700;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .alert-desc {
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .alert-cell {
    font-size: 13px;
    line-height: 1.35;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .alert-badge {
    height: 26px;
    padding: 0 14px;
    font-size: 12px;
    font-weight: 700;
    justify-self: start;
    white-space: nowrap;
  }
  .alert-badge.clickable {
    cursor: pointer;
    transition: filter 0.12s ease;
  }
  .alert-badge.clickable:hover {
    filter: brightness(0.94);
  }
  .alerts-footer {
    margin-top: auto;
    padding-top: 10px;
    border-top: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-shrink: 0;
  }
  .alerts-range {
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
  }
  .pagination {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .page-btn {
    min-width: 30px;
    height: 30px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid transparent;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: 600;
    line-height: 1.2;
    color: var(--muted);
    transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .page-btn:hover:not(.active) {
    background: var(--chip);
    color: var(--ink);
  }
  .page-btn.active {
    background: var(--accent);
    color: var(--accent-ink);
    border-color: var(--accent);
  }
  .page-btn:disabled {
    opacity: 0.35;
    pointer-events: none;
  }
  .page-ellipsis {
    min-width: 24px;
    height: 30px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    color: var(--muted);
    user-select: none;
  }
  .alerts-empty {
    flex: 1;
    padding: 24px;
  }

  @media (max-width: 820px) {
    .health-grid {
      grid-template-columns: 1fr;
    }
  }
  @media (max-width: 640px) {
    .trow {
      grid-template-columns: 2fr 1fr 90px;
    }
    .col-detected,
    .thead > :nth-child(3) {
      display: none;
    }
  }
</style>

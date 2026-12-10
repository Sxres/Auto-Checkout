<script>
  import Icon from '../../lib/Icon.svelte'
  import ProductArt from '../../lib/ProductArt.svelte'
  import Select from '../../lib/Select.svelte'
  import PageHead from './PageHead.svelte'
  import { app, go, resolveReview, toast } from '../../lib/state.svelte.js'

  let page = $state(0)
  let sortOrder = $state('Newest first')
  let selectedId = $state(app.review[0]?.id ?? null)
  let choiceSku = $state('')
  let saving = $state(false)
  let brokenThumbs = $state({})
  let detailBroken = $state(false)
  let rowsEl = $state()
  let rowsHeight = $state(0)
  // Reviewer's redrawn box (% of the frame, like the model's); null keeps the model's box.
  let drawnBox = $state(null)
  let drawing = $state(null)
  let drawStart = null
  let stageEl = $state()

  const REASON_LABELS = {
    low_confidence: 'Low confidence',
    ambiguous: 'Split scan',
    removed_at_kiosk: 'Removed at kiosk',
    manual: 'Flagged',
  }

  const sortOptions = ['Newest first', 'Oldest first']
  const activeProducts = $derived(app.products.filter((p) => !p.retired))
  const productOptions = $derived(
    activeProducts.map((p) => ({ value: p.sku, label: p.name, meta: p.sku })),
  )

  $effect(() => {
    if (!rowsEl) return
    const measure = () => {
      rowsHeight = rowsEl.clientHeight
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(rowsEl)
    return () => ro.disconnect()
  })

  const ROW_GAP = 8
  const MIN_ITEM_H = 66
  const pageSize = $derived(
    rowsHeight > 0 ? Math.max(3, Math.floor((rowsHeight + ROW_GAP) / (MIN_ITEM_H + ROW_GAP))) : 5,
  )
  const itemRowH = $derived(
    rowsHeight > 0
      ? Math.min(80, Math.max(MIN_ITEM_H, Math.floor((rowsHeight - ROW_GAP * (pageSize - 1)) / pageSize)))
      : 72,
  )

  const sorted = $derived(sortOrder === 'Newest first' ? app.review : [...app.review].reverse())
  const pages = $derived(Math.max(1, Math.ceil(sorted.length / pageSize)))
  const visible = $derived(sorted.slice(page * pageSize, page * pageSize + pageSize))
  const selected = $derived(app.review.find((r) => r.id === selectedId) ?? app.review[0] ?? null)
  const hasBox = $derived(!!(selected?.box && selected.box.w > 0 && selected.box.h > 0))
  const shownBox = $derived(drawing ?? drawnBox ?? (hasBox ? selected.box : null))
  const isConfirmingSuggested = $derived(
    !!(selected?.suggestedSku && choiceSku && choiceSku === selected.suggestedSku),
  )

  $effect(() => {
    if (page >= pages) page = pages - 1
  })
  $effect(() => {
    const id = selected?.id ?? null
    detailBroken = false
    drawnBox = null
    drawing = null
    drawStart = null
    if (!id) {
      choiceSku = ''
      return
    }
    const suggested = selected.suggestedSku
    if (suggested && activeProducts.some((p) => p.sku === suggested)) {
      choiceSku = suggested
    } else {
      choiceSku = activeProducts[0]?.sku ?? ''
    }
  })

  function framePoint(event) {
    const r = stageEl.getBoundingClientRect()
    const clamp = (v) => Math.min(100, Math.max(0, v))
    return { x: clamp(((event.clientX - r.left) / r.width) * 100), y: clamp(((event.clientY - r.top) / r.height) * 100) }
  }

  function startDraw(event) {
    if (saving || event.button !== 0) return
    event.preventDefault()
    stageEl.setPointerCapture(event.pointerId)
    drawStart = framePoint(event)
    drawing = { ...drawStart, w: 0, h: 0 }
  }

  function moveDraw(event) {
    if (!drawStart) return
    const p = framePoint(event)
    drawing = {
      x: Math.min(drawStart.x, p.x),
      y: Math.min(drawStart.y, p.y),
      w: Math.abs(p.x - drawStart.x),
      h: Math.abs(p.y - drawStart.y),
    }
  }

  function endDraw() {
    if (!drawStart) return
    // A click or a tiny drag is not a box; keep the previous one.
    if (drawing && drawing.w >= 1 && drawing.h >= 1) {
      const r = (v) => Math.round(v * 100) / 100
      drawnBox = { x: r(drawing.x), y: r(drawing.y), w: r(drawing.w), h: r(drawing.h) }
    }
    drawStart = null
    drawing = null
  }

  async function noProduct() {
    if (!selected || saving) return
    const target = selected
    saving = true
    try {
      await resolveReview(target, { action: 'no_product' })
      selectedId = app.review[0]?.id ?? null
    } catch (error) {
      toast(error.message ?? 'Could not save scan.')
    } finally {
      saving = false
    }
  }

  function reasonLabel(reason) {
    return REASON_LABELS[reason] ?? 'Low confidence'
  }

  async function save() {
    if (!selected || !choiceSku || saving) return
    const target = selected
    saving = true
    try {
      await resolveReview(target, { action: 'approve', sku: choiceSku, box: drawnBox })
      selectedId = app.review[0]?.id ?? null
    } catch (error) {
      toast(error.message ?? 'Could not save correction.')
    } finally {
      saving = false
    }
  }

  async function dismiss() {
    if (!selected || saving) return
    const target = selected
    saving = true
    try {
      await resolveReview(target, { action: 'dismiss' })
      selectedId = app.review[0]?.id ?? null
    } catch (error) {
      toast(error.message ?? 'Could not dismiss scan.')
    } finally {
      saving = false
    }
  }
</script>

<div class="page">
  <PageHead title="Review queue" subtitle="Give uncertain items a quick human check.">
    <button class="btn-red head-btn" onclick={() => go('manager', 'retraining')}>Retraining</button>
  </PageHead>

  <div class="toolbar">
    <div class="pills">
      <span class="pill pill-amber wait-pill">
        <Icon name="alert" size={13} />
        {app.review.length} waiting for review
      </span>
      <span class="pill pill-green corrected-pill">
        <Icon name="check" size={13} />
        {app.correctedToday} corrected today
      </span>
      {#if app.dataset.scans > 0}
        <span class="pill pill-gray ready-pill tnum">
          <Icon name="refresh" size={12} />
          {app.dataset.scans} ready for retraining
        </span>
      {/if}
    </div>
    <div class="sort-wrap">
      <Select bind:value={sortOrder} options={sortOptions} compact align="right" ariaLabel="Sort review queue" />
    </div>
  </div>

  <div class="grid">
    <!-- Items list -->
    <div class="card list-card">
      <span class="card-title">Items to review</span>
      <span class="list-sub">Select a scan to confirm, correct, or dismiss its detection.</span>

      <div class="rows" bind:this={rowsEl} style="--item-h: {itemRowH}px">
        {#each visible as item (item.id)}
          <button
            class="row"
            class:selected={selected && item.id === selected.id}
            onclick={() => (selectedId = item.id)}
          >
            <span class="thumb">
              {#if item.thumbUrl && !brokenThumbs[item.id]}
                <img
                  class="thumb-img"
                  src={item.thumbUrl}
                  alt=""
                  loading="lazy"
                  onerror={() => (brokenThumbs = { ...brokenThumbs, [item.id]: true })}
                />
              {:else}
                <ProductArt kind={item.art ?? 'box'} size={26} />
              {/if}
            </span>
            <span class="row-info">
              <span class="row-name">{item.label}</span>
              <span class="row-suggested">
                {reasonLabel(item.reason)} · {item.time}
              </span>
            </span>
            <span class="pill pill-amber match-pill tnum">{Number(item.match ?? 0).toFixed(1)}% match</span>
          </button>
        {/each}

        {#if sorted.length === 0}
          <div class="empty-state list-empty">
            <span class="icon-chip"><Icon name="inbox" size={18} /></span>
            <p class="empty-title">All caught up. No scans waiting for review.</p>
            <p class="empty-sub">Low-confidence or removed kiosk scans will land here for a human check.</p>
          </div>
        {/if}
      </div>

      <div class="list-footer">
        <span class="footer-count tnum">Showing {visible.length} of {sorted.length} items</span>
        {#if sorted.length > pageSize}
          <span class="pager">
            <button class="next-btn" onclick={() => (page = (page - 1 + pages) % pages)}>Previous items</button>
            <button class="next-btn" onclick={() => (page = (page + 1) % pages)}>Next items</button>
          </span>
        {/if}
      </div>
    </div>

    <!-- Selected scan -->
    <div class="card detail-card">
      <div class="detail-head">
        <span class="card-title">Selected scan</span>
        {#if selected}
          <span class="pill pill-amber reason-pill">{reasonLabel(selected.reason)}</span>
        {/if}
      </div>
      {#if selected}
        <span class="detail-time">{selected.time} · {selected.kioskName ?? app.kioskName} · {selected.capture}</span>

        <div class="image-area">
          {#if selected.imageUrl && !detailBroken}
            <!-- svelte-ignore a11y_no_static_element_interactions -->
            <div
              class="frame-stage"
              bind:this={stageEl}
              onpointerdown={startDraw}
              onpointermove={moveDraw}
              onpointerup={endDraw}
              onpointercancel={endDraw}
            >
              <img
                class="frame-img"
                src={selected.imageUrl}
                alt="Captured scan {selected.capture}"
                draggable="false"
                onerror={() => (detailBroken = true)}
              />
              {#if shownBox}
                <div
                  class="frame-box"
                  class:edited={drawing || drawnBox}
                  style="left: {shownBox.x}%; top: {shownBox.y}%; width: {shownBox.w}%; height: {shownBox.h}%"
                >
                  <span class="frame-box-tag tnum">
                    {drawing || drawnBox ? 'Your box' : `${Number(selected.match ?? 0).toFixed(0)}%`}
                  </span>
                </div>
              {/if}
            </div>
            <span class="draw-hint">
              Drag on the image to redraw the box tightly around one product.
              {#if drawnBox}
                <button class="link-btn" onclick={() => (drawnBox = null)} disabled={saving}>Reset to model box</button>
              {/if}
            </span>
          {:else}
            <div class="capture-card">
              <ProductArt kind={selected.art ?? 'box'} width={44} height={58} />
            </div>
            <span class="capture-label">Capture {selected.capture}</span>
          {/if}
        </div>

        <span class="field-label">Suggested product</span>
        <div class="suggested-row">
          <span class="suggested-name">{selected.suggested}</span>
          <span class="pill pill-amber detail-match tnum">{Number(selected.match ?? 0).toFixed(1)}% match</span>
        </div>

        <span class="field-label correct-label">Correct product</span>
        <div class="select-wrap">
          <Select
            bind:value={choiceSku}
            options={productOptions}
            placeholder="No active products"
            disabled={productOptions.length === 0 || saving}
            ariaLabel="Correct product"
          />
        </div>

        <div class="action-row">
          <button class="btn-red save-btn" disabled={!choiceSku || saving} onclick={save}>
            {saving ? 'Saving…' : isConfirmingSuggested ? 'Confirm product' : 'Save correction'}
          </button>
          <button
            class="btn-line dismiss-btn"
            disabled={saving}
            onclick={noProduct}
            title="Nothing to sell in this frame (hand, bag, empty counter): teach the model to ignore it"
          >
            No product
          </button>
          <button
            class="btn-line dismiss-btn"
            disabled={saving}
            onclick={dismiss}
            title="Remove false positive without adding to training data"
          >
            Dismiss
          </button>
        </div>

        <div class="info-row">
          <span class="info-icon"><Icon name="info" size={15} /></span>
          <span class="info-text">
            {app.settings.useCorrections
              ? 'Confirmed scans and “No product” frames are queued for the next retraining run. Dismiss keeps nothing.'
              : 'Training from corrections is turned off in Settings.'}
          </span>
        </div>
      {:else}
        <div class="empty-state detail-empty">
          <span class="icon-chip"><Icon name="scan" size={18} /></span>
          <p class="empty-title">Select a scan from the list to review it.</p>
        </div>
      {/if}
    </div>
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
  .head-btn {
    height: 40px;
    padding: 0 18px;
    font-size: 12px;
  }

  .toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
    margin-bottom: clamp(10px, 1.6vh, 18px);
    flex-shrink: 0;
  }
  .pills {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
  }
  .wait-pill,
  .corrected-pill,
  .ready-pill {
    height: 26px;
    padding: 0 13px;
    font-size: 12px;
    gap: 6px;
  }
  .sort-wrap {
    width: 146px;
    height: 34px;
  }

  .grid {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(320px, 440px);
    gap: clamp(14px, 2vw, 24px);
    align-items: stretch;
  }

  .card-title {
    font-size: 13px;
    line-height: 1.3;
    font-weight: 600;
  }

  .list-card {
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 19px) 16px clamp(12px, 1.6vh, 18px);
    overflow: hidden;
  }
  .list-card .card-title {
    margin-left: 9px;
  }
  .list-sub {
    margin: 5px 0 0 9px;
    font-size: 11.5px;
    line-height: 1.35;
    color: var(--muted);
  }
  .rows {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: clamp(12px, 1.6vh, 18px);
  }
  .row {
    width: 100%;
    flex: 0 0 auto;
    height: var(--item-h, 72px);
    padding: 0 16px;
    display: flex;
    align-items: center;
    gap: 14px;
    border-radius: 10px;
    background: var(--surface);
    text-align: left;
    transition: background-color 0.15s ease;
  }
  .row:hover:not(.selected) {
    background: var(--bg);
  }
  .row.selected {
    background: var(--chip);
  }
  .thumb {
    width: clamp(44px, 5.4vh, 52px);
    height: clamp(44px, 5.4vh, 52px);
    flex-shrink: 0;
    border-radius: 8px;
    background: var(--chip);
    border: 1px solid var(--border);
    color: var(--ink);
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
  }
  .thumb-img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .row.selected .thumb {
    background: var(--surface);
  }
  .row-info {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
    flex: 1;
  }
  .row-name {
    font-size: 13px;
    line-height: 1.35;
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-suggested {
    font-size: 11.5px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .match-pill {
    flex-shrink: 0;
    min-width: 96px;
    padding: 0 11px;
    height: 26px;
    font-size: 11px;
  }
  .list-empty {
    flex: 1;
  }
  .list-footer {
    margin-top: auto;
    padding: clamp(10px, 1.4vh, 14px) 8px 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-shrink: 0;
  }
  .footer-count {
    font-size: 11.5px;
    line-height: 1.35;
    color: var(--muted);
  }
  .pager {
    display: flex;
    gap: 14px;
  }
  .next-btn {
    font-size: 11.5px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--muted);
  }
  .next-btn:hover {
    color: var(--ink);
    text-decoration: underline;
  }

  .detail-card {
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 20px) 22px;
    overflow: hidden;
  }
  .detail-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-shrink: 0;
  }
  .reason-pill {
    height: 22px;
    padding: 0 9px;
    font-size: 10.5px;
  }
  .detail-time {
    margin-top: 5px;
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
    flex-shrink: 0;
  }
  .image-area {
    flex: 1;
    min-height: 120px;
    max-height: clamp(170px, 28vh, 280px); /* room to redraw the box */
    margin-top: clamp(8px, 1.3vh, 16px);
    padding: 10px;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 10px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    overflow: hidden;
  }
  .frame-stage {
    position: relative;
    display: inline-flex;
    min-height: 0;
    max-width: 100%;
    max-height: 100%;
    border-radius: 7px;
    overflow: hidden;
    box-shadow: var(--shadow-sm);
  }
  .frame-img {
    display: block;
    max-width: 100%;
    max-height: 100%;
    width: auto;
    height: auto;
    object-fit: contain;
  }
  .frame-box {
    position: absolute;
    border: 2px solid var(--accent);
    border-radius: 6px;
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.25);
    pointer-events: none;
  }
  .frame-stage {
    cursor: crosshair;
    touch-action: none;
    user-select: none;
  }
  .frame-box.edited {
    border-style: dashed;
  }
  .draw-hint {
    margin-top: 6px;
    font-size: 11px;
    color: var(--muted);
    text-align: center;
  }
  .link-btn {
    border: none;
    background: none;
    padding: 0 0 0 4px;
    font: inherit;
    color: var(--accent);
    text-decoration: underline;
    cursor: pointer;
  }
  .frame-box-tag {
    position: absolute;
    top: -1px;
    left: -1px;
    padding: 1px 6px;
    border-radius: 4px 0 5px 0;
    background: var(--accent);
    color: var(--accent-ink);
    font-size: 10px;
    line-height: 1.3;
    font-weight: 500;
  }
  .capture-card {
    flex: 1;
    min-height: 0;
    aspect-ratio: 148 / 158;
    max-height: 146px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--ink);
  }
  .capture-label {
    font-size: 11px;
    line-height: 1.3;
    letter-spacing: 0.5px;
    text-transform: uppercase;
    color: var(--muted);
    flex-shrink: 0;
  }
  .field-label {
    margin-top: clamp(10px, 1.5vh, 18px);
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
    flex-shrink: 0;
  }
  .suggested-row {
    margin-top: 6px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-shrink: 0;
  }
  .suggested-name {
    font-size: 14px;
    line-height: 1.35;
    font-weight: 600;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .detail-match {
    flex-shrink: 0;
    height: 26px;
    padding: 0 12px;
    font-size: 11px;
  }
  .correct-label {
    margin-top: clamp(10px, 1.4vh, 14px);
  }
  .select-wrap {
    position: relative;
    margin-top: 8px;
    height: clamp(38px, 4.6vh, 44px);
    flex-shrink: 0;
  }
  .action-row {
    margin-top: clamp(12px, 1.6vh, 18px);
    display: flex;
    gap: 10px;
    flex-shrink: 0;
  }
  .save-btn {
    flex: 1;
    height: clamp(38px, 4.6vh, 44px);
    font-size: 13px;
  }
  .dismiss-btn {
    height: clamp(38px, 4.6vh, 44px);
    padding: 0 16px;
    font-size: 12.5px;
    flex-shrink: 0;
  }
  .info-row {
    margin-top: clamp(10px, 1.4vh, 16px);
    display: flex;
    align-items: flex-start;
    gap: 10px;
    flex-shrink: 0;
  }
  .info-icon {
    display: flex;
    color: var(--muted);
    margin-top: 1px;
    flex-shrink: 0;
  }
  .info-text {
    font-size: 11px;
    line-height: 1.45;
    color: var(--muted);
  }
  .detail-empty {
    flex: 1;
  }

  @media (max-width: 820px) {
    .grid {
      grid-template-columns: 1fr;
    }
  }
</style>

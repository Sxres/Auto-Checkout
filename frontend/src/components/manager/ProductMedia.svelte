<script>
  import { onMount } from 'svelte'
  import Icon from '../../lib/Icon.svelte'
  import Select from '../../lib/Select.svelte'
  import {
    listCaptures,
    getCachedCaptures,
    captureImageUrl,
    fetchCaptureBox,
    framesSupported,
    preloadImage,
    THUMB_WIDTH,
  } from '../../lib/capture.js'

  let { sku } = $props()

  function sortCaptures(rows) {
    return [...rows].sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
  }

  function defaultSelectedId(rows) {
    const withFrames = rows.find((c) => c.images.length > 0)
    return (withFrames ?? rows[0])?.capture_id ?? null
  }

  let captures = $state([])
  let loading = $state(false)
  let loadError = $state('')
  let selectedId = $state(null)
  let index = $state(0)
  let strip = $state()
  let stripReady = $state(false)
  let heroImg = $state()
  let box = $state(null) // annotator box for the current frame, YOLO-normalized
  let dims = $state(null) // the hero frame's natural size, for the box overlay's viewBox

  let selected = $derived(captures.find((c) => c.capture_id === selectedId) ?? null)
  let images = $derived(selected?.images ?? [])
  let current = $derived(images[index] ?? null)
  let note = $derived.by(() => {
    if (!selected) return { title: 'No captures yet', sub: 'Start a guided session to record this product.' }
    if (selected.kind === 'swipe') return { title: 'No frames for swipe clips', sub: 'Swipe clips are scored whole, so no frames are saved.' }
    if (selected.status !== 'ready') return { title: 'Frames aren’t ready yet', sub: 'They appear here when annotation finishes.' }
    if (!framesSupported) return { title: 'Frame previews need the capture API', sub: 'The in-browser demo doesn’t store frame images.' }
    return { title: 'No labelled frames', sub: 'The annotator found no product boxes in this capture.' }
  })

  async function load({ fresh = false } = {}) {
    const cached = !fresh ? getCachedCaptures(sku) : null
    if (cached) {
      captures = sortCaptures(cached)
      if (!captures.some((c) => c.capture_id === selectedId)) {
        selectedId = defaultSelectedId(captures)
        index = 0
      } else if (index >= images.length) {
        index = 0
      }
      loading = false
      loadError = ''
      return
    }
    loading = true
    loadError = ''
    try {
      const rows = await listCaptures(sku, { fresh })
      captures = sortCaptures(rows)
      if (!captures.some((c) => c.capture_id === selectedId)) {
        selectedId = defaultSelectedId(captures)
        index = 0
      } else if (index >= images.length) {
        index = 0
      }
    } catch (error) {
      loadError = error.message
    } finally {
      loading = false
    }
  }

  function selectCapture(id) {
    selectedId = id
    index = 0
  }

  function step(delta) {
    const next = index + delta
    if (next >= 0 && next < images.length) index = next
  }

  function captureLabel(capture) {
    const kind = capture.kind[0].toUpperCase() + capture.kind.slice(1)
    const detail = capture.images.length ? `${capture.images.length} frames` : capture.status.replace('_', ' ')
    return `${kind} · ${formatDate(capture.created_at)} · ${detail}`
  }

  function formatDate(iso) {
    if (!iso) return '--'
    return new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  }

  let captureOptions = $derived(captures.map((c) => ({ value: c.capture_id, label: captureLabel(c) })))

  $effect(() => {
    if (!images.length) return
    const onKey = (event) => {
      if (
        event.target instanceof HTMLSelectElement ||
        event.target?.closest?.('[role="combobox"], [role="listbox"]') ||
        document.querySelector('[role="listbox"]')
      ) {
        return
      }
      if (event.key === 'ArrowLeft') step(-1)
      else if (event.key === 'ArrowRight') step(1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  $effect(() => {
    if (!strip || !current) return
    const thumb = strip.children[index]
    if (thumb) strip.scrollTo({ left: thumb.offsetLeft - strip.clientWidth / 2 + thumb.clientWidth / 2, behavior: 'smooth' })
  })

  $effect(() => {
    if (!selected || !current) {
      stripReady = false
      return
    }
    // Let the active preview image load first before filmstrip thumbnails compete for connections.
    if (heroImg?.complete && heroImg.naturalWidth > 0) {
      stripReady = true
      return
    }
    stripReady = false
    const fallback = setTimeout(() => {
      stripReady = true
    }, 220)
    return () => clearTimeout(fallback)
  })

  $effect(() => {
    if (!selected || !images.length || !framesSupported) return
    const offsets = [1, 2, -1, 3, 4, -2]
    for (const offset of offsets) {
      const target = index + offset
      if (target < 0 || target >= images.length) continue
      const priority = Math.abs(offset) === 1 ? 'high' : 'low'
      preloadImage(captureImageUrl(selected.capture_id, images[target]), { priority })
    }
  })

  $effect(() => {
    box = null
    if (!selected || !current) return
    let live = true
    fetchCaptureBox(selected.capture_id, current).then((b) => {
      if (live) box = b
    })
    return () => (live = false)
  })

  function heroLoaded() {
    dims = { w: heroImg.naturalWidth, h: heroImg.naturalHeight }
    stripReady = true
  }

  onMount(() => {
    load()
  })
</script>

<section class="media" aria-label="Captured frames">
  <div class="media-head">
    <span class="media-title">Captured frames</span>
    <div class="media-tools">
      {#if captures.length}
        <span class="media-select">
          <Select
            value={selectedId}
            options={captureOptions}
            compact
            align="right"
            menuMinWidth={260}
            ariaLabel="Capture"
            onchange={(id) => selectCapture(id)}
          />
        </span>
      {/if}
      <button class="btn-line media-refresh" onclick={() => load({ fresh: true })} disabled={loading}>
        <Icon name="refresh" size={13} /> Refresh
      </button>
    </div>
  </div>

  {#if loading}
    <p class="media-note">Loading captures…</p>
  {:else if loadError}
    <div class="empty-state">
      <span class="icon-chip"><Icon name="alert" size={18} /></span>
      <p class="empty-title">Could not load captures</p>
      <p class="empty-sub">{loadError}</p>
      <button class="btn-line" onclick={() => load({ fresh: true })}>Retry</button>
    </div>
  {:else if captures.length === 0}
    <div class="empty-state">
      <span class="icon-chip"><Icon name="image" size={18} /></span>
      <p class="empty-title">No captures yet</p>
      <p class="empty-sub">Start a guided session to record this product.</p>
    </div>
  {:else if current}
    <div class="preview">
      <img
        bind:this={heroImg}
        class="preview-img"
        src={captureImageUrl(selected.capture_id, current)}
        alt="Frame {current}"
        fetchpriority="high"
        decoding="async"
        onload={heroLoaded}
        onerror={() => (stripReady = true)}
      />
      {#if box && dims}
        <!-- Same viewBox + meet as the image's object-fit: contain, so the box lines up with the letterboxed frame. -->
        <svg class="preview-box" viewBox="0 0 {dims.w} {dims.h}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
          <rect
            x={(box.cx - box.w / 2) * dims.w}
            y={(box.cy - box.h / 2) * dims.h}
            width={box.w * dims.w}
            height={box.h * dims.h}
          />
        </svg>
      {/if}
      <button class="nav prev" disabled={index === 0} onclick={() => step(-1)} aria-label="Previous frame">
        <span class="flip"><Icon name="chevronRight" size={18} /></span>
      </button>
      <button class="nav next" disabled={index === images.length - 1} onclick={() => step(1)} aria-label="Next frame">
        <Icon name="chevronRight" size={18} />
      </button>
    </div>
    <div class="preview-bar">
      <span class="frame-name">{current}</span>
      <span class="frame-count tnum">{index + 1} / {images.length}</span>
    </div>
    <div class="strip" bind:this={strip}>
      {#each images as name, i (name)}
        <button class="strip-thumb" class:active={i === index} onclick={() => (index = i)} aria-label="Frame {name}" aria-current={i === index}>
          {#if stripReady}
            <img
              src={captureImageUrl(selected.capture_id, name, { width: THUMB_WIDTH })}
              alt=""
              loading="lazy"
              fetchpriority="low"
              decoding="async"
            />
          {/if}
        </button>
      {/each}
    </div>
  {:else}
    <div class="empty-state">
      <span class="icon-chip"><Icon name="image" size={18} /></span>
      <p class="empty-title">{note.title}</p>
      <p class="empty-sub">{note.sub}</p>
    </div>
  {/if}
</section>

<style>
  .media {
    margin-top: 18px;
    border-top: 1px solid var(--border);
    padding-top: 14px;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .media-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 10px;
    flex-shrink: 0;
  }
  .media-title {
    font-size: 13px;
    font-weight: 700;
    color: var(--ink);
  }
  .media-tools {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .media-select {
    position: relative;
    display: inline-flex;
    min-width: 0;
    width: min(300px, 42vw);
    height: 34px;
  }
  .media-refresh {
    height: 34px;
    padding: 0 12px;
    font-size: 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }
  .media-note {
    font-size: 12.5px;
    color: var(--muted);
    padding: 8px 0;
    flex-shrink: 0;
  }
  .media > .empty-state {
    flex: 1;
  }
  .preview {
    position: relative;
    width: 100%;
    flex: 1;
    min-height: 0;
    background: #000;
    border-radius: 12px;
    overflow: hidden;
  }
  .preview-img {
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
  }
  .preview-box {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }
  .preview-box rect {
    fill: color-mix(in srgb, var(--accent) 12%, transparent);
    stroke: var(--accent);
    stroke-width: 2;
    vector-effect: non-scaling-stroke;
  }
  .nav {
    position: absolute;
    top: 50%;
    translate: 0 -50%;
    width: 36px;
    height: 36px;
    border: none;
    border-radius: 50%;
    background: rgb(0 0 0 / 0.55);
    color: #fff;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
  }
  .nav:hover:not(:disabled) {
    background: rgb(0 0 0 / 0.75);
  }
  .nav:disabled {
    opacity: 0.3;
    cursor: default;
  }
  .nav.prev {
    left: 10px;
  }
  .nav.next {
    right: 10px;
  }
  .flip {
    display: inline-flex;
    transform: rotate(180deg);
  }
  .preview-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    padding: 8px 2px;
    flex-shrink: 0;
  }
  .frame-name {
    font-size: 12px;
    color: var(--muted);
    font-family: var(--mono);
  }
  .frame-count {
    font-size: 12.5px;
    color: var(--muted);
  }
  .strip {
    position: relative;
    display: flex;
    gap: 6px;
    width: 100%;
    overflow-x: auto;
    padding: 4px 2px 8px;
    scrollbar-width: thin;
    flex-shrink: 0;
  }
  .strip-thumb {
    flex: 0 0 auto;
    width: 96px;
    aspect-ratio: 16 / 9;
    padding: 0;
    border: 2px solid transparent;
    border-radius: 8px;
    overflow: hidden;
    cursor: pointer;
    background: var(--chip);
    opacity: 0.65;
  }
  .strip-thumb:hover {
    opacity: 1;
  }
  .strip-thumb.active {
    border-color: var(--red);
    opacity: 1;
  }
  .strip-thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
</style>
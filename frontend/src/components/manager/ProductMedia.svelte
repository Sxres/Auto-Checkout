<script>
  import { onMount } from 'svelte'
  import Icon from '../../lib/Icon.svelte'
  import { listCaptures, captureImageUrl, framesSupported } from '../../lib/capture.js'

  let { sku } = $props()

  let captures = $state([])
  let loading = $state(true)
  let loadError = $state('')
  let selectedId = $state(null)
  let index = $state(0)
  let strip = $state()

  let selected = $derived(captures.find((c) => c.capture_id === selectedId) ?? null)
  let images = $derived(selected?.images ?? [])
  let current = $derived(images[index] ?? null)
  let note = $derived.by(() => {
    if (!selected) return { title: 'No captures yet', sub: 'Start a guided session to record this product.' }
    if (selected.kind === 'swipe') return { title: 'No frames for swipe clips', sub: 'Swipe clips are scored whole — no frames are saved.' }
    if (selected.status !== 'ready') return { title: 'Frames aren’t ready yet', sub: 'They appear here when annotation finishes.' }
    if (!framesSupported) return { title: 'Frame previews need the capture API', sub: 'The in-browser demo doesn’t store frame images.' }
    return { title: 'No labelled frames', sub: 'The annotator found no product boxes in this capture.' }
  })

  async function load() {
    loading = true
    loadError = ''
    try {
      const rows = await listCaptures(sku)
      captures = rows.sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
      if (!captures.some((c) => c.capture_id === selectedId)) {
        const withFrames = captures.find((c) => c.images.length > 0)
        selectedId = (withFrames ?? captures[0])?.capture_id ?? null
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
    if (!iso) return '—'
    return new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  }

  $effect(() => {
    if (!images.length) return
    const onKey = (event) => {
      if (event.target instanceof HTMLSelectElement) return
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

  onMount(load)
</script>

<section class="media" aria-label="Captured frames">
  <div class="media-head">
    <span class="media-title">Captured frames</span>
    <div class="media-tools">
      {#if captures.length}
        <span class="media-select">
          <select class="field" aria-label="Capture" value={selectedId} onchange={(event) => selectCapture(event.currentTarget.value)}>
            {#each captures as c (c.capture_id)}
              <option value={c.capture_id}>{captureLabel(c)}</option>
            {/each}
          </select>
          <span class="select-chev"><Icon name="chevronDown" size={15} /></span>
        </span>
      {/if}
      <button class="btn-line media-refresh" onclick={load} disabled={loading}>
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
      <button class="btn-line" onclick={load}>Retry</button>
    </div>
  {:else if captures.length === 0}
    <div class="empty-state">
      <span class="icon-chip"><Icon name="image" size={18} /></span>
      <p class="empty-title">No captures yet</p>
      <p class="empty-sub">Start a guided session to record this product.</p>
    </div>
  {:else if current}
    <div class="preview">
      <img class="preview-img" src={captureImageUrl(selected.capture_id, current)} alt="Frame {current}" />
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
          <img src={captureImageUrl(selected.capture_id, name)} alt="" loading="lazy" />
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
  }
  .media-select select {
    appearance: none;
    height: 34px;
    padding-right: 30px;
    font-size: 12.5px;
    max-width: 300px;
    text-overflow: ellipsis;
  }
  .select-chev {
    position: absolute;
    right: 9px;
    top: 50%;
    translate: 0 -50%;
    pointer-events: none;
    color: var(--muted);
    display: inline-flex;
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
    background: none;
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
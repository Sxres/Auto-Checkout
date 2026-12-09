<script>
  import { onMount } from 'svelte'
  import Icon from '../../lib/Icon.svelte'
  import PageHead from './PageHead.svelte'
  import { app, go, startTraining, refreshTraining, refreshDataset, promoteVersion } from '../../lib/state.svelte.js'

  const SEEDS = 3 // ml/scripts/retrain.py trains seeds 0, 1, 2
  const live = $derived(app.versions.find((v) => v.status === 'Live'))
  const run = $derived(app.training)
  const running = $derived(run?.state === 'running')
  const result = $derived(run?.state === 'done' ? app.versions.find((v) => v.v === run.version) : null)
  const progress = $derived(running && run.epochs ? (run.seed + run.epoch / run.epochs) / SEEDS : 0)
  let showAll = $state(false)
  const shown = $derived(showAll ? app.versions : app.versions.slice(0, 3))
  // Two-step "Roll back": the first click arms the row, the second (within 4 s) switches the live model.
  let armed = $state(null)
  let promoting = $state(false)
  let armTimer

  async function rollBack(v) {
    if (armed !== v.v) {
      armed = v.v
      clearTimeout(armTimer)
      armTimer = setTimeout(() => (armed = null), 4000)
      return
    }
    clearTimeout(armTimer)
    armed = null
    promoting = true
    await promoteVersion(v.v)
    promoting = false
  }
  const canTrain = $derived(app.products.length > 0)

  const steps = [
    { title: 'Choose your images', desc: 'Ready product captures and approved reviews' },
    { title: 'Train a new version', desc: 'Your current version stays live during training.' },
    { title: 'Test and publish', desc: 'Goes live only if it passes the swipe test.' },
  ]

  function stepState(i) {
    if (i === 0) return true
    if (i === 1) return running || !!result
    return result?.status === 'Live'
  }

  onMount(() => {
    refreshTraining()
    refreshDataset()
  })
</script>

<div class="page">
  <PageHead title="Retraining" subtitle="Improve recognition with reviewed scans and product photos.">
    <button class="btn-red head-btn" onclick={() => go('manager', 'review')}>Review queue</button>
  </PageHead>

  <div class="grid">
    <div class="col-left">
      <!-- Prepare a new version -->
      <div class="card prep-card">
        <h2 class="prep-title">Ready for a refresh</h2>
        <p class="prep-sub">Prepare a new version in three simple steps.</p>

        <div class="steps">
          {#each steps as s, i}
            <div class="step">
              <span class="step-circle {stepState(i) ? 'on' : ''}">{i + 1}</span>
              <div class="step-text">
                <span class="step-title">{s.title}</span>
                <span class="step-desc">{s.desc}</span>
              </div>
            </div>
          {/each}
        </div>

        <div class="dataset">
          <div class="dataset-info">
            <span class="dataset-label">
              {#if running}TRAINING · SEED {run.seed == null ? 1 : run.seed + 1} OF {SEEDS}
              {:else if run?.state === 'failed'}TRAINING FAILED
              {:else if result}{result.status === 'Refused' ? 'REFUSED BY THE SWIPE TEST' : 'PUBLISHED'}
              {:else}{canTrain ? 'DATASET READY' : 'DATASET EMPTY'}{/if}
            </span>
            <span class="dataset-value" title={result?.reasons.join('; ') || run?.log?.at(-1) || ''}>
              {#if running}
                {run.epoch ? `Epoch ${run.epoch} of up to ${run.epochs}` : run.version ? 'Preparing the dataset…' : 'Starting the training machine…'}
              {:else if run?.state === 'failed'}
                {run.log.at(-1) ?? 'See the training VM’s serial console.'}
              {:else if result?.status === 'Refused'}
                {result.v} · {result.rate} recognition · {result.reasons.join('; ')}
              {:else if result}
                {result.v} · {result.images} images · {result.rate} recognition
              {:else}
                {app.products.length} {app.products.length === 1 ? 'product' : 'products'}{app.dataset.scans > 0 ? ` · ${app.dataset.scans} reviewed ${app.dataset.scans === 1 ? 'scan' : 'scans'}` : ''}
              {/if}
            </span>
            {#if result}
              <div class="train-progress {result.status === 'Refused' ? 'refused' : 'done'}"></div>
            {:else if running}
              <div class="train-progress" style="transform: scaleX({progress})"></div>
            {/if}
          </div>
          <button class="btn-red train-btn" disabled={running || !canTrain} onclick={startTraining}>
            {#if running}Training… {Math.round(progress * 100)}%{:else}{canTrain ? 'Start training' : 'Dataset empty'}{/if}
          </button>
        </div>
      </div>

      <!-- Training history -->
      <div class="card history-card">
        <div class="history-head">
          <h2 class="history-title">Training history</h2>
          <span class="history-count tnum">{app.versions.length} versions</span>
        </div>

        {#if app.versions.length > 0}
          <div class="table" class:scroll={showAll}>
            <div class="trow thead">
              {#each ['Version', 'Created', 'Images', 'Recognition', 'Status', ''] as h}
                <span class="th">{h}</span>
              {/each}
            </div>
            {#each shown as v}
              <div class="trow" title={v.reasons.join('; ')}>
                <span class="hist-cell strong tnum">{v.v}</span>
                <span class="hist-cell">{v.created}</span>
                <span class="hist-cell tnum">{v.images}</span>
                <span class="hist-cell tnum">{v.rate}</span>
                <span class="pill hist-pill {v.status === 'Live' ? 'pill-green' : 'pill-gray'}">
                  {#if v.status === 'Live'}<span class="dot"></span>{/if}{v.status}
                </span>
                {#if v.status === 'Archived'}
                  <button
                    class="btn-line rollback-btn"
                    class:armed={armed === v.v}
                    disabled={promoting || running}
                    title={running ? 'Wait for the current retrain to finish' : `Make ${v.v} the live model`}
                    onclick={() => rollBack(v)}
                  >
                    {armed === v.v ? 'Confirm' : 'Roll back'}
                  </button>
                {:else}
                  <span></span>
                {/if}
              </div>
            {/each}
          </div>
          {#if app.versions.length > 3}
            <button class="hist-more link-btn tnum" onclick={() => (showAll = !showAll)}>
              {showAll ? 'Show latest 3' : `Show all ${app.versions.length} versions`}
            </button>
          {/if}
        {:else}
          <div class="empty-state history-empty">
            <span class="icon-chip"><Icon name="refresh" size={18} /></span>
            <p class="empty-title">No training runs yet.</p>
            <p class="empty-sub">Trained versions will appear here.</p>
          </div>
        {/if}
      </div>
    </div>

    <div class="col-right">
      <!-- Current live version -->
      <div class="card live-card">
        <div class="live-head">
          <span class="live-title">Current live version</span>
          <span class="pill live-pill {live ? 'pill-green' : 'pill-gray'}">
            {#if live}<span class="dot"></span>{/if}{live ? 'Live' : 'None'}
          </span>
        </div>
        <span class="live-v tnum">{live?.v ?? '--'}</span>
        <div class="live-rows">
          <div class="live-row">
            <span class="live-row-label">Recognition rate</span>
            <span class="live-row-value tnum">{live?.rate ?? '--'}</span>
          </div>
          <div class="live-row">
            <span class="live-row-label">Last trained</span>
            <span class="live-row-value">{live?.created ?? '--'}</span>
          </div>
        </div>
        <div class="live-foot">
          <div class="divider"></div>
          <span class="live-note">{live ? 'Your kiosk is using this version.' : 'A version goes live when it passes the swipe test.'}</span>
        </div>
      </div>

      <!-- Coverage tip -->
      <div class="card tip-card">
        <h2 class="tip-title">More images, better coverage</h2>
        <div class="tip-row">
          <span class="tip-icon"><Icon name="image" size={20} /></span>
          <span class="tip-text">Add different angles and lighting.</span>
        </div>
        <button
          class="btn-line tip-btn"
          onclick={() => {
            app.catalogImagesRequest++
            go('manager', 'catalog')
          }}
        >
          Add training images
        </button>
      </div>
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

  .grid {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(280px, 360px);
    gap: clamp(14px, 2vw, 24px);
    align-items: stretch;
  }
  .col-left,
  .col-right {
    display: flex;
    flex-direction: column;
    gap: clamp(12px, 1.8vh, 20px);
    min-width: 0;
    min-height: 0;
  }

  .prep-card {
    flex: 1.15;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 2vh, 20px) 22px;
    overflow: hidden;
  }
  .prep-title {
    font-size: 17px;
    line-height: 1.25;
    font-weight: 700;
  }
  .prep-sub {
    margin-top: 6px;
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
  }
  .steps {
    flex: 1;
    min-height: 0;
    margin: clamp(8px, 1.4vh, 16px) 0;
    display: flex;
    flex-direction: column;
    justify-content: space-evenly;
    gap: clamp(8px, 1.4vh, 18px);
  }
  .step {
    display: flex;
    align-items: center;
    gap: 16px;
  }
  .step-circle {
    width: clamp(32px, 4.2vh, 38px);
    height: clamp(32px, 4.2vh, 38px);
    flex-shrink: 0;
    border-radius: 50%;
    background: var(--chip);
    color: var(--ink);
    font-size: 13px;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: background 0.25s ease, color 0.25s ease;
  }
  .step-circle.on {
    background: var(--green-bg);
    color: var(--green);
  }
  .step-text {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }
  .step-title {
    font-size: 13px;
    line-height: 1.3;
    font-weight: 700;
  }
  .step-desc {
    font-size: 11.5px;
    line-height: 1.35;
    color: var(--muted);
  }
  .dataset {
    margin-top: auto;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: clamp(12px, 1.6vh, 18px) 20px;
    background: var(--bg);
    border-radius: 10px;
  }
  .dataset-info {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
    flex: 1;
  }
  .dataset-label {
    font-size: 11px;
    line-height: 1.3;
    letter-spacing: 0.8px;
    font-weight: 600;
    color: var(--muted);
  }
  .dataset-value {
    font-size: 14px;
    line-height: 1.35;
    font-weight: 700;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .train-progress {
    width: 100%;
    max-width: 260px;
    height: 3px;
    border-radius: 2px;
    background: var(--accent);
    transform: scaleX(0);
    transform-origin: left center;
    transition: transform 0.15s linear;
  }
  .train-progress.done {
    transform: scaleX(1);
    background: var(--green);
  }
  .train-progress.refused {
    transform: scaleX(1);
    background: var(--amber);
  }
  .train-btn {
    width: 176px;
    height: clamp(36px, 4.6vh, 42px);
    font-size: 13px;
    flex-shrink: 0;
  }

  .live-card {
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 2vh, 20px) 22px;
    gap: clamp(12px, 1.8vh, 18px);
  }
  .live-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .live-title {
    font-size: 13px;
    line-height: 1.3;
    font-weight: 700;
  }
  .live-pill {
    height: 24px;
    padding: 0 14px;
    font-size: 11px;
  }
  .live-v {
    font-size: clamp(20px, 2.4vh, 24px);
    line-height: 1.25;
    font-weight: 700;
    letter-spacing: -0.3px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .live-rows {
    display: flex;
    flex-direction: column;
    gap: clamp(8px, 1.4vh, 14px);
  }
  .live-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }
  .live-row-label {
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
  }
  .live-row-value {
    font-size: 13px;
    line-height: 1.35;
    font-weight: 700;
  }
  .live-foot {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .live-note {
    font-size: 11px;
    line-height: 1.4;
    color: var(--muted);
  }

  .tip-card {
    display: flex;
    flex-direction: column;
    gap: clamp(10px, 1.5vh, 14px);
    padding: clamp(14px, 2vh, 20px) 22px;
  }
  .tip-title {
    font-size: 16px;
    line-height: 1.25;
    font-weight: 700;
  }
  .tip-row {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .tip-icon {
    display: flex;
    color: var(--green);
    flex-shrink: 0;
  }
  .tip-text {
    font-size: 12px;
    line-height: 1.3;
    color: var(--ink);
  }
  .tip-btn {
    width: 100%;
    height: clamp(34px, 4.2vh, 38px);
    font-size: 13px;
  }

  .history-card {
    flex: 0.85;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 1.8vh, 18px) 22px 12px;
    overflow: hidden;
  }
  .history-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 16px;
    flex-shrink: 0;
  }
  .history-title {
    font-size: 16px;
    line-height: 1.25;
    font-weight: 700;
  }
  .history-count {
    font-size: 12px;
    line-height: 1.3;
    color: var(--muted);
  }
  .table {
    margin-top: clamp(10px, 1.4vh, 18px);
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .trow {
    display: grid;
    grid-template-columns: 1fr 1.05fr 1.05fr 0.95fr 110px 84px;
    align-items: center;
    gap: 12px;
    flex: 1;
    min-height: 32px;
    max-height: 44px;
  }
  .trow + .trow {
    border-top: 1px solid var(--border);
  }
  .thead {
    flex: 0 0 auto;
    min-height: 0;
    height: 28px;
    border-bottom: 1px solid var(--border);
  }
  .th {
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
  }
  .hist-cell {
    font-size: 13px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hist-cell.strong {
    font-weight: 700;
    color: var(--ink);
  }
  .hist-pill {
    width: 100px;
    height: 24px;
    font-size: 11px;
    font-weight: 700;
  }
  .table.scroll {
    overflow-y: auto;
  }
  .table.scroll .trow {
    flex: 0 0 40px;
  }
  .rollback-btn {
    height: 26px;
    padding: 0 10px;
    font-size: 11px;
  }
  .rollback-btn.armed {
    border-color: var(--accent);
    color: var(--accent);
  }
  .link-btn {
    border: none;
    background: none;
    text-align: left;
    text-decoration: underline;
    cursor: pointer;
  }
  .hist-more {
    margin-top: auto;
    padding-top: 8px;
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
    flex-shrink: 0;
  }
  .history-empty {
    flex: 1;
    padding: 16px 24px;
  }

  @media (max-width: 860px) {
    .grid {
      grid-template-columns: 1fr;
    }
  }
  @media (max-width: 640px) {
    .trow {
      grid-template-columns: 1fr 1fr 100px 84px;
    }
    .trow > :nth-child(3),
    .trow > :nth-child(4) {
      display: none;
    }
    .dataset {
      flex-direction: column;
      align-items: stretch;
    }
    .train-btn {
      width: 100%;
    }
  }
</style>

<script>
  import { fade, fly } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import Icon from '../../lib/Icon.svelte'
  import ThemePicker from '../../lib/ThemePicker.svelte'
  import {
    app,
    go,
    startCheckout,
    refreshMonitoring,
    refreshOverview,
    refreshReviewQueue,
  } from '../../lib/state.svelte.js'
  import Overview from './Overview.svelte'
  import ReviewQueue from './ReviewQueue.svelte'
  import Catalog from './Catalog.svelte'
  import Retraining from './Retraining.svelte'
  import Monitoring from './Monitoring.svelte'
  import Settings from './Settings.svelte'

  const nav = [
    { page: 'overview', label: 'Overview', icon: 'grid' },
    { page: 'review', label: 'Review queue', icon: 'inbox' },
    { page: 'catalog', label: 'Product catalog', icon: 'tag' },
    { page: 'retraining', label: 'Retraining', icon: 'refresh' },
    { page: 'monitoring', label: 'Monitoring', icon: 'activity' },
    { page: 'settings', label: 'Settings', icon: 'gear' },
  ]
  const titles = {
    overview: 'Overview',
    review: 'Review queue',
    catalog: 'Product catalog',
    retraining: 'Retraining',
    monitoring: 'Monitoring',
    settings: 'Settings',
  }

  let kioskMenu = $state(false)
  let selectorEl = $state()
  let kioskMenuEl = $state()

  $effect(() => {
    if (!kioskMenu) return
    const onPointerDown = (event) => {
      if (selectorEl?.contains(event.target) || kioskMenuEl?.contains(event.target)) return
      kioskMenu = false
    }
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        kioskMenu = false
        selectorEl?.focus()
      }
    }
    window.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('keydown', onKeyDown)
    }
  })

  // Monitoring, overview, and review queue reload on tab switch and when the console comes back into view (#27).
  $effect(() => {
    const page = app.page
    refreshMonitoring()
    if (page === 'overview') {
      refreshOverview()
      refreshReviewQueue()
    } else if (page === 'review' || page === 'retraining') {
      refreshReviewQueue()
    }
  })
  $effect(() => {
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return
      refreshMonitoring()
      if (app.page === 'overview') {
        refreshOverview()
        refreshReviewQueue()
      } else if (app.page === 'review' || app.page === 'retraining') {
        refreshReviewQueue()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  })
</script>

<div class="shell">
  <!-- Sidebar -->
  <aside class="sidebar">
    <button
      bind:this={selectorEl}
      class="selector"
      class:open={kioskMenu}
      onclick={() => (kioskMenu = !kioskMenu)}
      aria-haspopup="menu"
      aria-expanded={kioskMenu}
    >
      <span class="sel-icon"><Icon name="monitor" size={20} /></span>
      <span class="sel-name">{app.kioskName}</span>
      <span class="sel-chev" class:flipped={kioskMenu}><Icon name="chevronDown" size={16} /></span>
    </button>
    {#if kioskMenu}
      <div bind:this={kioskMenuEl} class="kiosk-menu" role="menu">
        <button class="kiosk-opt" role="menuitem" onclick={() => (kioskMenu = false)}>
          <span class="kiosk-check"><Icon name="check" size={14} stroke={2.4} /></span>
          <span>{app.kioskName}</span>
        </button>
      </div>
    {/if}

    <p class="ws-label">Workspace</p>

    <nav class="nav">
      {#each nav as item}
        <button
          class="nav-item"
          class:active={app.page === item.page}
          aria-label={item.label}
          title={item.label}
          onclick={() => go('manager', item.page)}
        >
          <Icon name={item.icon} size={16} />
          <span class="nav-label">{item.label}</span>
          {#if item.page === 'review' && app.review.length > 0}
            <span class="nav-badge">{app.review.length}</span>
          {/if}
        </button>
      {/each}
    </nav>

    <div class="side-bottom">
      <button
        class="status-card"
        class:offline={!app.kioskStatus.online}
        onclick={() => go('manager', 'monitoring')}
        title="Open monitoring"
      >
        <span class="status-dot"></span>
        <div class="status-text">
          <span class="status-title">{app.kioskStatus.online ? 'Kiosk online' : 'Kiosk offline'}</span>
          <span class="status-sub">
            {app.kioskStatus.cameraConnected ? 'Camera connected' : 'Camera not connected'}
          </span>
        </div>
      </button>

      <div class="side-divider"></div>

      <div class="mgr-row">
        <span class="avatar"><Icon name="person" size={18} /></span>
        <div class="mgr-text">
          <span class="mgr-name">Manager</span>
          <span class="mgr-sub">Session active</span>
        </div>
      </div>
      <button class="signout" onclick={() => go('landing')}>Lock &amp; sign out</button>
    </div>
  </aside>

  <!-- Topbar -->
  <header class="topbar">
    <div class="crumb">
      <button class="crumb-ws" onclick={() => go('manager', 'overview')} title="Back to overview">Workspace</button>
      <span class="crumb-sep">/</span>
      {#key app.page}
        <span class="crumb-page" in:fly={{ y: 5, duration: 200, easing: cubicOut }}>{titles[app.page]}</span>
      {/key}
    </div>
    <div class="topbar-actions">
      <ThemePicker variant="topbar" align="right" />
      <button class="btn-line customer-btn" onclick={startCheckout}>Open customer view</button>
    </div>
  </header>

  <!-- Content -->
  <main class="content">
    <div class="content-stage">
      {#key app.page}
        <div
          class="page-frame"
          in:fly={{ y: 10, duration: 230, delay: 40, easing: cubicOut }}
          out:fade={{ duration: 120 }}
        >
          {#if app.page === 'overview'}
            <Overview />
          {:else if app.page === 'review'}
            <ReviewQueue />
          {:else if app.page === 'catalog'}
            <Catalog />
          {:else if app.page === 'retraining'}
            <Retraining />
          {:else if app.page === 'monitoring'}
            <Monitoring />
          {:else}
            <Settings />
          {/if}
        </div>
      {/key}
    </div>
  </main>
</div>

<style>
  .shell {
    position: absolute;
    inset: 0;
    display: grid;
    grid-template-columns: clamp(190px, 16vw, 240px) minmax(0, 1fr);
    grid-template-rows: clamp(54px, 6.8vh, 72px) minmax(0, 1fr);
    overflow: hidden;
    animation: fadeIn 0.25s ease both;
  }

  .sidebar {
    grid-row: 1 / 3;
    position: relative;
    display: flex;
    flex-direction: column;
    padding: clamp(16px, 2.8vh, 30px) 20px clamp(14px, 2vh, 22px);
    background: var(--side-bg);
    border-right: 1px solid var(--side-border);
    overflow: hidden;
    transition: background-color 0.2s ease, border-color 0.2s ease;
  }
  .selector {
    width: 100%;
    height: clamp(40px, 5vh, 48px);
    flex-shrink: 0;
    background: var(--side-surface);
    border: 1px solid transparent;
    border-radius: 8px;
    display: flex;
    align-items: center;
    transition: filter 0.15s ease, border-color 0.15s ease, background-color 0.2s ease;
  }
  .selector:hover {
    filter: brightness(1.1);
  }
  .selector.open {
    border-color: var(--side-border);
  }
  .sel-icon {
    display: flex;
    margin-left: 10px;
    color: var(--side-ink);
  }
  .sel-name {
    margin-left: 12px;
    font-size: 13px;
    line-height: 1.35;
    font-weight: 600;
    color: var(--side-ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .sel-chev {
    margin-left: auto;
    margin-right: 10px;
    display: flex;
    color: var(--side-muted);
    flex-shrink: 0;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1);
  }
  .sel-chev.flipped {
    transform: rotate(180deg);
  }
  .kiosk-menu {
    position: absolute;
    left: 20px;
    right: 20px;
    top: calc(clamp(16px, 2.8vh, 30px) + clamp(40px, 5vh, 48px) + 6px);
    background: var(--side-surface);
    border: 1px solid var(--side-border);
    border-radius: 10px;
    padding: 5px;
    z-index: 30;
    box-shadow: var(--shadow-md);
    animation: dropdownIn 0.15s cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .kiosk-opt {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 9px 10px;
    border-radius: 7px;
    font-size: 13px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--side-ink);
    transition: background-color 0.12s ease;
  }
  .kiosk-opt:hover {
    background: var(--side-hover);
  }
  .kiosk-check {
    display: inline-flex;
    color: var(--accent);
    flex-shrink: 0;
  }

  .ws-label {
    margin-top: clamp(16px, 2.8vh, 30px);
    font-size: 11px;
    line-height: 1.3;
    font-weight: 500;
    letter-spacing: 1.2px;
    text-transform: uppercase;
    color: var(--side-muted);
  }

  .nav {
    margin-top: clamp(10px, 1.4vh, 14px);
    display: flex;
    flex-direction: column;
    gap: clamp(4px, 0.7vh, 8px);
  }
  .nav-item {
    width: 100%;
    height: clamp(36px, 4.8vh, 44px);
    flex-shrink: 0;
    display: flex;
    align-items: center;
    padding-left: 14px;
    padding-right: 12px;
    gap: 13px;
    border-radius: 8px;
    color: var(--side-muted);
    transition: background-color 0.15s ease, color 0.15s ease;
  }
  .nav-item:hover:not(.active) {
    background: var(--side-hover);
    color: var(--side-ink);
  }
  .nav-item.active {
    background: var(--accent);
    color: var(--accent-ink);
  }
  .nav-label {
    font-size: 14px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--side-ink);
    white-space: nowrap;
  }
  .nav-item.active .nav-label {
    color: var(--accent-ink);
    font-weight: 500;
  }
  .nav-badge {
    margin-left: auto;
    font-size: 12px;
    line-height: 1.3;
    font-weight: 500;
    color: var(--side-muted);
  }
  .nav-item.active .nav-badge {
    color: var(--accent-ink);
  }

  .side-bottom {
    margin-top: auto;
    padding-top: clamp(12px, 2vh, 24px);
    display: flex;
    flex-direction: column;
  }
  .status-card {
    width: 100%;
    height: clamp(56px, 7vh, 68px);
    flex-shrink: 0;
    background: var(--side-surface);
    border-radius: 8px;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 0 14px;
    text-align: left;
    transition: filter 0.15s ease, background-color 0.2s ease;
  }
  .status-card:hover {
    filter: brightness(1.1);
  }
  .status-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--dot-green);
    animation: pulse 2.4s ease-in-out infinite;
    flex-shrink: 0;
  }
  .status-card.offline .status-dot {
    background: var(--cam-border);
    animation: none;
  }
  .status-text {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .status-title {
    font-size: 12px;
    line-height: 1.3;
    font-weight: 500;
    color: var(--side-ink);
    white-space: nowrap;
  }
  .status-sub {
    font-size: 11px;
    line-height: 1.35;
    color: var(--side-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .side-divider {
    height: 1px;
    background: var(--side-surface);
    margin: clamp(10px, 1.8vh, 20px) 0;
    flex-shrink: 0;
  }
  .mgr-row {
    display: flex;
    align-items: center;
    gap: 13px;
  }
  .avatar {
    width: 34px;
    height: 34px;
    border-radius: 8px;
    background: var(--side-surface);
    border: 1px solid var(--side-border);
    color: var(--side-ink);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .mgr-text {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .mgr-name {
    font-size: 14px;
    line-height: 1.3;
    font-weight: 500;
    color: var(--side-ink);
  }
  .mgr-sub {
    font-size: 11px;
    line-height: 1.3;
    color: var(--side-muted);
  }
  .signout {
    margin-top: clamp(10px, 1.6vh, 18px);
    margin-left: 47px;
    font-size: 12px;
    line-height: 1.35;
    color: var(--side-muted);
    text-align: left;
    transition: color 0.15s ease;
  }
  .signout:hover {
    color: var(--side-ink);
  }

  .topbar {
    display: flex;
    align-items: center;
    gap: 16px;
    padding: 0 32px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    transition: background-color 0.2s ease, border-color 0.2s ease;
  }
  .crumb {
    display: flex;
    align-items: baseline;
    gap: 10px;
    font-size: 13px;
    line-height: 1.35;
    min-width: 0;
  }
  .crumb-ws,
  .crumb-sep {
    color: var(--muted);
  }
  .crumb-ws {
    transition: color 0.15s ease;
  }
  .crumb-ws:hover {
    color: var(--ink);
    text-decoration: underline;
    text-underline-offset: 3px;
  }
  .crumb-page {
    font-weight: 600;
    line-height: 1.35;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .topbar-actions {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-shrink: 0;
  }
  .customer-btn {
    padding: 0 18px;
    height: 40px;
    flex-shrink: 0;
    font-size: 12px;
  }

  .content {
    overflow: hidden;
    display: flex;
    flex-direction: column;
    min-height: 0;
    padding: 0 clamp(20px, 2.2vw, 32px) clamp(14px, 2vh, 24px);
  }
  .content-stage {
    position: relative;
    flex: 1;
    min-height: 0;
    overflow: hidden;
  }
  .page-frame {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }

  @media (max-width: 900px) {
    .shell {
      grid-template-columns: 200px minmax(0, 1fr);
    }
    .sidebar {
      padding: 24px 16px 20px;
    }
    .kiosk-menu {
      left: 16px;
      right: 16px;
    }
    .content {
      padding: 0 20px 16px;
    }
    .topbar {
      padding: 0 20px;
    }
    .customer-btn {
      width: auto;
      padding: 0 16px;
    }
  }
  @media (max-width: 640px) {
    .shell {
      grid-template-columns: 1fr;
      grid-template-rows: auto auto minmax(0, 1fr);
    }
    .sidebar {
      grid-row: 1;
      flex-direction: row;
      flex-wrap: wrap;
      align-items: center;
      padding: 12px 16px;
      overflow: visible;
    }
    .selector {
      width: auto;
      flex: 1;
      min-width: 0;
      height: 40px;
    }
    .kiosk-menu {
      left: 16px;
      right: auto;
      width: 200px;
      top: 58px;
    }
    .ws-label {
      display: none;
    }
    .nav {
      order: 3;
      width: 100%;
      margin-top: 10px;
      flex-direction: row;
      justify-content: space-between;
      gap: 4px;
    }
    .nav-item {
      position: relative;
      width: 44px;
      height: 40px;
      padding-left: 0;
      justify-content: center;
      gap: 0;
    }
    .nav-label {
      display: none;
    }
    .nav-badge {
      position: absolute;
      top: 2px;
      right: 4px;
      margin: 0;
      font-size: 10px;
    }
    .side-bottom {
      margin-top: 0;
      margin-left: 12px;
      padding-top: 0;
    }
    .status-card,
    .side-divider,
    .mgr-row {
      display: none;
    }
    .signout {
      margin: 0;
      white-space: nowrap;
    }
    .topbar {
      height: 56px;
      padding: 0 16px;
    }
    .crumb-ws,
    .crumb-sep {
      display: none;
    }
    .crumb-page {
      margin-left: 0;
    }
    .customer-btn {
      height: 36px;
      padding: 0 12px;
      font-size: 11px;
    }
    .content {
      padding: 0 16px 14px;
    }
  }
</style>

<script>
  import { onMount } from 'svelte'
  import Icon from '../lib/Icon.svelte'
  import Mascot from '../lib/Mascot.svelte'
  import PageBackdrop from '../lib/PageBackdrop.svelte'
  import ThemePicker from '../lib/ThemePicker.svelte'
  import ManagerPinModal from './ManagerPinModal.svelte'
  import DemoVideoModal from './DemoVideoModal.svelte'
  import demoVideoUrl from '../../../docs/demo.mp4'
  import demoPosterUrl from '../assets/demo-poster.jpg'
  import { THEMES } from '../lib/themes.js'
  import {
    app,
    startCheckout,
    setTheme,
    openManagerGate,
    closeManagerGate,
  } from '../lib/state.svelte.js'

  // Live workspace metrics with clean fallbacks for standalone/demo viewing
  const readyProducts = $derived(app.products.filter((p) => p.status === 'Ready').length)
  const productCount = $derived(app.products.length)
  const activeAlerts = $derived(app.alerts.filter((a) => a.status === 'Active').length)
  const activeTheme = $derived(THEMES.find((t) => t.id === app.theme) ?? THEMES[0])

  let pageEl = $state()
  let activeSection = $state('')
  let mobileMenuOpen = $state(false)
  let menuBtnEl = $state()

  function closeMobileMenu(restoreFocus = false) {
    if (!mobileMenuOpen) return
    mobileMenuOpen = false
    if (restoreFocus) menuBtnEl?.focus({ preventScroll: true })
  }

  $effect(() => {
    if (!mobileMenuOpen) return
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        closeMobileMenu(true)
      }
    }
    const onResize = () => {
      if (window.innerWidth > 980) mobileMenuOpen = false
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('resize', onResize)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('resize', onResize)
    }
  })

  // Interactive cheering Byte click burst
  let burstId = $state(0)

  function celebrateByte() {
    burstId += 1
  }

  // Interactive mood preview on Byte's feature card
  const MOODS = [
    { id: 'cheer', label: 'Cheer', line: 'All set! Checkout confirmed.' },
    { id: 'scan', label: 'Scan', line: 'Looking closely at the camera…' },
    { id: 'happy', label: 'Happy', line: 'Smooth sailing. Kiosk is live.' },
    { id: 'oops', label: 'Alert', line: 'Heads up! A shopper needs help.' },
  ]
  let previewMood = $state('cheer')
  const activeMoodObj = $derived(MOODS.find((m) => m.id === previewMood) ?? MOODS[0])

  // Interactive closed-loop quality gate stepper on Bento Card 4
  const LOOP_STAGES = [
    {
      id: 'swipe',
      label: 'Live swipe',
      icon: 'scan',
      title: 'Multi-frame confidence voting',
      detail:
        'At 80ms cadence, each frame adds confidence to the top class until it clears the vote threshold. Ambiguous or removed scans are captured automatically without interrupting checkout.',
      input: 'Webcam frame (640px)',
      output: 'Basket item + Review clip',
      badge: '80ms poll',
    },
    {
      id: 'review',
      label: 'Review queue',
      icon: 'inbox',
      title: 'One-click human-in-the-loop labels',
      detail:
        'Managers inspect flagged frames, confirm or correct the product, and fold verified crops straight into the next training dataset alongside 60-second onboarding clips.',
      input: 'Flagged scan + Capture',
      output: 'Verified GCS dataset',
      badge: 'Manager console',
    },
    {
      id: 'retrain',
      label: 'L4 retrain',
      icon: 'cpu',
      title: '3-seed training with motion blur',
      detail:
        'An on-demand NVIDIA L4 GPU trains three seeds with synthetic linear motion-blur augmentation to match fast hand swipes while the active kiosk model stays online.',
      input: 'Labeled dataset snapshot',
      output: 'Best-of-3 YOLO11 weights',
      badge: 'On-demand GPU',
    },
    {
      id: 'gate',
      label: 'Swipe gate',
      icon: 'shieldCheck',
      title: 'Automated regression gate before publish',
      detail:
        'Candidate weights must replay recorded checkout swipe clips using the exact same voting logic as the kiosk. Regressions are blocked; passing models hot-swap with zero downtime.',
      input: 'Candidate + Swipe clips',
      output: 'Live model promotion',
      badge: 'Zero downtime',
    },
  ]
  let activeLoopId = $state('swipe')
  const activeLoop = $derived(LOOP_STAGES.find((s) => s.id === activeLoopId) ?? LOOP_STAGES[0])

  const DEMO_VIDEO_SRC = demoVideoUrl
  let demoModalOpen = $state(false)
  let previewVideoEl = $state()
  let previewVisible = $state(true)
  const prefersReducedMotion =
    typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

  $effect(() => {
    const vid = previewVideoEl
    if (!vid) return
    if (demoModalOpen || !previewVisible || prefersReducedMotion) {
      vid.pause()
    } else {
      vid.play().catch(() => {})
    }
  })

  onMount(() => {
    // Pause muted hero preview when scrolled offscreen
    let videoObserver = null
    if (typeof IntersectionObserver !== 'undefined' && previewVideoEl) {
      videoObserver = new IntersectionObserver(
        ([entry]) => {
          previewVisible = entry.isIntersecting
        },
        { threshold: 0.15 },
      )
      videoObserver.observe(previewVideoEl)
    }

    // Scroll spy for sticky navigation links
    let observer = null
    if (typeof IntersectionObserver !== 'undefined') {
      const sectionIds = ['workflow', 'features', 'architecture']
      const ratios = new Map(sectionIds.map((id) => [id, 0]))
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            ratios.set(entry.target.id, entry.isIntersecting ? entry.intersectionRatio : 0)
          }
          let bestId = ''
          let bestRatio = 0
          for (const [id, ratio] of ratios) {
            if (ratio > bestRatio) {
              bestRatio = ratio
              bestId = id
            }
          }
          activeSection = bestRatio > 0 ? bestId : ''
        },
        { threshold: [0, 0.2, 0.45, 0.7], rootMargin: '-72px 0px -35% 0px' },
      )
      for (const id of sectionIds) {
        const el = document.getElementById(id)
        if (el) observer.observe(el)
      }
    }

    return () => {
      observer?.disconnect()
      videoObserver?.disconnect()
    }
  })

  // Modifier-gated keyboard shortcuts (Alt+K / Alt+M) when no modal/menu is open (WCAG 2.1.4)
  $effect(() => {
    if (app.managerGateOpen || mobileMenuOpen || demoModalOpen) return
    const onKey = (e) => {
      if (!e.altKey || e.metaKey || e.ctrlKey) return
      const tag = e.target?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable) return
      if (document.querySelector('[role="listbox"], [role="dialog"]')) return
      if (e.key === 'm' || e.key === 'M') {
        e.preventDefault()
        openManagerGate()
      } else if (e.key === 'k' || e.key === 'K') {
        e.preventDefault()
        startCheckout()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  function scrollToTop() {
    const scroller = pageEl?.closest('.view-layer.scrollable')
    const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
    if (scroller) scroller.scrollTo({ top: 0, behavior })
    else window.scrollTo({ top: 0, behavior })
  }

  function scrollToSection(id, event) {
    event?.preventDefault()
    mobileMenuOpen = false
    const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
    document.getElementById(id)?.scrollIntoView({ behavior, block: 'start' })
    if (typeof history !== 'undefined') {
      history.replaceState(null, '', `#${id}`)
    }
  }

  const WORKFLOW = [
    {
      icon: 'scan',
      title: 'Swipe without barcodes',
      desc: 'Place items under a standard camera. Multi-frame confidence voting at 80ms polling rings up each item with instant bounding boxes and audio feedback.',
      tag: 'YOLO · Live Kiosk',
    },
    {
      icon: 'video',
      title: 'Review & onboard in 60s',
      desc: 'Low-confidence scans route to the Review Queue automatically. Teaching a brand-new product takes one guided capture: rotate, switch hands, and 5 checkout swipes.',
      tag: 'Capture Wizard · HITL',
    },
    {
      icon: 'shieldCheck',
      title: 'Retrain behind a quality gate',
      desc: 'Cloud Run auto-annotates clips and spins up an on-demand L4 GPU with motion-blur augmentation. New models publish only if they beat the Swipe Test.',
      tag: 'Zero Downtime · L4 GPU',
    },
  ]

  const WORKSPACES = [
    { icon: 'grid', name: 'Overview', note: 'Live KPIs & charts' },
    { icon: 'inbox', name: 'Review queue', note: 'Uncertain scans' },
    { icon: 'tag', name: 'Product catalog', note: 'SKUs & capture' },
    { icon: 'refresh', name: 'Retraining', note: '3-seed GPU gate' },
    { icon: 'activity', name: 'Monitoring', note: 'Kiosk heartbeats' },
    { icon: 'gear', name: 'Settings', note: 'PIN & camera' },
  ]

  const PIPELINE_NODES = [
    { icon: 'monitor', title: 'Svelte 5 UI', sub: 'Kiosk + Manager Console' },
    { icon: 'zap', title: 'FastAPI Core', sub: 'Cart, Catalog & Telemetry' },
    { icon: 'eye', title: 'CPU Vision VM', sub: 'Always-on YOLO Inference' },
    { icon: 'layers', title: 'GCP Pipeline', sub: 'Cloud Run · Pub/Sub · GCS' },
    { icon: 'cpu', title: 'L4 GPU Trainer', sub: '3-Seed · Swipe Test Gate' },
  ]

  const TECH_STACK = [
    'Svelte 5',
    'Vite',
    'FastAPI',
    'YOLO11 / PyTorch',
    'Motion-Blur Aug',
    'GCP Cloud Run',
    'Pub/Sub & GCS',
    'NVIDIA L4 GPU',
    'Terraform',
    'Docker',
  ]
</script>

<div bind:this={pageEl} class="page-wrap">
  <PageBackdrop />
  <a href="#main-content" class="skip-link">Skip to main content</a>

  <!-- Sticky glass top navigation -->
  <header class="nav-bar" inert={app.managerGateOpen || undefined}>
    <div class="nav-inner">
      <button type="button" class="brand" onclick={scrollToTop} aria-label="Auto Vision Checkout, back to top">
        <span class="brand-name">Auto Vision Checkout</span>
      </button>

      <nav class="nav-links" aria-label="Landing sections">
        <a
          href="#workflow"
          class="nav-link"
          class:active={activeSection === 'workflow'}
          aria-current={activeSection === 'workflow' ? 'location' : undefined}
          onclick={(e) => scrollToSection('workflow', e)}>How it works</a
        >
        <a
          href="#features"
          class="nav-link"
          class:active={activeSection === 'features'}
          aria-current={activeSection === 'features' ? 'location' : undefined}
          onclick={(e) => scrollToSection('features', e)}>Features</a
        >
        <a
          href="#architecture"
          class="nav-link"
          class:active={activeSection === 'architecture'}
          aria-current={activeSection === 'architecture' ? 'location' : undefined}
          onclick={(e) => scrollToSection('architecture', e)}>Architecture</a
        >
      </nav>

      <div class="nav-actions">
        <span class="nav-desktop-only">
          <ThemePicker variant="topbar" align="right" />
        </span>
        <button
          type="button"
          class="btn-line nav-btn nav-desktop-only"
          onclick={openManagerGate}
          title="Manager console"
        >
          <Icon name="lock" size={14} />
          <span>Manager</span>
        </button>
        <button
          type="button"
          class="btn-red nav-btn nav-primary-cta"
          onclick={startCheckout}
        >
          <span class="nav-cta-icon-mobile" aria-hidden="true"><Icon name="scan" size={15} /></span>
          <span class="nav-cta-desktop">Launch kiosk</span>
          <span class="nav-cta-mobile">Kiosk</span>
          <span class="nav-cta-arrow-desktop" aria-hidden="true"><Icon name="arrowRight" size={14} /></span>
        </button>
        <button
          bind:this={menuBtnEl}
          type="button"
          class="btn-line nav-menu-btn"
          aria-expanded={mobileMenuOpen}
          aria-controls="mobile-nav-drawer"
          aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
          onclick={() => (mobileMenuOpen = !mobileMenuOpen)}
        >
          <Icon name={mobileMenuOpen ? 'x' : 'menu'} size={18} />
        </button>
      </div>
    </div>

    {#if mobileMenuOpen}
      <div id="mobile-nav-drawer" class="mobile-drawer">
        <nav class="drawer-links" aria-label="Mobile sections">
          <a
            href="#workflow"
            class="drawer-link"
            class:active={activeSection === 'workflow'}
            onclick={(e) => scrollToSection('workflow', e)}
          >
            <span>How it works</span>
            <Icon name="chevronRight" size={15} />
          </a>
          <a
            href="#features"
            class="drawer-link"
            class:active={activeSection === 'features'}
            onclick={(e) => scrollToSection('features', e)}
          >
            <span>Features</span>
            <Icon name="chevronRight" size={15} />
          </a>
          <a
            href="#architecture"
            class="drawer-link"
            class:active={activeSection === 'architecture'}
            onclick={(e) => scrollToSection('architecture', e)}
          >
            <span>Architecture</span>
            <Icon name="chevronRight" size={15} />
          </a>
        </nav>

        <div class="drawer-mobile-tools">
          <button
            type="button"
            class="btn-line drawer-manager-btn"
            onclick={() => {
              mobileMenuOpen = false
              openManagerGate()
            }}
          >
            <Icon name="lock" size={15} />
            <span>Manager console</span>
          </button>

          <div class="drawer-themes">
            <span class="drawer-label">Theme ({activeTheme.name})</span>
            <div class="drawer-theme-list" role="group" aria-label="Choose UI theme">
              {#each THEMES as t (t.id)}
                <button
                  type="button"
                  class="drawer-theme-btn"
                  class:selected={app.theme === t.id}
                  aria-pressed={app.theme === t.id}
                  onclick={(e) => setTheme(t.id, e)}
                >
                  <span class="tc-swatches" aria-hidden="true">
                    {#each t.swatches as color}
                      <span class="tc-dot" style="background: {color}"></span>
                    {/each}
                  </span>
                  <span>{t.name}</span>
                </button>
              {/each}
            </div>
          </div>
        </div>
      </div>
    {/if}
  </header>

  <main id="main-content" class="main-col" tabindex="-1" inert={app.managerGateOpen || undefined}>
    <!-- Hero -->
    <section id="hero-top" class="card hero" aria-label="Auto Vision Checkout">
      <div class="hero-copy">
        <div class="hero-byte">
          <button
            type="button"
            class="byte-badge"
            onclick={celebrateByte}
            aria-label="Cheer with Byte"
            title="Click to cheer with Byte"
          >
            {#key burstId}
              {#if burstId > 0}
                <span class="glitter-burst" aria-hidden="true">
                  <span class="b-piece bp1">✦</span>
                  <span class="b-piece bp2">✧</span>
                  <span class="b-piece bp3">+</span>
                  <span class="b-piece bp4">✦</span>
                  <span class="b-piece bp5">✧</span>
                  <span class="b-piece bp6">✦</span>
                </span>
              {/if}
            {/key}

            <Mascot mood="cheer" size={15} />
          </button>

          <div class="hero-speech">
            <h1 class="hero-title">
              {#if app.theme === 'nord'}
                I have no<br />limbs!!
              {:else}
                Welcome to<br />Auto Checkout!!
              {/if}
            </h1>
          </div>
          <span class="sr-only" aria-live="polite">
            {#if burstId > 0}
              {app.theme === 'nord'
                ? 'Byte yells: I have no limbs!!'
                : 'Byte cheers: Welcome to Auto Checkout!!'}
            {/if}
          </span>
        </div>

        <p class="hero-sub">
          Barcode-free self-checkout powered by live computer vision. Shoppers swipe groceries
          under a camera and walk out in seconds, backed by human review, 60-second product
          onboarding, and quality-gated YOLO11 retraining.
        </p>

        <div class="hero-byline">
          <span class="hero-credit">Built by students at Durham College.</span>
          <a
            href="https://github.com/Sxres/Auto-Checkout"
            class="hero-repo-link"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span>View GitHub repo</span>
            <Icon name="arrowRight" size={13} />
          </a>
        </div>

        <div class="hero-ctas">
          <button type="button" class="btn-red cta-primary" onclick={startCheckout}>
            <Icon name="scan" size={17} />
            <span>Launch live kiosk</span>
            <span class="cta-arrow"><Icon name="arrowRight" size={16} /></span>
          </button>
          <button type="button" class="btn-line cta-secondary" onclick={openManagerGate}>
            <Icon name="lock" size={15} />
            <span>Manager console</span>
          </button>
        </div>

        <p class="hero-note">
          Uses browser webcam · Payment is simulated · {app.pin
            ? 'Manager PIN required'
            : 'Demo manager PIN: any 6 digits'}
        </p>

        <dl class="hero-specs" aria-label="System specifications">
          <div class="spec-item">
            <dt class="spec-lbl">Catalog SKUs</dt>
            <dd class="spec-val tnum">{productCount > 0 ? productCount : '4'}</dd>
          </div>
          <div class="spec-item">
            <dt class="spec-lbl">Vision model</dt>
            <dd class="spec-val">YOLO11</dd>
          </div>
          <div class="spec-item">
            <dt class="spec-lbl">
              {app.metrics.recognitionRate ? 'Recognition' : 'Poll cadence'}
            </dt>
            <dd class="spec-val tnum">{app.metrics.recognitionRate ?? '80ms'}</dd>
          </div>
          <div class="spec-item">
            <dt class="spec-lbl">SKU onboarding</dt>
            <dd class="spec-val tnum">60s</dd>
          </div>
        </dl>
      </div>

      <div class="hero-aside">
        <!-- Clickable demo video preview (opens full-resolution lightbox) -->
        <button
          type="button"
          class="demo-video-slot"
          onclick={() => (demoModalOpen = true)}
          aria-label="Play Auto Vision Checkout demo video in full size"
        >
          {#if DEMO_VIDEO_SRC}
            <video
              bind:this={previewVideoEl}
              class="demo-video"
              src={DEMO_VIDEO_SRC}
              poster={demoPosterUrl}
              autoplay={!prefersReducedMotion}
              playsinline
              muted
              loop
              preload="metadata"
              aria-hidden="true"
            ></video>
            <span class="demo-video-scrim" aria-hidden="true"></span>
            <span class="demo-play-overlay" aria-hidden="true">
              <span class="demo-play-circle">
                <Icon name="play" size={20} fill />
              </span>
            </span>
            <span class="demo-duration-pill tnum" aria-hidden="true">Watch demo · 0:44</span>
          {:else}
            <div class="demo-video-placeholder">
              <span class="demo-play-circle" aria-hidden="true">
                <Icon name="play" size={20} />
              </span>
              <span class="demo-video-label">Demo video</span>
            </div>
          {/if}
        </button>
      </div>
    </section>

    <!-- Closed-loop workflow -->
    <section id="workflow" class="section">
      <div class="card wf-panel">
        <div class="wf-head">
          <h2 class="section-title">One camera. One self-improving loop.</h2>
          <p class="section-sub">
            Most checkout demos stop at a bounding box. Auto Vision Checkout closes the full loop
            from shopper swipe to reviewed dataset to quality-gated cloud retraining.
          </p>
        </div>

        <div class="workflow-grid">
          {#each WORKFLOW as step (step.title)}
            <article class="wf-card">
              <span class="wf-icon"><Icon name={step.icon} size={18} /></span>
              <h3 class="wf-title">{step.title}</h3>
              <p class="wf-desc">{step.desc}</p>
              <div class="wf-foot">
                <span class="wf-tag">{step.tag}</span>
              </div>
            </article>
          {/each}
        </div>
      </div>
    </section>

    <!-- Feature Bento Grid -->
    <section id="features" class="section">
      <div class="card features-panel">
        <div class="features-head">
          <h2 class="section-title">Built for shoppers and store ops.</h2>
          <p class="section-sub">
            Everything inside the demo is wired end-to-end. Preview Byte and inspect the
            quality-gated retraining loop right here before launching the live app.
          </p>
        </div>

        <div class="bento-grid">
          <!-- Card 1: Manager Command Console -->
          <article class="bento-card span-7">
          <div class="bento-head bento-head-split">
            <div class="bento-head-main">
              <span class="bento-icon"><Icon name="grid" size={17} /></span>
              <div>
                <h3 class="bento-title">Manager Command Console</h3>
                <p class="bento-sub">
                  {app.pin
                    ? 'Six live workspaces behind a 6-digit PIN gate.'
                    : 'Six live workspaces. Enter any 6 digits in demo mode.'}
                </p>
              </div>
            </div>
            <span
              class="pill ws-status"
              class:pill-green={app.workspaceStatus === 'live'}
              class:pill-gray={app.workspaceStatus !== 'live'}
            >
              {#if app.workspaceStatus === 'live'}
                <span class="dot"></span>
                <span>Live telemetry</span>
              {:else if app.workspaceStatus === 'loading'}
                <span>Connecting…</span>
              {:else}
                <span>Offline preview</span>
              {/if}
            </span>
          </div>

          <div class="mini-console">
            <div class="mini-stat">
              <span class="ms-lbl">Checkouts today</span>
              <span class="ms-val tnum">
                {app.workspaceStatus === 'live' ? app.metrics.checkoutsToday : '--'}
              </span>
            </div>
            <div class="mini-stat">
              <span class="ms-lbl">Catalog ready</span>
              <span class="ms-val tnum">
                {productCount > 0 ? `${readyProducts}/${productCount}` : '--'}
              </span>
            </div>
            <div class="mini-stat">
              <span class="ms-lbl">Review queue</span>
              <span class="ms-val tnum">
                {app.workspaceStatus === 'live' ? app.review.length : '--'}
              </span>
            </div>
            <div class="mini-stat">
              <span class="ms-lbl">Active alerts</span>
              <span
                class="ms-val tnum"
                class:warn={app.workspaceStatus === 'live' && activeAlerts > 0}
              >
                {app.workspaceStatus === 'live' ? activeAlerts : '--'}
              </span>
            </div>
          </div>

          <ul class="ws-grid" aria-label="Manager console workspaces">
            {#each WORKSPACES as ws (ws.name)}
              <li class="ws-item">
                <span class="ws-ico"><Icon name={ws.icon} size={14} /></span>
                <span class="ws-copy">
                  <span class="ws-name">{ws.name}</span>
                  <span class="ws-note">{ws.note}</span>
                </span>
              </li>
            {/each}
          </ul>

          <div class="bento-foot">
            <button type="button" class="inline-cta" onclick={openManagerGate}>
              <span>Unlock manager console</span>
              <Icon name="arrowRight" size={14} />
            </button>
          </div>
        </article>

        <!-- Card 2: Interactive Byte Showcase -->
        <article class="bento-card span-5 byte-bento">
          <div class="bento-head">
            <span class="bento-icon"><Icon name="sparkles" size={17} /></span>
            <div>
              <h3 class="bento-title">Meet Byte, your store buddy</h3>
              <p class="bento-sub">Guides shoppers at checkout &amp; briefs managers on ops.</p>
            </div>
          </div>

          <div class="byte-sandbox">
            <Mascot mood={previewMood} size={15} bubble={activeMoodObj.line} />
            <span class="sr-only" aria-live="polite">
              Byte mood {activeMoodObj.label}: {activeMoodObj.line}
            </span>
          </div>

          <div class="mood-bar" role="group" aria-label="Preview Byte moods">
            {#each MOODS as m (m.id)}
              <button
                type="button"
                class="mood-pill"
                class:active={previewMood === m.id}
                aria-pressed={previewMood === m.id}
                onclick={() => (previewMood = m.id)}
              >
                {m.label}
              </button>
            {/each}
          </div>
        </article>

        <!-- Card 3: Guided Capture Wizard -->
        <article class="bento-card span-5">
          <div class="bento-head">
            <span class="bento-icon"><Icon name="camera" size={17} /></span>
            <div>
              <h3 class="bento-title">60-Second SKU Onboarding</h3>
              <p class="bento-sub">Guided Capture Wizard feeds GCS &amp; auto-annotation.</p>
            </div>
          </div>

          <ol class="wizard-steps">
            <li class="wiz-step">
              <span class="wiz-badge tnum">0:30</span>
              <div>
                <div class="wiz-name">360° turn video</div>
                <div class="wiz-note">Training frames from every side</div>
              </div>
            </li>
            <li class="wiz-step">
              <span class="wiz-badge tnum">0:15</span>
              <div>
                <div class="wiz-name">Off-hand validation</div>
                <div class="wiz-note">Second grip for angle &amp; hand variety</div>
              </div>
            </li>
            <li class="wiz-step">
              <span class="wiz-badge tnum">5×</span>
              <div>
                <div class="wiz-name">Checkout swipe clips</div>
                <div class="wiz-note">Real motion blur for the Swipe Test gate</div>
              </div>
            </li>
          </ol>
        </article>

        <!-- Card 4: Closed-Loop Quality Gate Inspector -->
        <article class="bento-card span-7">
          <div class="bento-head">
            <span class="bento-icon"><Icon name="refresh" size={17} /></span>
            <div>
              <h3 class="bento-title">Closed-Loop Quality Gate</h3>
              <p class="bento-sub">
                Step through how uncertain kiosk swipes become a verified YOLO11 update without
                taking the register offline.
              </p>
            </div>
          </div>

          <div class="loop-tabs" role="tablist" aria-label="Closed-loop retraining stages">
            {#each LOOP_STAGES as stage (stage.id)}
              <button
                type="button"
                role="tab"
                class="loop-tab"
                class:active={activeLoopId === stage.id}
                aria-selected={activeLoopId === stage.id}
                onclick={() => (activeLoopId = stage.id)}
              >
                <span class="lt-lbl">{stage.label}</span>
              </button>
            {/each}
          </div>

          <div class="loop-panel" role="tabpanel">
            <div class="loop-panel-head">
              <span class="loop-panel-title">{activeLoop.title}</span>
              <span class="loop-panel-badge">{activeLoop.badge}</span>
            </div>
            <p class="loop-panel-desc">{activeLoop.detail}</p>
            <div class="loop-io">
              <div class="io-cell">
                <span class="io-lbl">Input</span>
                <span class="io-val">{activeLoop.input}</span>
              </div>
              <span class="io-arrow" aria-hidden="true"><Icon name="arrowRight" size={13} /></span>
              <div class="io-cell">
                <span class="io-lbl">Output</span>
                <span class="io-val">{activeLoop.output}</span>
              </div>
            </div>
          </div>

          <div class="bento-foot">
            <button type="button" class="inline-cta" onclick={openManagerGate}>
              <span>Inspect retraining &amp; review queue</span>
              <Icon name="arrowRight" size={14} />
            </button>
          </div>
        </article>
      </div>
      </div>
    </section>

    <!-- Architecture & Portfolio Tech Stack -->
    <section id="architecture" class="section">
      <div class="card arch-card">
        <div class="arch-head">
          <h2 class="arch-title">Split CPU / L4 GPU pipeline, provisioned with Terraform.</h2>
          <span class="pill pill-green arch-pill">
            <span class="dot"></span>
            <span>Zero-downtime model updates</span>
          </span>
        </div>

        <ol class="pipeline-track" aria-label="System pipeline stages">
          {#each PIPELINE_NODES as node (node.title)}
            <li class="pipe-node">
              <span class="pipe-icon"><Icon name={node.icon} size={17} /></span>
              <div class="pipe-copy">
                <span class="pipe-title">{node.title}</span>
                <span class="pipe-sub">{node.sub}</span>
              </div>
            </li>
          {/each}
        </ol>

        <ul class="stack-row" aria-label="Technology stack">
          {#each TECH_STACK as tech}
            <li class="stack-chip">{tech}</li>
          {/each}
        </ul>
      </div>
    </section>
  </main>

  {#if app.managerGateOpen}
    <ManagerPinModal onclose={closeManagerGate} />
  {/if}

  {#if demoModalOpen && DEMO_VIDEO_SRC}
    <DemoVideoModal src={DEMO_VIDEO_SRC} poster={demoPosterUrl} onclose={() => (demoModalOpen = false)} />
  {/if}
</div>

<style>
  .page-wrap {
    position: relative;
    min-height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--bg);
    color: var(--ink);
    overflow-x: clip;
  }

  .skip-link {
    position: absolute;
    left: 16px;
    top: -64px;
    z-index: 200;
    padding: 10px 14px;
    border-radius: 8px;
    background: var(--surface-raised);
    border: 1px solid var(--accent);
    color: var(--ink);
    font-size: 13px;
    font-weight: 500;
    text-decoration: none;
    box-shadow: var(--shadow-md);
    transition: top 0.15s ease;
  }
  .skip-link:focus-visible {
    top: 12px;
  }

  /* --- Top Nav ----------------------------------------------------------- */
  .nav-bar {
    position: sticky;
    top: 0;
    z-index: 60;
    background: var(--panel-bg);
    border-bottom: 1px solid var(--panel-border);
    transition: background-color 0.2s ease, border-color 0.2s ease;
  }
  .nav-inner {
    max-width: 1240px;
    margin: 0 auto;
    padding: max(10px, env(safe-area-inset-top)) clamp(14px, 3vw, 36px) 10px;
    display: flex;
    align-items: center;
    gap: 14px;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    min-width: 0;
    min-height: 40px;
    flex-shrink: 1;
    border-radius: 9px;
    padding: 4px 6px 4px 2px;
    margin: -4px 0 -4px -2px;
  }
  .brand-name {
    font-size: 15px;
    font-weight: 600;
    letter-spacing: -0.025em;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .nav-links {
    margin-left: 12px;
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
  }
  .nav-link {
    display: inline-flex;
    align-items: center;
    min-height: 38px;
    padding: 0 12px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 500;
    color: var(--muted);
    text-decoration: none;
    white-space: nowrap;
    transition: color 0.15s ease, background-color 0.15s ease;
  }
  .nav-link:hover,
  .nav-link.active {
    color: var(--ink);
    background: var(--chip);
  }

  .nav-actions {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
  }
  .nav-desktop-only {
    display: inline-flex;
    align-items: center;
  }
  .nav-btn {
    height: 40px;
    padding: 0 14px;
    font-size: 13px;
    white-space: nowrap;
  }
  .nav-cta-icon-mobile,
  .nav-cta-mobile {
    display: none;
  }
  .nav-cta-arrow-desktop {
    display: inline-flex;
  }
  .nav-menu-btn {
    display: none;
    width: 44px;
    height: 44px;
    padding: 0;
  }

  .mobile-drawer {
    border-top: 1px solid var(--border);
    background: var(--surface);
    padding: 12px clamp(14px, 3vw, 36px) max(18px, env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 14px;
    box-shadow: var(--shadow-md);
  }
  .drawer-links {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .drawer-link {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 46px;
    padding: 0 12px;
    border-radius: 10px;
    font-size: 15px;
    font-weight: 500;
    color: var(--ink);
    text-decoration: none;
    transition: background-color 0.14s ease;
  }
  .drawer-link:hover,
  .drawer-link.active {
    background: var(--chip);
  }
  .drawer-mobile-tools {
    display: none;
    flex-direction: column;
    gap: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }
  .drawer-manager-btn {
    width: 100%;
    min-height: 46px;
    font-size: 14px;
  }
  .drawer-themes {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .drawer-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
  }
  .drawer-theme-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .drawer-theme-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    min-height: 44px;
    padding: 0 12px;
    border-radius: 9px;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    font-size: 13px;
    font-weight: 500;
    color: var(--ink);
  }
  .drawer-theme-btn.selected {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, var(--surface-raised));
  }

  /* --- Main Column & Hero ------------------------------------------------ */
  .main-col {
    position: relative;
    z-index: 1;
    flex: 1;
    width: 100%;
    max-width: 1240px;
    margin: 0 auto;
    padding: clamp(28px, 4.5vw, 56px) clamp(16px, 3vw, 36px) max(52px, env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: clamp(52px, 6vw, 80px);
  }
  .main-col:focus {
    outline: none;
  }

  .hero {
    padding: clamp(24px, 3.2vw, 40px);
    border-radius: 16px;
    background: var(--panel-bg);
    border: 1px solid var(--panel-border);
    box-shadow: var(--panel-shadow);
    display: grid;
    grid-template-columns: minmax(0, 1.12fr) minmax(0, 0.88fr);
    gap: clamp(24px, 3.5vw, 44px);
    align-items: center;
  }
  .hero-copy {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .hero-byte {
    display: flex;
    align-items: center;
    gap: 18px;
  }
  .byte-badge {
    position: relative;
    width: 108px;
    height: 108px;
    padding-top: 6px;
    border-radius: 18px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
    display: grid;
    place-items: center;
    flex-shrink: 0;
    cursor: pointer;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.15s ease;
  }
  .byte-badge:hover {
    transform: translateY(-2px);
    border-color: var(--border-strong);
  }
  .byte-badge:active {
    transform: scale(0.97);
  }
  .hero-speech {
    position: relative;
    flex: 0 1 auto;
    width: fit-content;
    max-width: 100%;
    min-width: 0;
    padding: 18px 24px;
    border-radius: 16px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
  }
  .hero-speech::before {
    content: '';
    position: absolute;
    left: -7px;
    top: 50%;
    width: 12px;
    height: 12px;
    transform: translateY(-50%) rotate(45deg);
    background: var(--panel-inset);
    border-left: 1px solid var(--border);
    border-bottom: 1px solid var(--border);
  }
  .hero-title {
    font-size: clamp(26px, 3vw, 40px);
    line-height: 1.08;
    font-weight: 600;
    letter-spacing: -0.03em;
    color: var(--ink);
  }
  .hero-sub {
    margin-top: 18px;
    max-width: 52ch;
    font-size: clamp(15px, 1.25vw, 17px);
    line-height: 1.6;
    font-weight: 400;
    color: var(--muted);
    text-wrap: pretty;
  }
  .hero-byline {
    margin-top: 10px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 2px 10px;
    font-size: 13.5px;
    line-height: 1.45;
  }
  .hero-credit {
    font-weight: 500;
    color: var(--ink);
  }
  .hero-repo-link {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-height: 36px;
    padding: 0 10px;
    margin-left: -10px;
    border-radius: 8px;
    font-weight: 500;
    color: var(--ink);
    text-decoration: underline;
    text-decoration-color: var(--border-strong);
    text-underline-offset: 3px;
    transition: background-color 0.14s ease, text-decoration-color 0.14s ease, gap 0.16s ease;
  }
  .hero-repo-link:hover {
    background: var(--chip);
    text-decoration-color: var(--ink);
    gap: 8px;
  }

  .hero-ctas {
    margin-top: 20px;
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
  }
  .cta-primary {
    height: 48px;
    padding: 0 22px;
    border-radius: 10px;
    font-size: 14px;
    box-shadow: var(--shadow-sm);
  }
  .cta-arrow {
    display: inline-flex;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1);
  }
  .cta-primary:hover .cta-arrow {
    transform: translateX(3px);
  }
  .cta-secondary {
    height: 48px;
    padding: 0 20px;
    border-radius: 10px;
    font-size: 14px;
  }
  .hero-note {
    margin-top: 12px;
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--muted);
  }

  /* Quiet hairline spec strip (distinct from tactile CTA controls) */
  .hero-specs {
    margin-top: 28px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
  }
  .spec-item {
    display: flex;
    flex-direction: column-reverse;
    gap: 3px;
    min-width: 0;
  }
  .spec-item + .spec-item {
    padding-left: 14px;
    border-left: 1px solid var(--border);
  }
  .spec-val {
    font-size: 16px;
    font-weight: 600;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .spec-lbl {
    font-size: 11.5px;
    font-weight: 400;
    color: var(--muted);
  }

  .hero-aside {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 14px;
    min-width: 0;
  }

  .glitter-burst {
    position: absolute;
    inset: 0;
    pointer-events: none;
    z-index: 3;
  }
  .b-piece {
    position: absolute;
    left: 50%;
    top: 50%;
    font-size: 13px;
    font-weight: 500;
    animation: burstOut 0.58s cubic-bezier(0.16, 1, 0.3, 1) forwards;
  }
  .bp1 {
    color: var(--accent-text);
    --bx: -52px;
    --by: -46px;
  }
  .bp2 {
    color: var(--green);
    --bx: 48px;
    --by: -46px;
  }
  .bp3 {
    color: var(--amber);
    --bx: -58px;
    --by: 10px;
  }
  .bp4 {
    color: var(--accent-text);
    --bx: 44px;
    --by: 42px;
  }
  .bp5 {
    color: var(--amber);
    --bx: -26px;
    --by: -58px;
  }
  .bp6 {
    color: var(--green);
    --bx: 26px;
    --by: -56px;
  }

  @keyframes burstOut {
    0% {
      opacity: 1;
      transform: translate(-50%, -50%) scale(0.5);
    }
    100% {
      opacity: 0;
      transform: translate(calc(-50% + var(--bx)), calc(-50% + var(--by))) scale(1.2) rotate(36deg);
    }
  }

  /* Clickable 16:9 demo video preview */
  .demo-video-slot {
    position: relative;
    width: 100%;
    max-width: 480px;
    aspect-ratio: 16 / 9;
    margin-left: auto;
    padding: 0;
    border-radius: 14px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
    box-shadow: var(--shadow-sm);
    overflow: hidden;
    display: grid;
    place-items: center;
    cursor: pointer;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.16s ease, box-shadow 0.18s ease;
  }
  .demo-video-slot:hover {
    transform: translateY(-2px);
    border-color: var(--border-strong);
    box-shadow: var(--shadow-md);
  }
  .demo-video-slot:active {
    transform: translateY(0) scale(0.99);
  }
  .demo-video-slot:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 3px;
  }
  .demo-video {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .demo-video-scrim {
    position: absolute;
    inset: 0;
    background: rgba(16, 20, 16, 0.14);
    transition: background-color 0.18s ease;
    pointer-events: none;
  }
  .demo-video-slot:hover .demo-video-scrim {
    background: rgba(16, 20, 16, 0.24);
  }
  .demo-play-overlay {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    pointer-events: none;
  }
  .demo-video-placeholder {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    padding: 20px;
    text-align: center;
  }
  .demo-play-circle {
    width: 56px;
    height: 56px;
    padding-left: 3px;
    border-radius: 50%;
    background: rgba(23, 25, 22, 0.84);
    border: 1.5px solid rgba(255, 255, 255, 0.28);
    color: #f4f6f1;
    box-shadow: 0 10px 26px rgba(0, 0, 0, 0.32);
    display: grid;
    place-items: center;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), background-color 0.16s ease;
  }
  .demo-video-slot:hover .demo-play-circle {
    transform: scale(1.07);
    background: var(--accent);
    border-color: transparent;
  }
  .demo-duration-pill {
    position: absolute;
    right: 12px;
    bottom: 12px;
    padding: 5px 10px;
    border-radius: 999px;
    background: rgba(23, 25, 22, 0.84);
    border: 1px solid rgba(255, 255, 255, 0.18);
    color: #f4f6f1;
    font-size: 12px;
    font-weight: 500;
    line-height: 1.2;
    pointer-events: none;
  }
  .demo-video-label {
    font-size: 13.5px;
    font-weight: 500;
    color: var(--muted);
  }

  /* --- Section Headings -------------------------------------------------- */
  .section {
    scroll-margin-top: 84px;
  }
  .section-title {
    font-size: clamp(24px, 2.8vw, 34px);
    line-height: 1.15;
    font-weight: 600;
    letter-spacing: -0.025em;
    color: var(--ink);
    text-wrap: balance;
  }
  .section-sub {
    margin-top: 10px;
    font-size: 15px;
    line-height: 1.55;
    color: var(--muted);
    text-wrap: pretty;
  }

  /* --- Workflow Panel & Grid --------------------------------------------- */
  .wf-panel {
    padding: clamp(24px, 3vw, 34px);
    border-radius: 16px;
    background: var(--panel-bg);
    border: 1px solid var(--panel-border);
    box-shadow: var(--panel-shadow);
    display: flex;
    flex-direction: column;
    gap: 24px;
  }
  .wf-head {
    max-width: 62ch;
  }
  .workflow-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1px;
    background: var(--border);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }
  .wf-card {
    padding: 22px 24px;
    display: flex;
    flex-direction: column;
    background: var(--panel-inset);
  }
  .wf-icon {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: var(--chip);
    color: var(--ink);
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .wf-title {
    margin-top: 18px;
    font-size: 17px;
    font-weight: 600;
    line-height: 1.3;
    letter-spacing: -0.015em;
  }
  .wf-desc {
    margin-top: 8px;
    font-size: 13.5px;
    line-height: 1.55;
    color: var(--muted);
    flex: 1;
    text-wrap: pretty;
  }
  .wf-foot {
    margin-top: 20px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }
  .wf-tag {
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 500;
    color: var(--muted);
  }

  /* --- Features Panel & Bento Grid --------------------------------------- */
  .features-panel {
    padding: clamp(24px, 3vw, 34px);
    border-radius: 16px;
    background: var(--panel-bg);
    border: 1px solid var(--panel-border);
    box-shadow: var(--panel-shadow);
    display: flex;
    flex-direction: column;
    gap: 24px;
  }
  .features-head {
    max-width: 62ch;
  }
  .bento-grid {
    display: grid;
    grid-template-columns: repeat(12, minmax(0, 1fr));
    gap: 1px;
    background: var(--border);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }
  .bento-card {
    padding: 24px;
    display: flex;
    flex-direction: column;
    gap: 18px;
    background: var(--panel-inset);
  }
  .span-7 {
    grid-column: span 7;
  }
  .span-5 {
    grid-column: span 5;
  }
  .bento-head {
    display: flex;
    align-items: flex-start;
    gap: 13px;
  }
  .bento-head-split {
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px 14px;
  }
  .bento-head-main {
    display: flex;
    align-items: flex-start;
    gap: 13px;
    min-width: 0;
  }
  .ws-status {
    padding: 5px 10px;
    font-size: 11px;
    align-self: flex-start;
  }
  .bento-icon {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: var(--chip);
    color: var(--ink);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .bento-title {
    font-size: 16px;
    font-weight: 600;
    line-height: 1.3;
    letter-spacing: -0.01em;
  }
  .bento-sub {
    margin-top: 4px;
    font-size: 13px;
    line-height: 1.45;
    color: var(--muted);
  }

  /* Mini Console Stats: unified hairline strip (no nested cards) */
  .mini-console {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 1px;
    background: var(--border);
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
  }
  .mini-stat {
    padding: 13px 14px;
    background: var(--panel-bg);
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .ms-lbl {
    font-size: 11px;
    font-weight: 400;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ms-val {
    font-size: 19px;
    font-weight: 600;
    color: var(--ink);
  }
  .ms-val.warn {
    color: var(--danger-text);
  }

  /* Six workspace directory preview */
  .ws-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px 14px;
    padding-top: 4px;
  }
  .ws-item {
    display: flex;
    align-items: center;
    gap: 9px;
    min-width: 0;
  }
  .ws-ico {
    width: 28px;
    height: 28px;
    border-radius: 7px;
    background: var(--chip);
    color: var(--ink);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .ws-copy {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .ws-name {
    font-size: 12.5px;
    font-weight: 500;
    color: var(--ink);
    line-height: 1.25;
  }
  .ws-note {
    font-size: 11px;
    color: var(--muted);
    line-height: 1.3;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .bento-foot {
    margin-top: auto;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }
  .inline-cta {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 44px;
    padding: 0 12px;
    margin: -8px 0 -8px -12px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 500;
    color: var(--ink);
    transition: gap 0.16s ease, background-color 0.15s ease;
  }
  .inline-cta:hover {
    gap: 10px;
    background: var(--chip);
  }

  /* Byte Mood Sandbox */
  .byte-sandbox {
    flex: 1;
    min-height: 152px;
    border-radius: 12px;
    background: var(--bg);
    border: 1px solid var(--border);
    display: grid;
    place-items: center;
    padding: 16px;
  }
  .mood-bar {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 6px;
  }
  .mood-pill {
    min-height: 40px;
    border-radius: 8px;
    background: var(--panel-bg);
    border: 1px solid var(--border);
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .mood-pill:hover {
    color: var(--ink);
    border-color: var(--border-strong);
  }
  .mood-pill.active {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-ink);
  }

  /* Wizard Steps: clean divided operational list (no nested cards) */
  .wizard-steps {
    display: flex;
    flex-direction: column;
    margin-top: 2px;
    border-top: 1px solid var(--border);
  }
  .wiz-step {
    display: flex;
    align-items: center;
    gap: 13px;
    padding: 14px 2px;
    border-bottom: 1px solid var(--border);
  }
  .wiz-step:last-child {
    border-bottom: none;
    padding-bottom: 2px;
  }
  .wiz-badge {
    min-width: 48px;
    height: 30px;
    padding: 0 8px;
    border-radius: 8px;
    background: var(--green-bg);
    color: var(--green);
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .wiz-name {
    font-size: 13.5px;
    font-weight: 500;
    color: var(--ink);
  }
  .wiz-note {
    margin-top: 2px;
    font-size: 12px;
    line-height: 1.4;
    color: var(--muted);
  }

  /* Closed-Loop Quality Gate Inspector */
  .tc-swatches {
    display: inline-flex;
    gap: 3px;
    flex-shrink: 0;
  }
  .tc-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--ink) 22%, transparent);
  }
  .loop-tabs {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 6px;
  }
  .loop-tab {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 40px;
    padding: 0 10px;
    border-radius: 8px;
    background: var(--panel-bg);
    border: 1px solid var(--border);
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .loop-tab:hover {
    color: var(--ink);
    border-color: var(--border-strong);
  }
  .loop-tab.active {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .lt-lbl {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .loop-panel {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }
  .loop-panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  .loop-panel-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .loop-panel-badge {
    padding: 3px 8px;
    border-radius: 6px;
    background: var(--green-bg);
    color: var(--green);
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 500;
  }
  .loop-panel-desc {
    font-size: 13px;
    line-height: 1.5;
    color: var(--muted);
  }
  .loop-io {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: stretch;
    gap: 10px;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }
  .io-cell {
    min-width: 0;
    padding: 9px 11px;
    border-radius: 9px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 3px;
  }
  .io-lbl {
    font-size: 10.5px;
    font-weight: 500;
    color: var(--muted);
  }
  .io-val {
    font-family: var(--mono);
    font-size: 11.5px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--ink);
  }
  .io-arrow {
    align-self: center;
    width: 24px;
    height: 24px;
    border-radius: 999px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
    color: var(--muted);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  /* --- Architecture Strip ------------------------------------------------ */
  .arch-card {
    padding: clamp(24px, 3vw, 34px);
    border-radius: 16px;
    border: 1px solid var(--panel-border);
    box-shadow: var(--panel-shadow);
    display: flex;
    flex-direction: column;
    gap: 22px;
    background: var(--panel-bg);
  }
  .arch-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .arch-title {
    font-size: clamp(20px, 2.2vw, 26px);
    line-height: 1.2;
    font-weight: 600;
    letter-spacing: -0.02em;
    text-wrap: balance;
  }
  .arch-pill {
    padding: 7px 12px;
    font-size: 12px;
  }

  /* Unified segmented pipeline track (no nested cards) */
  .pipeline-track {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 1px;
    background: var(--border);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }
  .pipe-node {
    padding: 16px 15px;
    background: var(--panel-inset);
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-width: 0;
  }
  .pipe-icon {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    background: var(--chip);
    color: var(--ink);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .pipe-copy {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .pipe-title {
    font-size: 13px;
    font-weight: 500;
    color: var(--ink);
  }
  .pipe-sub {
    font-size: 11.5px;
    line-height: 1.4;
    color: var(--muted);
  }

  .stack-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
  }
  .stack-chip {
    padding: 5px 10px;
    border-radius: 7px;
    background: var(--panel-inset);
    border: 1px solid var(--border);
    font-family: var(--mono);
    font-size: 11.5px;
    font-weight: 500;
    color: var(--muted);
  }

  /* --- Responsive -------------------------------------------------------- */
  @media (max-width: 1040px) {
    .hero {
      grid-template-columns: 1fr;
    }
    .demo-video-slot {
      margin-inline: auto;
    }
    .span-7,
    .span-5 {
      grid-column: span 12;
    }
  }

  @media (max-width: 980px) {
    .nav-links {
      display: none;
    }
    .nav-menu-btn {
      display: inline-flex;
    }
    .pipeline-track {
      grid-template-columns: 1fr;
    }
    .pipe-node {
      flex-direction: row;
      align-items: center;
      gap: 14px;
      padding: 13px 15px;
    }
    .pipe-copy {
      flex: 1;
      flex-direction: row;
      align-items: baseline;
      flex-wrap: wrap;
      gap: 4px 10px;
    }
    .pipe-sub {
      flex-basis: 100%;
    }
  }

  @media (max-width: 820px) {
    .workflow-grid {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 700px) {
    .nav-desktop-only {
      display: none;
    }
    .nav-cta-desktop,
    .nav-cta-arrow-desktop {
      display: none;
    }
    .nav-cta-icon-mobile,
    .nav-cta-mobile {
      display: inline-flex;
    }
    .nav-primary-cta {
      height: 44px;
      padding: 0 13px;
      font-size: 13px;
    }
    .brand {
      min-height: 44px;
    }
    .drawer-mobile-tools {
      display: flex;
    }
    .mood-pill,
    .loop-tab,
    .hero-repo-link {
      min-height: 44px;
    }
    .hero-specs {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
    }
    .spec-item + .spec-item {
      padding-left: 0;
      border-left: none;
    }
    .spec-item:nth-child(2n) {
      padding-left: 14px;
      border-left: 1px solid var(--border);
    }
    .mini-console {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .ws-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @media (pointer: coarse) {
    .mood-pill,
    .loop-tab,
    .inline-cta,
    .hero-repo-link {
      min-height: 44px;
    }
  }

  @media (max-width: 520px) {
    .nav-inner {
      padding: max(8px, env(safe-area-inset-top)) 12px 8px;
      gap: 8px;
    }
    .brand-name {
      font-size: 13.5px;
      letter-spacing: -0.02em;
    }
    .nav-actions {
      gap: 6px;
    }
    .nav-primary-cta {
      padding: 0 11px;
    }

    .hero-byte {
      flex-direction: column;
      align-items: flex-start;
      gap: 14px;
    }
    .byte-badge {
      width: 88px;
      height: 88px;
      padding-top: 5px;
      border-radius: 16px;
    }
    .byte-badge :global(.mascot) {
      font-size: 12px !important;
    }
    .hero-speech {
      width: fit-content;
      max-width: 100%;
      padding: 15px 18px;
    }
    .hero-speech::before {
      left: 36px;
      top: -7px;
      transform: rotate(45deg);
      border-left: 1px solid var(--border);
      border-top: 1px solid var(--border);
      border-bottom: none;
    }
    .mood-bar,
    .loop-tabs {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .loop-io {
      grid-template-columns: 1fr;
      gap: 8px;
    }
    .io-arrow {
      justify-self: center;
      transform: rotate(90deg);
    }

    .hero-ctas {
      flex-direction: column;
    }
    .hero-ctas .cta-primary,
    .hero-ctas .cta-secondary {
      width: 100%;
    }

    .ws-grid {
      grid-template-columns: 1fr;
    }
  }
</style>

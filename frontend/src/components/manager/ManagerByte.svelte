<script>
  import { onDestroy } from 'svelte'
  import Icon from '../../lib/Icon.svelte'
  import Mascot from '../../lib/Mascot.svelte'
  import { app, go } from '../../lib/state.svelte.js'
  import { money } from '../../lib/data.js'

  let open = $state(false)
  let typing = $state(false)
  let cheering = $state(false)
  let draft = $state('')
  let messages = $state([])
  let greeted = false
  let logEl = $state()
  let inputEl = $state()
  let panelEl = $state()
  let fabEl = $state()
  let replyTimer
  let cheerTimer

  onDestroy(() => {
    clearTimeout(replyTimer)
    clearTimeout(cheerTimer)
  })

  const activeAlerts = $derived(app.alerts.filter((a) => a.status === 'Active'))
  const liveModel = $derived(app.versions.find((v) => v.status === 'Live'))
  const readyCount = $derived(app.products.filter((p) => p.status === 'Ready').length)
  const needProducts = $derived(app.products.filter((p) => p.status !== 'Ready'))
  const recNumeric = $derived(
    app.metrics.recognitionRate ? Number.parseFloat(app.metrics.recognitionRate) : null,
  )

  const heights = $derived(app.metrics.chart.heights ?? [])
  const revenues = $derived(app.metrics.chart.revenues ?? [])
  const barLabels = $derived(app.metrics.chart.labels ?? [])
  const peakIndex = $derived(heights.length ? heights.indexOf(Math.max(...heights)) : -1)
  const uptime = $derived(app.metrics.uptime ?? {})

  const attentionCount = $derived(
    activeAlerts.length +
      app.review.length +
      (app.kioskStatus.online && !app.kioskStatus.cameraConnected ? 1 : 0),
  )

  const baseMood = $derived.by(() => {
    if (app.training?.state === 'running') return 'scan'
    if (activeAlerts.length > 0) return 'oops'
    if (app.kioskStatus.online && !app.kioskStatus.cameraConnected) return 'oops'
    if (app.kioskStatus.online) return 'happy'
    return 'idle'
  })

  const chatMood = $derived(typing ? 'scan' : cheering ? 'cheer' : baseMood)
  const fabTone = $derived(
    baseMood === 'oops' ? 'warn' : baseMood === 'happy' ? 'ok' : 'neutral',
  )

  function buildGreeting() {
    if (activeAlerts.length > 0) {
      const n = activeAlerts.length
      return {
        from: 'byte',
        text: `Hey! I'm Byte. Heads up — there ${n === 1 ? 'is 1 active alert' : `are ${n} active alerts`} on ${app.kioskName}. Want a rundown or should we check Monitoring?`,
        action: { label: 'Open Monitoring', page: 'monitoring' },
      }
    }
    if (app.metrics.checkoutsToday > 0) {
      return {
        from: 'byte',
        text: `Hey! I'm Byte. Looking smooth today — ${app.metrics.checkoutsToday} ${app.metrics.checkoutsToday === 1 ? 'checkout' : 'checkouts'} (${money(app.metrics.revenueToday)}) so far. What do you want to check?`,
      }
    }
    return {
      from: 'byte',
      text: `Hey! I'm Byte, your store assistant. Ask me about today's activity, system health, or your product catalog.`,
    }
  }

  function summaryReply() {
    const c = app.metrics.checkoutsToday
    if (c === 0) {
      return {
        text: `No completed checkouts yet today on ${app.kioskName}. Once customers start scanning, I'll track revenue, items, and peak hours right here.`,
      }
    }
    const peak =
      peakIndex >= 0 && heights[peakIndex] > 0
        ? ` Peak hour was ${barLabels[peakIndex]} (${heights[peakIndex]} ${heights[peakIndex] === 1 ? 'checkout' : 'checkouts'}${revenues[peakIndex] > 0 ? `, ${money(revenues[peakIndex])}` : ''}).`
        : ''
    const speed =
      app.metrics.avgCheckoutSeconds != null
        ? ` Avg checkout takes ${app.metrics.avgCheckoutSeconds}s.`
        : ''
    return {
      text: `Today so far: ${c} ${c === 1 ? 'checkout' : 'checkouts'}, ${app.metrics.itemsToday} ${app.metrics.itemsToday === 1 ? 'item' : 'items'}, and ${money(app.metrics.revenueToday)} in revenue.${peak}${speed}`,
    }
  }

  function healthReply() {
    const kioskState = !app.kioskStatus.online
      ? `${app.kioskName} is currently offline`
      : app.kioskStatus.cameraConnected
        ? `${app.kioskName} is online with camera connected`
        : `${app.kioskName} is online, but the camera is disconnected`
    const up =
      uptime.uptimePct != null
        ? ` 12-hour uptime is ${uptime.uptimePct}%${uptime.avgLatencyMs != null ? ` (${uptime.avgLatencyMs} ms avg latency)` : ''}.`
        : ''
    const alerts =
      activeAlerts.length > 0
        ? ` ${activeAlerts.length} active ${activeAlerts.length === 1 ? 'alert needs' : 'alerts need'} attention.`
        : ' No active alerts.'
    return {
      text: `${kioskState}.${up}${alerts}`,
      action: { label: 'Open Monitoring', page: 'monitoring' },
    }
  }

  function catalogReply() {
    const total = app.products.length
    const modelLine = liveModel
      ? ` Live model: ${liveModel.v}${liveModel.rate && liveModel.rate !== '—' ? ` (${liveModel.rate} swipe recognition)` : ''}.`
      : ' No model version is live yet.'
    if (total === 0) {
      return {
        text: `Your product catalog is empty.${modelLine} Add a product and capture photos to get started.`,
        action: { label: 'Open Catalog', page: 'catalog' },
      }
    }
    if (needProducts.length > 0) {
      const sample = needProducts
        .slice(0, 2)
        .map((p) => p.name)
        .join(', ')
      const extra = needProducts.length > 2 ? ` +${needProducts.length - 2} more` : ''
      return {
        text: `${readyCount} of ${total} products are ready. Still need photos for ${sample}${extra}.${modelLine}`,
        action: { label: 'Open Catalog', page: 'catalog' },
      }
    }
    return {
      text: `All ${total} ${total === 1 ? 'product is' : 'products are'} photo-ready!${modelLine}`,
      action: { label: 'Open Retraining', page: 'retraining' },
    }
  }

  function attentionReply() {
    const items = []
    let action = null
    if (activeAlerts.length > 0) {
      items.push(`${activeAlerts.length} active ${activeAlerts.length === 1 ? 'alert' : 'alerts'}`)
      action ??= { label: 'Open Monitoring', page: 'monitoring' }
    }
    if (!app.kioskStatus.online) {
      items.push('kiosk is offline')
      action ??= { label: 'Open Monitoring', page: 'monitoring' }
    } else if (!app.kioskStatus.cameraConnected) {
      items.push('camera is disconnected')
      action ??= { label: 'Open Monitoring', page: 'monitoring' }
    }
    if (app.review.length > 0) {
      items.push(`${app.review.length} ${app.review.length === 1 ? 'scan' : 'scans'} in the review queue`)
      action ??= { label: 'Open Review queue', page: 'review' }
    }
    if (recNumeric != null && recNumeric < 90) {
      items.push(`recognition rate is ${app.metrics.recognitionRate}`)
      action ??= { label: 'Open Review queue', page: 'review' }
    }
    if (needProducts.length > 0) {
      items.push(`${needProducts.length} ${needProducts.length === 1 ? 'product needs' : 'products need'} more photos`)
      action ??= { label: 'Open Catalog', page: 'catalog' }
    }
    if (items.length === 0) {
      return {
        cheer: true,
        text: `All clear! No active alerts, review queue is empty, kiosk is healthy, and every product is ready.`,
      }
    }
    return {
      text: `A few things to keep an eye on: ${items.join(', ')}.`,
      action,
    }
  }

  function answerText(raw) {
    const q = raw.toLowerCase()
    if (/\b(hi|hello|hey|yo|sup|thanks|thank you|good job)\b/.test(q)) {
      return {
        cheer: true,
        text: `Hey there! Always happy to help keep ${app.kioskName} running smoothly. Tap any prompt below or ask about sales, uptime, or products.`,
      }
    }
    if (/(attention|issue|problem|wrong|check|todo|status|anything)/.test(q)) return attentionReply()
    if (/(sale|revenue|money|checkout|busy|peak|today|summary|sold|item|total)/.test(q)) return summaryReply()
    if (/(health|uptime|latency|camera|offline|online|alert|kiosk|monitor|down)/.test(q)) return healthReply()
    if (/(review|recognition|accuracy|confidence|scan|queue)/.test(q)) {
      const rate = app.metrics.recognitionRate
        ? `Recognition rate is ${app.metrics.recognitionRate}.`
        : 'No recognition data yet today.'
      const qLine = app.review.length
        ? ` ${app.review.length} ${app.review.length === 1 ? 'scan is' : 'scans are'} waiting in the review queue.`
        : ' The review queue is clear.'
      return { text: `${rate}${qLine}`, action: { label: 'Open Review queue', page: 'review' } }
    }
    if (/(product|catalog|photo|image|capture)/.test(q)) return catalogReply()
    if (/(train|retrain|model|version|yolo)/.test(q)) {
      const state =
        app.training?.state === 'running'
          ? `A training run is in progress right now${app.training.epoch ? ` (epoch ${app.training.epoch}/${app.training.epochs})` : ''}.`
          : liveModel
            ? `Current live model is ${liveModel.v} (trained ${liveModel.created}, ${liveModel.rate} swipe recognition).`
            : 'No trained model version is live yet.'
      return { text: state, action: { label: 'Open Retraining', page: 'retraining' } }
    }
    if (/(theme|color|dark|light|mode)/.test(q)) {
      return {
        text: `You can switch between all 7 color themes anytime from the theme picker in the top-right bar.`,
      }
    }
    return {
      text: `I can give you today's sales summary, peak hours, uptime & alerts, recognition rate, or catalog readiness — try asking about one of those or tap a quick prompt below!`,
    }
  }

  const PROMPTS = [
    { label: "Today's summary", run: summaryReply },
    { label: 'System health', run: healthReply },
    { label: 'Catalog & model', run: catalogReply },
    { label: 'Anything need attention?', run: attentionReply },
  ]

  function postByteReply(reply) {
    typing = true
    clearTimeout(replyTimer)
    replyTimer = setTimeout(() => {
      messages.push({ from: 'byte', text: reply.text, action: reply.action ?? null })
      typing = false
      if (reply.cheer) {
        cheering = true
        clearTimeout(cheerTimer)
        cheerTimer = setTimeout(() => (cheering = false), 1400)
      }
    }, 420)
  }

  function askPrompt(prompt) {
    if (typing) return
    messages.push({ from: 'you', text: prompt.label })
    postByteReply(prompt.run())
  }

  function sendDraft(event) {
    event?.preventDefault()
    const text = draft.trim()
    if (!text || typing) return
    draft = ''
    messages.push({ from: 'you', text })
    postByteReply(answerText(text))
  }

  function toggleOpen() {
    open = !open
    if (open && !greeted) {
      greeted = true
      messages = [buildGreeting()]
    }
  }

  function navigate(page) {
    open = false
    go('manager', page)
  }

  $effect(() => {
    messages.length
    typing
    if (logEl) logEl.scrollTop = logEl.scrollHeight
  })

  $effect(() => {
    if (!open) return
    queueMicrotask(() => inputEl?.focus())
    const onKey = (e) => {
      if (e.key === 'Escape') {
        open = false
        fabEl?.focus()
      }
    }
    const onPointerDown = (e) => {
      if (panelEl?.contains(e.target) || fabEl?.contains(e.target)) return
      open = false
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointerdown', onPointerDown, true)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointerdown', onPointerDown, true)
    }
  })
</script>

<div class="byte-dock">
  {#if open}
    <div
      bind:this={panelEl}
      class="chat-pop"
      role="dialog"
      aria-label="Chat with Byte"
    >
      <header class="chat-head">
        <span class="head-avatar {fabTone}">
          <Mascot mood={chatMood} size={8} />
        </span>
        <div class="chat-id">
          <div class="chat-name">Byte</div>
          <div class="chat-role">
            <span class="role-dot" class:ok={app.kioskStatus.online}></span>
            Store assistant
          </div>
        </div>
        <button class="chat-close" onclick={() => (open = false)} aria-label="Close Byte chat">
          <Icon name="x" size={15} />
        </button>
      </header>

      <div class="chat-log" bind:this={logEl}>
        {#each messages as m, i (i)}
          <div class="msg-wrap" class:you={m.from === 'you'}>
            <div class="msg" class:you={m.from === 'you'}>{m.text}</div>
            {#if m.action}
              <button class="msg-action" onclick={() => navigate(m.action.page)}>
                <span>{m.action.label}</span>
                <Icon name="chevronRight" size={12} />
              </button>
            {/if}
          </div>
        {/each}
        {#if typing}
          <div class="msg typing" aria-label="Byte is typing">
            <span class="tdot"></span><span class="tdot"></span><span class="tdot"></span>
          </div>
        {/if}
      </div>

      <div class="chat-chips">
        {#each PROMPTS as p (p.label)}
          <button class="chip" disabled={typing} onclick={() => askPrompt(p)}>{p.label}</button>
        {/each}
      </div>

      <form class="chat-input-bar" onsubmit={sendDraft}>
        <input
          bind:this={inputEl}
          bind:value={draft}
          class="chat-input"
          type="text"
          placeholder="Ask Byte about today…"
          aria-label="Message Byte"
          maxlength="200"
        />
        <button
          class="send-btn"
          type="submit"
          disabled={typing || !draft.trim()}
          aria-label="Send message"
        >
          <Icon name="arrowUp" size={14} stroke={2.4} />
        </button>
      </form>
    </div>
  {/if}

  <div class="fab-wrap">
    {#if !open}
      <span class="fab-hint" class:urgent={activeAlerts.length > 0}>
        {activeAlerts.length > 0
          ? `${activeAlerts.length} ${activeAlerts.length === 1 ? 'alert' : 'alerts'} · Ask Byte`
          : 'Ask Byte'}
      </span>
    {/if}
    <button
      bind:this={fabEl}
      class="byte-fab {fabTone}"
      class:open
      onclick={toggleOpen}
      aria-expanded={open}
      aria-label={open ? 'Close Byte chat' : 'Open Byte assistant chat'}
      title={open ? 'Close chat' : 'Chat with Byte'}
    >
      {#if open}
        <Icon name="x" size={20} stroke={2.1} />
      {:else}
        <Mascot mood={baseMood} size={8} />
        {#if attentionCount > 0}
          <span class="fab-badge tnum" aria-hidden="true">{attentionCount}</span>
        {/if}
      {/if}
    </button>
  </div>
</div>

<style>
  .byte-dock {
    position: fixed;
    right: clamp(18px, 2vw, 28px);
    bottom: clamp(16px, 2vh, 24px);
    z-index: 40;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 12px;
    pointer-events: none;
  }

  /* Pop-up chat window */
  .chat-pop {
    pointer-events: auto;
    width: min(356px, calc(100vw - 36px));
    height: min(444px, calc(100vh - 120px));
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    box-shadow: var(--shadow-lg);
    overflow: hidden;
    transform-origin: bottom right;
    animation: chatPopIn 0.2s cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  @keyframes chatPopIn {
    from {
      opacity: 0;
      transform: translateY(10px) scale(0.95);
    }
    to {
      opacity: 1;
      transform: translateY(0) scale(1);
    }
  }

  .chat-head {
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 11px;
    padding: 11px 13px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  .head-avatar {
    width: 54px;
    height: 44px;
    border-radius: 12px;
    display: grid;
    place-items: center;
    background: var(--chip);
    border: 1px solid var(--border);
    flex-shrink: 0;
    overflow: visible;
  }
  .head-avatar.ok {
    background: var(--green-bg);
    border-color: color-mix(in srgb, var(--green) 24%, var(--border));
  }
  .head-avatar.warn {
    background: var(--amber-bg);
    border-color: color-mix(in srgb, var(--amber) 30%, var(--border));
  }
  .chat-id {
    min-width: 0;
  }
  .chat-name {
    font-size: 13.5px;
    line-height: 1.25;
    font-weight: 700;
    color: var(--ink);
  }
  .chat-role {
    margin-top: 2px;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    line-height: 1.25;
    font-weight: 500;
    color: var(--muted);
  }
  .role-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--muted);
  }
  .role-dot.ok {
    background: var(--green);
  }
  .chat-close {
    margin-left: auto;
    display: inline-flex;
    padding: 6px;
    border-radius: 8px;
    color: var(--muted);
    transition: background-color 0.14s ease, color 0.14s ease;
  }
  .chat-close:hover {
    background: var(--chip);
    color: var(--ink);
  }

  .chat-log {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 9px;
    padding: 13px;
    scroll-behavior: smooth;
  }
  .msg-wrap {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
    max-width: 88%;
  }
  .msg-wrap.you {
    align-self: flex-end;
    align-items: flex-end;
  }
  .msg {
    padding: 8px 11px;
    border-radius: 12px 12px 12px 4px;
    background: var(--chip);
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--ink);
    animation: fadeUp 0.18s ease both;
  }
  .msg.you {
    border-radius: 12px 12px 4px 12px;
    background: var(--accent);
    color: var(--accent-ink);
  }
  .msg-action {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 10px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--accent);
    transition: background-color 0.14s ease, border-color 0.14s ease;
  }
  .msg-action:hover {
    background: var(--chip);
    border-color: var(--border-strong);
  }

  .msg.typing {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 11px 13px;
    align-self: flex-start;
  }
  .tdot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--muted);
    animation: typingBounce 1s ease-in-out infinite;
  }
  .tdot:nth-child(2) {
    animation-delay: 0.15s;
  }
  .tdot:nth-child(3) {
    animation-delay: 0.3s;
  }
  @keyframes typingBounce {
    0%,
    60%,
    100% {
      transform: translateY(0);
      opacity: 0.5;
    }
    30% {
      transform: translateY(-4px);
      opacity: 1;
    }
  }

  .chat-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 0 13px 10px;
    flex-shrink: 0;
  }
  .chip {
    padding: 5px 10px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: var(--surface);
    font-size: 11.5px;
    line-height: 1.3;
    font-weight: 600;
    color: var(--ink);
    transition: background-color 0.14s ease, border-color 0.14s ease;
  }
  .chip:hover:not(:disabled) {
    background: var(--chip);
    border-color: var(--border-strong);
  }
  .chip:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .chat-input-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 9px 11px;
    border-top: 1px solid var(--border);
    background: var(--surface);
    flex-shrink: 0;
  }
  .chat-input {
    flex: 1;
    min-width: 0;
    height: 34px;
    padding: 0 11px;
    border-radius: 9px;
    border: 1px solid var(--border);
    background: var(--bg);
    font-size: 12.5px;
    color: var(--ink);
    transition: border-color 0.14s ease;
  }
  .chat-input::placeholder {
    color: var(--muted);
  }
  .chat-input:focus {
    outline: none;
    border-color: var(--accent);
  }
  .send-btn {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--accent);
    color: var(--accent-ink);
    flex-shrink: 0;
    transition: filter 0.14s ease, opacity 0.14s ease;
  }
  .send-btn:hover:not(:disabled) {
    filter: brightness(1.08);
  }
  .send-btn:disabled {
    opacity: 0.4;
    cursor: default;
  }

  /* Bottom-right floating launcher */
  .fab-wrap {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .fab-hint {
    padding: 6px 11px;
    border-radius: 999px;
    background: var(--toast-bg);
    color: var(--toast-ink);
    border: 1px solid var(--toast-border);
    box-shadow: var(--shadow-sm);
    font-size: 11.5px;
    font-weight: 600;
    white-space: nowrap;
    opacity: 0;
    transform: translateX(6px);
    pointer-events: none;
    transition: opacity 0.16s ease, transform 0.16s ease;
  }
  .fab-wrap:hover .fab-hint,
  .fab-hint.urgent {
    opacity: 1;
    transform: translateX(0);
  }

  .byte-fab {
    position: relative;
    width: 56px;
    height: 52px;
    border-radius: 16px;
    display: grid;
    place-items: center;
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--border);
    box-shadow: var(--shadow-lg);
    transition: transform 0.16s ease, border-color 0.18s ease, background-color 0.18s ease, box-shadow 0.16s ease;
  }
  .byte-fab.ok {
    background: var(--green-bg);
    border-color: color-mix(in srgb, var(--green) 28%, var(--border));
  }
  .byte-fab.warn {
    background: var(--amber-bg);
    border-color: color-mix(in srgb, var(--amber) 34%, var(--border));
  }
  .byte-fab.open {
    background: var(--ink);
    color: var(--surface);
    border-color: transparent;
  }
  .byte-fab:hover {
    transform: translateY(-2px);
    border-color: var(--border-strong);
  }
  .byte-fab:active {
    transform: translateY(0) scale(0.96);
  }

  .fab-badge {
    position: absolute;
    top: -5px;
    right: -5px;
    min-width: 19px;
    height: 19px;
    padding: 0 5px;
    border-radius: 999px;
    background: var(--accent);
    color: var(--accent-ink);
    border: 2px solid var(--bg);
    font-size: 10px;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
</style>

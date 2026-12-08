<script>
  import { fade, scale } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import Icon from '../lib/Icon.svelte'
  import { focusDialog } from '../lib/dialog.js'
  import { app, go } from '../lib/state.svelte.js'

  let { onclose } = $props()

  let pin = $state('')
  let error = $state(false)
  const reducedMotion =
    typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

  const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'Clear', '0', 'back']

  function press(k) {
    error = false
    if (k === 'Clear') pin = ''
    else if (k === 'back') pin = pin.slice(0, -1)
    else if (pin.length < 6) pin += k
  }

  function unlock() {
    if (pin.length !== 6) return
    if (app.pin && pin !== app.pin) {
      error = true
      pin = ''
      return
    }
    pin = ''
    go('manager', 'overview')
  }

  $effect(() => {
    const onKey = (e) => {
      if (e.key >= '0' && e.key <= '9') {
        e.preventDefault()
        press(e.key)
      } else if (e.key === 'Backspace') {
        e.preventDefault()
        press('back')
      } else if (e.key === 'Escape') {
        e.preventDefault()
        onclose?.()
      } else if (e.key === 'Enter') {
        e.preventDefault()
        unlock()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })
</script>

<div
  class="scrim"
  role="presentation"
  in:fade={{ duration: reducedMotion ? 0 : 180 }}
  out:fade={{ duration: reducedMotion ? 0 : 150 }}
  onclick={(e) => e.target === e.currentTarget && onclose?.()}
>
  <div
    class="gate card"
    class:shake={error}
    role="dialog"
    aria-modal="true"
    aria-label="Manager access"
    tabindex="-1"
    use:focusDialog
    in:scale={{ start: reducedMotion ? 1 : 0.94, duration: reducedMotion ? 0 : 220, easing: cubicOut }}
    out:scale={{ start: reducedMotion ? 1 : 0.96, duration: reducedMotion ? 0 : 140 }}
  >
    <div class="gate-head">
      <span class="lock-chip"><Icon name="lock" size={19} /></span>
      <div class="gate-head-text">
        <h2 class="gate-title">Manager access</h2>
        <p class="gate-sub">
          {app.pin
            ? 'Enter your 6-digit PIN to open the console.'
            : 'Demo mode: enter any 6 digits to open the console.'}
        </p>
      </div>
      <button type="button" class="gate-close" onclick={onclose} aria-label="Close manager login">
        <Icon name="x" size={18} />
      </button>
    </div>

    <p class="pin-label" id="manager-pin-label">Manager PIN</p>
    <div class="pin-boxes" role="group" aria-labelledby="manager-pin-label">
      {#each Array(6) as _, i}
        <div
          class="pin-box"
          class:filled={i < pin.length}
          class:next={i === pin.length && !error}
          aria-hidden="true"
        >
          {#if i < pin.length}<span class="pin-dot"></span>{/if}
        </div>
      {/each}
      <span class="sr-only" aria-live="polite">{pin.length} of 6 digits entered</span>
    </div>
    {#if error}
      <p class="pin-error" role="alert">Incorrect PIN. Try again.</p>
    {/if}

    <div class="keypad">
      {#each keys as k}
        <button
          type="button"
          class="key"
          class:wide-label={k === 'Clear'}
          onclick={() => press(k)}
          aria-label={k === 'back' ? 'Backspace' : k}
        >
          {#if k === 'back'}<Icon name="backspace" size={18} />{:else}{k}{/if}
        </button>
      {/each}
    </div>

    <button type="button" class="btn-red unlock" disabled={pin.length !== 6} onclick={unlock}>
      Unlock console
    </button>
    <p class="gate-note">
      {app.pin
        ? 'Forgot your PIN? Reset it in Settings or clear browser storage to return to demo mode.'
        : 'Set a custom manager PIN anytime inside Settings.'}
    </p>
  </div>
</div>

<style>
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 160;
    display: flex;
    align-items: safe center;
    justify-content: center;
    overflow-y: auto;
    overscroll-behavior: contain;
    padding: max(16px, env(safe-area-inset-top)) 16px max(16px, env(safe-area-inset-bottom));
    background: var(--scrim);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
  }

  .gate {
    width: 100%;
    max-width: 420px;
    margin: auto;
    padding: 26px 28px 24px;
    background: var(--surface-raised);
    box-shadow: var(--shadow-lg);
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
  }
  .gate:focus {
    outline: none;
  }

  .gate-head {
    display: flex;
    align-items: flex-start;
    gap: 14px;
  }
  .lock-chip {
    width: 42px;
    height: 42px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--chip);
    border-radius: 10px;
    color: var(--ink);
    flex-shrink: 0;
  }
  .gate-head-text {
    flex: 1;
    min-width: 0;
  }
  .gate-title {
    font-size: 19px;
    line-height: 1.25;
    font-weight: 700;
  }
  .gate-sub {
    margin-top: 4px;
    font-size: 13px;
    line-height: 1.4;
    color: var(--muted);
  }
  .gate-close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 44px;
    height: 44px;
    margin: -6px -8px 0 0;
    border-radius: 9px;
    color: var(--muted);
    flex-shrink: 0;
    transition: background-color 0.14s ease, color 0.14s ease;
  }
  .gate-close:hover {
    background: var(--chip);
    color: var(--ink);
  }

  .pin-label {
    margin-top: 22px;
    font-size: 11px;
    line-height: 1.25;
    font-weight: 700;
    letter-spacing: 1.1px;
    text-transform: uppercase;
    color: var(--muted);
  }
  .pin-boxes {
    margin-top: 10px;
    display: flex;
    gap: 8px;
  }
  .pin-box {
    flex: 1;
    min-width: 0;
    height: 48px;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 9px;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .pin-box.next {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
  }
  .pin-dot {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    background: var(--ink);
    animation: popIn 0.12s ease both;
  }
  .pin-error {
    margin-top: 8px;
    font-size: 12px;
    font-weight: 600;
    color: var(--danger-text);
  }

  .keypad {
    margin-top: 16px;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
  }
  .key {
    height: 50px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 9px;
    font-size: 15px;
    font-weight: 700;
    color: var(--ink);
    display: flex;
    align-items: center;
    justify-content: center;
    transition: background-color 0.12s ease, border-color 0.12s ease, transform 0.05s ease;
  }
  .key:hover {
    background: var(--chip);
    border-color: var(--border-strong);
  }
  .key:active {
    transform: scale(0.96);
  }
  .key.wide-label {
    font-size: 12px;
  }

  .unlock {
    margin-top: 16px;
    height: 48px;
    width: 100%;
    font-size: 14px;
  }
  .gate-note {
    margin-top: 12px;
    text-align: center;
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
  }

  .shake {
    animation: shake 0.4s ease;
  }
  @keyframes shake {
    0%,
    100% {
      transform: translateX(0);
    }
    20%,
    60% {
      transform: translateX(-6px);
    }
    40%,
    80% {
      transform: translateX(6px);
    }
  }

  @media (max-height: 620px) {
    .gate {
      padding: 18px 20px 16px;
    }
    .pin-label {
      margin-top: 14px;
    }
    .pin-box {
      height: 42px;
    }
    .keypad {
      margin-top: 12px;
      gap: 6px;
    }
    .key {
      height: 44px;
    }
    .unlock {
      margin-top: 12px;
      height: 44px;
    }
  }
</style>

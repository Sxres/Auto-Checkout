<script>
  import { fade, fly, scale } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import Stage from './lib/Stage.svelte'
  import Icon from './lib/Icon.svelte'
  import Landing from './components/Landing.svelte'
  import Shell from './components/manager/Shell.svelte'
  import Kiosk from './components/kiosk/Kiosk.svelte'
  import Complete from './components/Complete.svelte'
  import { app, dismissToast, loadWorkspace } from './lib/state.svelte.js'

  loadWorkspace()
</script>

<Stage>
  {#if app.view === 'landing'}
    <div
      class="view-layer scrollable"
      in:fade={{ duration: 240, easing: cubicOut }}
      out:fade={{ duration: 170 }}
    >
      <Landing />
    </div>
  {:else if app.view === 'manager'}
    <div
      class="view-layer"
      in:fly={{ y: 14, duration: 280, easing: cubicOut }}
      out:fade={{ duration: 170 }}
    >
      <Shell />
    </div>
  {:else if app.view === 'kiosk'}
    <div
      class="view-layer"
      in:scale={{ start: 0.985, duration: 280, easing: cubicOut }}
      out:fade={{ duration: 170 }}
    >
      <Kiosk />
    </div>
  {:else}
    <div
      class="view-layer"
      in:scale={{ start: 0.96, duration: 300, easing: cubicOut }}
      out:fade={{ duration: 170 }}
    >
      <Complete />
    </div>
  {/if}

  {#if app.toast}
    <div class="toast" role="status" in:fly={{ y: 12, duration: 200, easing: cubicOut }} out:fade={{ duration: 140 }}>
      <span>{app.toast.message}</span>
      {#if app.toast.action}
        <button
          class="toast-action"
          onclick={() => {
            app.toast.action.run()
            dismissToast()
          }}>{app.toast.action.label}</button
        >
      {/if}
      <button class="toast-close" onclick={dismissToast} aria-label="Dismiss">
        <Icon name="x" size={14} />
      </button>
    </div>
  {/if}
</Stage>

<style>
  .view-layer {
    position: absolute;
    inset: 0;
    overflow: hidden;
  }
  .view-layer.scrollable {
    overflow-y: auto;
    overflow-x: hidden;
    scroll-behavior: smooth;
    scroll-padding-top: 84px;
    -webkit-overflow-scrolling: touch;
  }
  @media (prefers-reduced-motion: reduce) {
    .view-layer.scrollable {
      scroll-behavior: auto;
    }
  }

  .toast {
    position: absolute;
    left: 50%;
    bottom: 28px;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 12px 16px;
    background: var(--toast-bg);
    color: var(--toast-ink);
    border: 1px solid var(--toast-border);
    border-radius: 10px;
    font-size: 13px;
    line-height: 1.35;
    font-weight: 500;
    box-shadow: var(--shadow-md);
    z-index: 200;
  }
  .toast-action {
    color: var(--accent);
    font-weight: 700;
    font-size: 13px;
    line-height: 1.35;
    text-decoration: underline;
    text-underline-offset: 3px;
  }
  .toast-close {
    display: inline-flex;
    color: var(--toast-muted);
    opacity: 0.85;
  }
  .toast-close:hover {
    color: var(--toast-ink);
    opacity: 1;
  }
</style>

<script>
  import { onDestroy, onMount } from 'svelte'
  import { fade, scale } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import Icon from '../lib/Icon.svelte'
  import { focusDialog } from '../lib/dialog.js'

  let { src, poster = '', onclose } = $props()

  let videoEl = $state()
  const reducedMotion =
    typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

  function close() {
    videoEl?.pause()
    onclose?.()
  }

  onMount(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        close()
      }
    }
    window.addEventListener('keydown', onKey)
    videoEl?.play().catch(() => {})
    return () => {
      window.removeEventListener('keydown', onKey)
    }
  })

  onDestroy(() => {
    videoEl?.pause()
  })
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<div
  class="scrim"
  role="presentation"
  in:fade={{ duration: reducedMotion ? 0 : 170 }}
  out:fade={{ duration: reducedMotion ? 0 : 140 }}
  onclick={(e) => e.target === e.currentTarget && close()}
>
  <div
    class="lightbox"
    role="dialog"
    aria-modal="true"
    aria-label="Auto Vision Checkout demo video"
    tabindex="-1"
    use:focusDialog
    in:scale={{ start: reducedMotion ? 1 : 0.96, duration: reducedMotion ? 0 : 190, easing: cubicOut }}
    out:scale={{ start: reducedMotion ? 1 : 0.97, duration: reducedMotion ? 0 : 130 }}
  >
    <!-- svelte-ignore a11y_click_events_have_key_events -->
    <div class="lightbox-bar" role="presentation" onclick={(e) => e.target === e.currentTarget && close()}>
      <span class="lightbox-title">Auto Vision Checkout · Demo</span>
      <button
        type="button"
        class="lightbox-close"
        onclick={close}
        aria-label="Close demo video"
        title="Close (Esc)"
      >
        <Icon name="x" size={20} />
      </button>
    </div>

    <div class="video-frame">
      <!-- svelte-ignore a11y_media_has_caption -->
      <video
        bind:this={videoEl}
        class="full-video"
        {src}
        poster={poster || undefined}
        controls
        autoplay
        playsinline
      ></video>
    </div>
  </div>
</div>

<style>
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 120;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: max(28px, env(safe-area-inset-top)) max(28px, env(safe-area-inset-right))
      max(28px, env(safe-area-inset-bottom)) max(28px, env(safe-area-inset-left));
    background: rgba(8, 10, 8, 0.86);
    cursor: pointer;
  }

  .lightbox {
    width: min(1240px, 88vw, calc((100dvh - 140px) * 16 / 9));
    display: flex;
    flex-direction: column;
    gap: 12px;
    cursor: default;
  }
  .lightbox:focus {
    outline: none;
  }

  .lightbox-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 0 2px;
  }

  .lightbox-title {
    font-size: 14px;
    font-weight: 500;
    color: rgba(244, 246, 241, 0.92);
    text-wrap: balance;
  }

  .lightbox-close {
    width: 44px;
    height: 44px;
    border-radius: 999px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: rgba(255, 255, 255, 0.12);
    border: 1px solid rgba(255, 255, 255, 0.22);
    color: #f4f6f1;
    cursor: pointer;
    flex-shrink: 0;
    transition: background-color 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
  }
  .lightbox-close:hover {
    background: rgba(255, 255, 255, 0.22);
    border-color: rgba(255, 255, 255, 0.4);
  }
  .lightbox-close:active {
    transform: scale(0.95);
  }
  .lightbox-close:focus-visible {
    outline: 2px solid #f4f6f1;
    outline-offset: 2px;
  }

  .video-frame {
    width: 100%;
    aspect-ratio: 16 / 9;
    border-radius: 14px;
    overflow: hidden;
    background: #111311;
    border: 1px solid rgba(255, 255, 255, 0.16);
    box-shadow: 0 28px 80px rgba(0, 0, 0, 0.65);
  }

  .full-video {
    width: 100%;
    height: 100%;
    display: block;
    object-fit: contain;
    background: #111311;
  }
</style>

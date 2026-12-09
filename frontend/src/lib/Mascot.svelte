<script>
  let { mood = 'idle', size = 16, bubble = '', dark = false } = $props()

  // All poses share a footprint so state changes don't shift the layout.
  const poses = {
    idle: {
      limbs: 'M33 69Q20 70 15 81M95 69q13 1 18 12M48 104l-1 10m33-10 1 10',
      face: 'M50 62v4m28-4v4M57 78q7 7 14 0',
    },
    scan: {
      limbs: 'M33 67Q22 62 18 55M95 68q12-5 15-12M48 104l-1 10m33-10 1 10',
      face: 'M46 64l10 2m16 0 10-2M61 78h6',
      accent: 'M14 46V36h10m90 10V36h-10',
    },
    cheer: {
      limbs: 'M33 68Q20 62 17 50M95 68q13-6 16-18M48 104l-1 10m33-10 1 10',
      face: 'M46 65q5-8 10 0m16 0q5-8 10 0M56 77h16q-1 10-8 10t-8-10Z',
      accent: 'M16 34v12m-6-6h12M109 34v12m-6-6h12',
    },
    oops: {
      limbs: 'M33 69Q20 70 15 81M95 69q13-4 15-16M48 104l-1 10m33-10 1 10',
      face: 'M51 63v3m26-3v3M64 75q-4 0-4 4t4 4 4-4-4-4Z',
      accent: 'M107 42l4-8m2 13 7-4',
    },
  }
  const pose = $derived(Object.hasOwn(poses, mood) ? poses[mood] : poses.idle)
</script>

<div class="mascot" class:dark style="font-size: {size}px">
  {#if bubble}
    <p class="bubble">{bubble}</p>
  {/if}

  <svg
    class="figure"
    viewBox="0 0 128 128"
    fill="none"
    stroke-width="4.1"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path d={pose.limbs} stroke="var(--byte-limbs)" />
    <path d="M36 23H88Q102 23 102 37v7H88" fill="#c7d8b8" stroke="#2b302b" />
    <path d="M36 23H89Q91 23 91 26v83l-9-6-9 6-9-6-9 6-9-6-10 6Z" fill="#fff0cf" stroke="#2b302b" />
    <path d="M46 38h23m-23 9h14" stroke="#8c8d7a" stroke-width="3.1" />
    <path d={pose.face} stroke="#2b302b" />
    {#if pose.accent}
      <path d={pose.accent} stroke="var(--byte-accent)" stroke-width="3.6" />
    {/if}
  </svg>
</div>

<style>
  .mascot {
    --bub-bg: var(--surface);
    --bub-border: var(--border);
    --bub-ink: var(--ink);
    --byte-limbs: #2b302b;
    --byte-accent: #d4402b;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 14px;
  }
  .mascot.dark {
    --bub-bg: var(--cam-bub-bg);
    --bub-border: var(--cam-bub-border);
    --bub-ink: var(--cam-ink);
    --byte-limbs: #c7d8b8;
    --byte-accent: #ff7963;
  }

  .bubble {
    position: relative;
    max-width: 280px;
    padding: 9px 14px;
    background: var(--bub-bg);
    border: 1px solid var(--bub-border);
    border-radius: 12px;
    font-size: max(13px, 0.8em);
    line-height: 1.4;
    font-weight: 500;
    text-align: center;
    color: var(--bub-ink);
  }
  .bubble::after {
    content: '';
    position: absolute;
    bottom: -5.5px;
    left: 50%;
    width: 10px;
    height: 10px;
    transform: translateX(-50%) rotate(45deg);
    background: var(--bub-bg);
    border-right: 1px solid var(--bub-border);
    border-bottom: 1px solid var(--bub-border);
  }

  .figure {
    display: block;
    width: 4em;
    height: 4em;
    flex: none;
  }
</style>

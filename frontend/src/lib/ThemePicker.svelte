<script>
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import { THEMES, getTheme } from './themes.js'
  import { app, setTheme } from './state.svelte.js'

  let { variant = 'topbar', align = 'right' } = $props()

  const listboxId = $derived(`theme-listbox-${variant}-${align}`)
  let open = $state(false)
  let activeIndex = $state(0)
  let triggerEl = $state()
  let menuEl = $state()
  let menuStyle = $state('')
  let openUp = $state(false)

  const current = $derived(getTheme(app.theme))

  function portal(node) {
    document.body.appendChild(node)
    return {
      destroy() {
        node.remove()
      },
    }
  }

  function updatePosition() {
    if (!triggerEl) return
    const rect = triggerEl.getBoundingClientRect()
    const gap = 8
    const margin = 12
    const menuW = 228
    const estimatedH = THEMES.length * 40 + 38
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const spaceAbove = rect.top - margin

    const flipUp = spaceBelow < estimatedH && spaceAbove > spaceBelow
    openUp = flipUp

    let left = align === 'right' ? rect.right - menuW : rect.left
    left = Math.max(margin, Math.min(left, window.innerWidth - margin - menuW))

    const vertical = flipUp
      ? `bottom: ${Math.round(window.innerHeight - rect.top + gap)}px;`
      : `top: ${Math.round(rect.bottom + gap)}px;`

    menuStyle = `left: ${Math.round(left)}px; ${vertical} width: ${menuW}px;`
  }

  async function openMenu() {
    open = true
    activeIndex = Math.max(0, THEMES.findIndex((t) => t.id === app.theme))
    updatePosition()
    await tick()
  }

  function closeMenu(restoreFocus = false) {
    if (!open) return
    open = false
    if (restoreFocus) triggerEl?.focus({ preventScroll: true })
  }

  function toggleMenu() {
    if (open) closeMenu()
    else openMenu()
  }

  function getOrigin(event) {
    if (event && (event.clientX || event.clientY)) {
      return { x: event.clientX, y: event.clientY }
    }
    const activeOpt = menuEl?.querySelector('.theme-opt.active')
    const el = activeOpt || triggerEl
    if (el) {
      const rect = el.getBoundingClientRect()
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
    }
    return null
  }

  function choose(theme, event = null) {
    const origin = getOrigin(event)
    setTheme(theme.id, origin, () => closeMenu(true))
  }

  function onTriggerKeydown(event) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) openMenu()
      else activeIndex = (activeIndex + (event.key === 'ArrowDown' ? 1 : -1) + THEMES.length) % THEMES.length
    } else if (event.key === 'Home' && open) {
      event.preventDefault()
      activeIndex = 0
    } else if (event.key === 'End' && open) {
      event.preventDefault()
      activeIndex = THEMES.length - 1
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!open) openMenu()
      else choose(THEMES[activeIndex])
    } else if (event.key === 'Tab' && open) {
      closeMenu()
    }
  }

  $effect(() => {
    if (!open) return
    const onPointerDown = (event) => {
      const target = event.target
      if (triggerEl?.contains(target) || menuEl?.contains(target)) return
      closeMenu()
    }
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        closeMenu(true)
      }
    }
    const onScrollOrResize = (event) => {
      if (event.type === 'scroll' && menuEl?.contains(event.target)) return
      updatePosition()
    }

    window.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('keydown', onKeyDown, true)
    window.addEventListener('resize', onScrollOrResize)
    window.addEventListener('scroll', onScrollOrResize, true)
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('keydown', onKeyDown, true)
      window.removeEventListener('resize', onScrollOrResize)
      window.removeEventListener('scroll', onScrollOrResize, true)
    }
  })
</script>

<button
  bind:this={triggerEl}
  type="button"
  role="combobox"
  class="theme-btn {variant}"
  class:open
  aria-haspopup="listbox"
  aria-expanded={open}
  aria-controls={open ? listboxId : undefined}
  aria-activedescendant={open ? `${listboxId}-opt-${THEMES[activeIndex]?.id}` : undefined}
  aria-label="Theme: {current.name}"
  title="Switch theme ({current.name})"
  onclick={toggleMenu}
  onkeydown={onTriggerKeydown}
>
  <span class="swatch-trio" aria-hidden="true">
    {#each current.swatches as color}
      <span class="swatch-dot" style="background: {color}"></span>
    {/each}
  </span>
  <span class="theme-label">{current.name}</span>
  <span class="theme-chev" class:flipped={open} aria-hidden="true">
    <Icon name="chevronDown" size={14} />
  </span>
</button>

{#if open}
  <div
    use:portal
    bind:this={menuEl}
    id={listboxId}
    class="theme-menu"
    class:up={openUp}
    role="listbox"
    aria-label="Choose theme"
    style={menuStyle}
  >
    <div class="theme-menu-head">
      <Icon name="palette" size={13} />
      <span>Theme</span>
    </div>
    {#each THEMES as theme, idx (theme.id)}
      <div
        id="{listboxId}-opt-{theme.id}"
        class="theme-opt"
        class:selected={theme.id === app.theme}
        class:active={idx === activeIndex}
        role="option"
        tabindex="-1"
        aria-selected={theme.id === app.theme}
        onpointerenter={() => (activeIndex = idx)}
        onclick={(e) => choose(theme, e)}
        onkeydown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            choose(theme)
          }
        }}
      >
        <span class="swatch-trio" aria-hidden="true">
          {#each theme.swatches as color}
            <span class="swatch-dot" style="background: {color}"></span>
          {/each}
        </span>
        <span class="opt-name">{theme.name}</span>
        <span class="opt-mode">{theme.mode === 'dark' ? 'Dark' : 'Light'}</span>
        {#if theme.id === app.theme}
          <span class="opt-check" aria-hidden="true"><Icon name="check" size={14} stroke={2.4} /></span>
        {/if}
      </div>
    {/each}
  </div>
{/if}

<style>
  .theme-btn {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--ink);
    font-family: var(--font);
    font-weight: 700;
    line-height: 1.25;
    flex-shrink: 0;
    transition: background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .theme-btn.topbar {
    height: 40px;
    padding: 0 12px;
    border-radius: 8px;
    font-size: 12px;
  }
  .theme-btn.pill {
    height: 38px;
    padding: 0 14px;
    border-radius: 999px;
    font-size: 13px;
    box-shadow: var(--shadow-sm);
  }
  .theme-btn:hover {
    background: var(--chip);
    border-color: var(--border-strong);
  }
  .theme-btn.open {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
  }

  .theme-label {
    white-space: nowrap;
    line-height: 1.3;
  }
  .theme-chev {
    display: inline-flex;
    color: var(--muted);
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), color 0.15s ease;
  }
  .theme-btn:hover .theme-chev,
  .theme-btn.open .theme-chev {
    color: var(--ink);
  }
  .theme-chev.flipped {
    transform: rotate(180deg);
  }

  .swatch-trio {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex-shrink: 0;
  }
  .swatch-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--ink) 24%, transparent);
  }

  .theme-menu {
    position: fixed;
    z-index: 340;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 6px;
    box-shadow: var(--shadow-lg);
    font-family: var(--font);
    animation: dropdownIn 0.15s cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .theme-menu.up {
    animation-name: dropdownUp;
  }
  .theme-menu-head {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 10px 7px;
    font-size: 11px;
    line-height: 1.3;
    font-weight: 700;
    letter-spacing: 0.7px;
    text-transform: uppercase;
    color: var(--muted);
    border-bottom: 1px solid var(--border);
    margin-bottom: 4px;
  }

  .theme-opt {
    width: 100%;
    min-height: 40px;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 9px 10px;
    border-radius: 8px;
    font-family: var(--font);
    font-size: 13px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--ink);
    text-align: left;
    cursor: pointer;
    user-select: none;
    transition: background-color 0.1s ease;
  }
  .theme-opt.active {
    background: var(--chip);
  }
  .theme-opt.selected {
    font-weight: 600;
  }
  .opt-name {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    line-height: 1.35;
  }
  .opt-mode {
    font-size: 11px;
    line-height: 1.3;
    font-weight: 500;
    color: var(--muted);
    flex-shrink: 0;
  }
  .opt-check {
    display: inline-flex;
    color: var(--accent);
    flex-shrink: 0;
  }

  @media (max-width: 1100px) {
    .theme-btn.pill {
      height: 32px;
      padding: 0 11px;
      gap: 6px;
    }
    .theme-btn.pill .theme-label {
      display: none;
    }
  }
  @media (max-width: 640px), (pointer: coarse) {
    .theme-btn.topbar {
      height: 44px;
      padding: 0 12px;
    }
    .theme-opt {
      min-height: 44px;
    }
  }
  @media (max-width: 640px) {
    .theme-btn.topbar .theme-label {
      display: none;
    }
  }
</style>

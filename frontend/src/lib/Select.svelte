<script>
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'

  let {
    value = $bindable(),
    options = [],
    id = undefined,
    ariaLabel = undefined,
    placeholder = 'Select…',
    disabled = false,
    compact = false,
    align = 'left',
    menuMinWidth = 0,
    onchange = undefined,
    class: className = '',
  } = $props()

  const uid = $props.id()
  const listboxId = `select-list-${uid}`
  let open = $state(false)
  let activeIndex = $state(-1)
  let triggerEl = $state()
  let menuEl = $state()
  let menuStyle = $state('')
  let openUp = $state(false)
  let typeQuery = ''
  let typeTimer

  const normalized = $derived(
    options.map((opt) =>
      typeof opt === 'string' || typeof opt === 'number'
        ? { value: opt, label: String(opt) }
        : { value: opt.value, label: opt.label ?? String(opt.value), meta: opt.meta, swatches: opt.swatches },
    ),
  )

  const selectedIndex = $derived(normalized.findIndex((o) => o.value === value))
  const selected = $derived(selectedIndex >= 0 ? normalized[selectedIndex] : null)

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
    const gap = 6
    const margin = 12
    const estimatedH = Math.min(280, normalized.length * 38 + 14)
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const spaceAbove = rect.top - margin

    const flipUp = spaceBelow < estimatedH && spaceAbove > spaceBelow
    openUp = flipUp

    const maxH = Math.max(120, Math.min(280, (flipUp ? spaceAbove : spaceBelow) - gap))
    const width = Math.max(rect.width, menuMinWidth)
    const maxW = Math.min(Math.max(width, 220), window.innerWidth - margin * 2)

    let left = align === 'right' ? rect.right - width : rect.left
    left = Math.max(margin, Math.min(left, window.innerWidth - margin - Math.min(width, maxW)))

    const vertical = flipUp
      ? `bottom: ${Math.round(window.innerHeight - rect.top + gap)}px;`
      : `top: ${Math.round(rect.bottom + gap)}px;`

    menuStyle = `left: ${Math.round(left)}px; ${vertical} min-width: ${Math.round(width)}px; max-width: ${Math.round(maxW)}px; max-height: ${Math.round(maxH)}px;`
  }

  async function openMenu() {
    if (disabled || normalized.length === 0) return
    open = true
    activeIndex = selectedIndex >= 0 ? selectedIndex : 0
    updatePosition()
    await tick()
    scrollActiveIntoView()
  }

  function closeMenu(restoreFocus = false) {
    if (!open) return
    open = false
    if (restoreFocus) triggerEl?.focus()
  }

  function toggleMenu() {
    if (open) closeMenu()
    else openMenu()
  }

  function pick(option) {
    const changed = value !== option.value
    value = option.value
    closeMenu(true)
    if (changed) onchange?.(option.value)
  }

  function scrollActiveIntoView() {
    if (!menuEl || activeIndex < 0) return
    const item = menuEl.querySelector(`[data-opt-idx="${activeIndex}"]`)
    item?.scrollIntoView({ block: 'nearest' })
  }

  function moveActive(delta) {
    if (!normalized.length) return
    activeIndex = (activeIndex + delta + normalized.length) % normalized.length
    tick().then(scrollActiveIntoView)
  }

  function onTriggerKeydown(event) {
    if (disabled) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) openMenu()
      else moveActive(event.key === 'ArrowDown' ? 1 : -1)
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!open) openMenu()
      else if (activeIndex >= 0 && normalized[activeIndex]) pick(normalized[activeIndex])
    } else if (event.key === 'Home' && open) {
      event.preventDefault()
      activeIndex = 0
      tick().then(scrollActiveIntoView)
    } else if (event.key === 'End' && open) {
      event.preventDefault()
      activeIndex = normalized.length - 1
      tick().then(scrollActiveIntoView)
    } else if (event.key === 'Tab' && open) {
      closeMenu()
    } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      clearTimeout(typeTimer)
      typeQuery += event.key.toLowerCase()
      typeTimer = setTimeout(() => (typeQuery = ''), 550)
      const matchIdx = normalized.findIndex((o) => o.label.toLowerCase().startsWith(typeQuery))
      if (matchIdx >= 0) {
        if (open) {
          activeIndex = matchIdx
          tick().then(scrollActiveIntoView)
        } else {
          pick(normalized[matchIdx])
        }
      }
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
  {id}
  class="select-trigger {className}"
  class:compact
  class:open
  {disabled}
  role="combobox"
  aria-haspopup="listbox"
  aria-controls={listboxId}
  aria-expanded={open}
  aria-label={ariaLabel}
  onclick={toggleMenu}
  onkeydown={onTriggerKeydown}
>
  <span class="select-value" class:placeholder={!selected}>
    {#if selected?.swatches}
      <span class="swatches" aria-hidden="true">
        {#each selected.swatches as color}
          <span class="swatch" style="background: {color}"></span>
        {/each}
      </span>
    {/if}
    <span class="select-label">{selected ? selected.label : placeholder}</span>
  </span>
  <span class="select-chev" class:flipped={open} aria-hidden="true">
    <Icon name="chevronDown" size={compact ? 14 : 15} />
  </span>
</button>

{#if open}
  <div
    use:portal
    bind:this={menuEl}
    id={listboxId}
    class="select-menu"
    class:up={openUp}
    class:compact
    role="listbox"
    aria-label={ariaLabel}
    style={menuStyle}
  >
    {#each normalized as opt, idx (opt.value)}
      <button
        type="button"
        class="select-opt"
        class:selected={opt.value === value}
        class:active={idx === activeIndex}
        role="option"
        aria-selected={opt.value === value}
        data-opt-idx={idx}
        onpointerenter={() => (activeIndex = idx)}
        onclick={() => pick(opt)}
      >
        {#if opt.swatches}
          <span class="swatches" aria-hidden="true">
            {#each opt.swatches as color}
              <span class="swatch" style="background: {color}"></span>
            {/each}
          </span>
        {/if}
        <span class="opt-label">{opt.label}</span>
        {#if opt.meta}
          <span class="opt-meta">{opt.meta}</span>
        {/if}
        {#if opt.value === value}
          <span class="opt-check" aria-hidden="true"><Icon name="check" size={14} stroke={2.4} /></span>
        {/if}
      </button>
    {/each}
  </div>
{/if}

<style>
  .select-trigger {
    width: 100%;
    height: 100%;
    min-height: 36px;
    padding: 0 12px 0 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    font-family: var(--font);
    font-size: 13px;
    line-height: 1.35;
    font-weight: 600;
    color: var(--ink);
    text-align: left;
    transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
  }
  .select-trigger.compact {
    min-height: 34px;
    padding: 0 10px 0 12px;
    font-size: 12.5px;
  }
  .select-trigger:hover:not(:disabled) {
    border-color: var(--border-strong);
    background: var(--surface-raised);
  }
  .select-trigger.open {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
  }
  .select-trigger:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .select-value {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    flex: 1;
  }
  .select-value.placeholder {
    color: var(--muted);
    font-weight: 400;
  }
  .select-label {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    line-height: 1.35;
  }

  .select-chev {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: var(--muted);
    flex-shrink: 0;
    transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), color 0.15s ease;
  }
  .select-trigger:hover .select-chev,
  .select-trigger.open .select-chev {
    color: var(--ink);
  }
  .select-chev.flipped {
    transform: rotate(180deg);
  }

  .select-menu {
    position: fixed;
    z-index: 320;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 5px;
    box-shadow: var(--shadow-md);
    overflow-y: auto;
    overscroll-behavior: contain;
    font-family: var(--font);
    animation: dropdownIn 0.15s cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .select-menu.up {
    animation-name: dropdownUp;
  }

  .select-opt {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 8px 10px;
    border-radius: 7px;
    font-family: var(--font);
    font-size: 13px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--ink);
    text-align: left;
    transition: background-color 0.1s ease, color 0.1s ease;
  }
  .select-menu.compact .select-opt {
    padding: 7px 10px;
    font-size: 12.5px;
  }
  .select-opt.active {
    background: var(--chip);
  }
  .select-opt.selected {
    font-weight: 600;
  }
  .opt-label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    line-height: 1.35;
  }
  .opt-meta {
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

  .swatches {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex-shrink: 0;
  }
  .swatch {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--ink) 22%, transparent);
  }
</style>

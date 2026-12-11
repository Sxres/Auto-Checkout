<script>
  import Icon from '../../lib/Icon.svelte'
  import ProductArt from '../../lib/ProductArt.svelte'
  import Modal from '../../lib/Modal.svelte'
  import Select from '../../lib/Select.svelte'
  import PageHead from './PageHead.svelte'
  import CaptureWizard from './CaptureWizard.svelte'
  import ProductMedia from './ProductMedia.svelte'
  import { app, toast } from '../../lib/state.svelte.js'
  import { CATEGORIES } from '../../lib/data.js'
  import { addProduct as apiAddProduct, editProduct as apiEditProduct, fetchProducts } from '../../lib/api.js'
  import { invalidateCaptures, prefetchCatalogRows, prefetchProductMedia } from '../../lib/capture.js'

  const CAPTURE_URL = import.meta.env.VITE_CAPTURE_API_URL

  let search = $state('')
  let category = $state('All categories')
  let status = $state('All statuses')
  let page = $state(0)
  let menuSku = $state(null)
  let addOpen = $state(false)
  let editSku = $state(null)
  let imagesSku = $state(null)
  let captureProduct = $state(null)
  let newName = $state('')
  let newCategory = $state(CATEGORIES[0])
  let newPrice = $state('')
  let saving = $state(false)
  let tbodyEl = $state()
  let tbodyHeight = $state(0)

  const categoryFilterOptions = ['All categories', ...CATEGORIES]
  const statusFilterOptions = ['All statuses', 'Ready', 'Needs images', 'Retired']
  const statusRank = (p) => (p.status === 'Retired' || p.retired ? 2 : p.status === 'Ready' ? 0 : 1)
  const MIN_ROW_H = 52
  const IDEAL_ROW_H = 54

  const thumbBg = { chip: 'var(--chip)', beige: 'var(--beige)', green: 'var(--green-bg)', amber: 'var(--amber-bg)' }
  const artFor = { Dairy: 'milk', 'Dairy alternatives': 'milk', Produce: 'apple', Drinks: 'water', Snacks: 'bar' }

  const liveProducts = $derived(
    app.products
      .filter((p) => p.status !== 'Retired' && !p.retired)
      .sort((a, b) => statusRank(a) - statusRank(b)),
  )
  const liveProductOptions = $derived(liveProducts.map((p) => ({ value: p.sku, label: p.name })))
  const readyCount = $derived(liveProducts.filter((p) => p.status === 'Ready').length)
  const needCount = $derived(liveProducts.filter((p) => p.status === 'Needs images').length)
  const categoryCount = $derived(new Set(app.products.map((p) => p.category)).size)
  const filtered = $derived(
    app.products
      .filter((p) => {
        const q = search.trim().toLowerCase()
        const matchQ = !q || p.name.toLowerCase().includes(q) || p.sku.toLowerCase().includes(q) || p.category.toLowerCase().includes(q)
        const matchC = category === 'All categories' || p.category === category
        const matchS = status === 'All statuses' || p.status === status
        return matchQ && matchC && matchS
      })
      .sort((a, b) => statusRank(a) - statusRank(b)),
  )
  const pageSize = $derived(tbodyHeight > 0 ? Math.max(4, Math.floor(tbodyHeight / MIN_ROW_H)) : 8)
  const rowHeight = $derived(
    tbodyHeight > 0 ? Math.min(62, Math.max(MIN_ROW_H, Math.floor(tbodyHeight / pageSize))) : IDEAL_ROW_H,
  )
  const pages = $derived(Math.max(1, Math.ceil(filtered.length / pageSize)))
  const visible = $derived(filtered.slice(page * pageSize, page * pageSize + pageSize))
  const rangeStart = $derived(filtered.length === 0 ? 0 : page * pageSize + 1)
  const rangeEnd = $derived(Math.min(filtered.length, (page + 1) * pageSize))
  const pageItems = $derived.by(() => {
    if (pages <= 7) return Array.from({ length: pages }, (_, i) => i)
    const last = pages - 1
    if (page <= 3) return [0, 1, 2, 3, 4, '…', last]
    if (page >= last - 3) return [0, '…', last - 4, last - 3, last - 2, last - 1, last]
    return [0, '…', page - 1, page, page + 1, '…', last]
  })
  const footerSummary = $derived.by(() => {
    if (filtered.length === 0) return ''
    const isFiltered = filtered.length < app.products.length
    if (pages > 1) {
      const range = rangeStart === rangeEnd ? `${rangeStart}` : `${rangeStart}–${rangeEnd}`
      return isFiltered
        ? `Showing ${range} of ${filtered.length} matching (${app.products.length} total)`
        : `Showing ${range} of ${filtered.length} products`
    }
    if (isFiltered) return `Showing ${filtered.length} of ${app.products.length} products`
    return `${filtered.length} ${filtered.length === 1 ? 'product' : 'products'}`
  })
  const imagesProduct = $derived(app.products.find((p) => p.sku === imagesSku) ?? null)
  const editing = $derived(app.products.find((p) => p.sku === editSku) ?? null)
  const formValid = $derived(newName.trim().length > 0 && Number(newPrice) >= 0 && newPrice !== '')

  const stats = $derived([
    {
      label: 'Products in catalog',
      value: app.products.length,
      delta: app.products.length
        ? `Across ${categoryCount} ${categoryCount === 1 ? 'category' : 'categories'}`
        : 'No products yet',
      tone: app.products.length ? 'green' : 'muted',
      icon: 'box',
    },
    {
      label: 'Ready to recognize',
      value: readyCount,
      delta: readyCount ? `Available at ${app.kioskName}` : 'Nothing ready yet',
      tone: readyCount ? 'green' : 'muted',
      icon: 'checkCircle',
    },
    {
      label: 'Need more images',
      value: needCount,
      delta: needCount ? 'Add photos before retraining' : 'All caught up',
      tone: needCount ? 'amber' : 'muted',
      icon: 'image',
    },
  ])

  $effect(() => {
    if (!tbodyEl) return
    const measure = () => {
      tbodyHeight = tbodyEl.clientHeight
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(tbodyEl)
    return () => ro.disconnect()
  })
  $effect(() => {
    if (!menuSku) return
    const onKey = (e) => {
      if (e.key === 'Escape') menuSku = null
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })
  $effect(() => {
    search
    category
    status
    page = 0
  })
  $effect(() => {
    if (page >= pages) page = pages - 1
  })
  $effect(() => {
    const skus = visible.filter((p) => p.photos > 0).map((p) => p.sku)
    if (skus.length > 0) prefetchCatalogRows(skus)
  })
  $effect(() => {
    if (app.catalogImagesRequest > 0) {
      app.catalogImagesRequest = 0
      openImages(null)
    }
  })

  function goToPage(next) {
    page = Math.max(0, Math.min(pages - 1, next))
    menuSku = null
  }

  function clearFilters() {
    search = ''
    category = 'All categories'
    status = 'All statuses'
  }

  async function refreshProducts() {
    app.products = await fetchProducts()
  }

  function openAdd() {
    newName = ''
    newPrice = ''
    newCategory = CATEGORIES[0]
    addOpen = true
  }

  function openEdit(sku) {
    const p = app.products.find((x) => x.sku === sku)
    if (!p) return
    editSku = sku
    newName = p.name
    newCategory = p.category
    newPrice = String(p.price ?? 0)
    menuSku = null
  }

  async function submitAdd() {
    if (!formValid) return
    const name = newName.trim()
    const price = Number(newPrice)
    const art = artFor[newCategory] ?? 'bar'
    if (CAPTURE_URL) {
      saving = true
      try {
        await apiAddProduct({ name, price, category: newCategory, art })
        await refreshProducts()
        addOpen = false
        toast(`Added “${name}” to the catalog.`)
      } catch (err) {
        toast(err.message ?? 'Could not add the product.')
      } finally {
        saving = false
      }
    } else {
      const num = app.products.length + 1
      app.products.push({
        sku: `PRD-${String(num).padStart(3, '0')}`,
        name,
        category: newCategory,
        photos: 0,
        status: 'Needs images',
        art,
        thumb: 'amber',
        price,
      })
      addOpen = false
      toast(`Added “${name}” to the catalog.`)
    }
  }

  async function submitEdit() {
    if (!formValid || !editing) return
    const name = newName.trim()
    const price = Number(newPrice)
    const art = artFor[newCategory] ?? editing.art
    if (CAPTURE_URL) {
      saving = true
      try {
        await apiEditProduct(editing.sku, { name, price, category: newCategory, art })
        await refreshProducts()
        editSku = null
        toast(`Updated “${name}”.`)
      } catch (err) {
        toast(err.message ?? 'Could not update the product.')
      } finally {
        saving = false
      }
    } else {
      Object.assign(editing, { name, price, category: newCategory, art })
      editSku = null
      toast(`Updated “${name}”.`)
    }
  }

  async function deleteProduct(sku) {
    const p = app.products.find((x) => x.sku === sku)
    if (!p) return
    menuSku = null
    if (CAPTURE_URL) {
      try {
        await apiEditProduct(sku, { retired: true })
        await refreshProducts()
        toast(`Retired “${p.name}”.`, {
          label: 'Undo',
          run: async () => {
            await apiEditProduct(sku, { retired: false })
            await refreshProducts()
          },
        })
      } catch (err) {
        toast(err.message ?? 'Could not retire the product.')
      }
    } else {
      const idx = app.products.findIndex((x) => x.sku === sku)
      const [removed] = app.products.splice(idx, 1)
      toast(`Removed “${removed.name}”.`, {
        label: 'Undo',
        run: () => app.products.splice(idx, 0, removed),
      })
    }
  }

  async function restoreProduct(sku) {
    const p = app.products.find((x) => x.sku === sku)
    if (!p) return
    menuSku = null
    if (CAPTURE_URL) {
      try {
        await apiEditProduct(sku, { retired: false })
        await refreshProducts()
        toast(`Restored “${p.name}”.`)
      } catch (err) {
        toast(err.message ?? 'Could not restore the product.')
      }
    }
  }

  async function captureDone(frames) {
    if (!captureProduct) return
    const name = captureProduct.name
    invalidateCaptures(captureProduct.sku)
    if (CAPTURE_URL) {
      await refreshProducts()
    } else {
      captureProduct.photos += frames
      captureProduct.status = 'Ready'
    }
    toast(`Recorded 7 clips for “${name}”, uploaded and annotated.`)
  }

  function openImages(sku) {
    imagesSku = sku ?? liveProducts.find((p) => p.status === 'Needs images')?.sku ?? liveProducts[0]?.sku ?? null
    menuSku = null
  }
</script>

<div class="page">
  <PageHead title="Product catalog" subtitle="Keep the items your kiosk knows up to date.">
    <button class="btn-red head-btn" onclick={openAdd}>Add product</button>
  </PageHead>

  <div class="stats">
    {#each stats as s}
      <div class="card stat">
        <span class="stat-label">{s.label}</span>
        <span class="stat-value tnum">{s.value}</span>
        <span class="stat-delta {s.tone}">{s.delta}</span>
        <span class="icon-chip stat-icon"><Icon name={s.icon} size={14} /></span>
      </div>
    {/each}
  </div>

  <div class="card table-card">
    <!-- Toolbar -->
    <div class="toolbar">
      <div class="search-wrap">
        <input class="field search" type="text" placeholder="Search products…" bind:value={search} aria-label="Search products" />
        <span class="search-icon"><Icon name="search" size={13} /></span>
      </div>
      <div class="select-wrap cat-select">
        <Select bind:value={category} options={categoryFilterOptions} ariaLabel="Filter by category" />
      </div>
      <div class="select-wrap status-select">
        <Select bind:value={status} options={statusFilterOptions} ariaLabel="Filter by status" />
      </div>
      <button class="btn-line manage-btn" onclick={() => openImages(null)}>Manage images</button>
    </div>

    <!-- Table -->
    <div class="table">
      <div class="trow thead">
        <span class="th">Product</span>
        <span class="th">SKU</span>
        <span class="th col-cat">Category</span>
        <span class="th col-img">Images</span>
        <span class="th">Status</span>
        <span class="th"></span>
      </div>

      <div class="tbody" bind:this={tbodyEl} style="--row-h: {rowHeight}px">
        {#if app.products.length === 0}
          <div class="empty-state table-empty">
            <span class="icon-chip"><Icon name="box" size={18} /></span>
            <p class="empty-title">No products yet.</p>
            <p class="empty-sub">Add your first product so the kiosk can start recognizing items.</p>
            <button class="btn-red empty-btn" onclick={openAdd}>Add product</button>
          </div>
        {:else if filtered.length === 0}
          <div class="empty-state table-empty">
            <span class="icon-chip"><Icon name="search" size={18} /></span>
            <p class="empty-title">No products match your filters.</p>
            <p class="empty-sub">Try a different search, or clear the filters to see everything.</p>
            <button class="btn-line empty-btn" onclick={clearFilters}>Clear filters</button>
          </div>
        {:else}
          {#each visible as p, i (p.sku)}
            <div
              class="trow trow-click"
              class:menu-open={menuSku === p.sku}
              role="button"
              tabindex="0"
              aria-label="View media for {p.name}"
              onpointerenter={() => p.photos > 0 && prefetchProductMedia(p.sku)}
              onclick={() => openImages(p.sku)}
              onkeydown={(event) => {
                if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
                  event.preventDefault()
                  openImages(p.sku)
                }
              }}
            >
              <span class="product-cell">
                <span class="thumb" style="background: {thumbBg[p.thumb]}">
                  <ProductArt kind={p.art} size={22} />
                </span>
                <span class="name">{p.name}</span>
              </span>
              <span class="cell tnum">{p.sku}</span>
              <span class="cell col-cat">{p.category}</span>
              <span class="cell col-img tnum">{p.photos} photos</span>
              <span class="pill row-badge {p.status === 'Ready' ? 'pill-green' : p.status === 'Retired' ? 'pill-gray' : 'pill-amber'}">{p.status}</span>
              <span class="actions-cell">
                <button
                  class="dots"
                  onclick={(event) => {
                    event.stopPropagation()
                    menuSku = menuSku === p.sku ? null : p.sku
                  }}
                  aria-label="More actions for {p.name}"
                >
                  •••
                </button>
                {#if menuSku === p.sku}
                  <div class="row-menu" class:up={i >= visible.length - 2 && visible.length > 2} role="menu">
                    <button
                      class="menu-item"
                      role="menuitem"
                      onclick={(event) => {
                        event.stopPropagation()
                        openEdit(p.sku)
                      }}
                    >
                      <Icon name="gear" size={14} /> Edit product
                    </button>
                    {#if p.status !== 'Retired'}
                      <button
                        class="menu-item"
                        role="menuitem"
                        onclick={(event) => {
                          event.stopPropagation()
                          openImages(p.sku)
                        }}
                      >
                        <Icon name="image" size={14} /> Manage images
                      </button>
                      <button
                        class="menu-item danger"
                        role="menuitem"
                        onclick={(event) => {
                          event.stopPropagation()
                          deleteProduct(p.sku)
                        }}
                      >
                        <Icon name="x" size={14} /> Retire product
                      </button>
                    {:else}
                      <button
                        class="menu-item"
                        role="menuitem"
                        onclick={(event) => {
                          event.stopPropagation()
                          restoreProduct(p.sku)
                        }}
                      >
                        <Icon name="refresh" size={14} /> Restore product
                      </button>
                    {/if}
                  </div>
                {/if}
              </span>
            </div>
          {/each}
        {/if}
      </div>
    </div>

    {#if menuSku}
      <div class="menu-catcher" onclick={() => (menuSku = null)} role="presentation"></div>
    {/if}

    {#if filtered.length > 0}
      <div class="table-footer">
        <span class="footer-count tnum">{footerSummary}</span>
        {#if pages > 1}
          <nav class="pagination" aria-label="Product catalog pages">
            <button class="page-btn" aria-label="Previous page" disabled={page === 0} onclick={() => goToPage(page - 1)}>‹</button>
            {#each pageItems as item}
              {#if item === '…'}
                <span class="page-ellipsis" aria-hidden="true">…</span>
              {:else}
                <button
                  class="page-btn tnum"
                  class:active={item === page}
                  aria-label="Page {item + 1}"
                  aria-current={item === page ? 'page' : undefined}
                  onclick={() => goToPage(item)}
                >
                  {item + 1}
                </button>
              {/if}
            {/each}
            <button class="page-btn" aria-label="Next page" disabled={page === pages - 1} onclick={() => goToPage(page + 1)}>›</button>
          </nav>
        {/if}
      </div>
    {/if}
  </div>
</div>

{#if addOpen}
  <Modal title="Add product" onclose={() => (addOpen = false)}>
    {#snippet footer()}
      <button class="btn-line modal-btn" onclick={() => (addOpen = false)}>Cancel</button>
      <button class="btn-red modal-btn" disabled={!formValid || saving} onclick={submitAdd}>Add product</button>
    {/snippet}
    <label class="form-label" for="np-name">Product name</label>
    <input id="np-name" class="field form-input" type="text" placeholder="e.g. Sparkling water 500 mL" bind:value={newName} />
    <label class="form-label" for="np-price">Price (USD)</label>
    <input id="np-price" class="field form-input" type="number" min="0" step="0.01" placeholder="e.g. 1.99" bind:value={newPrice} />
    <label class="form-label" for="np-cat">Category</label>
    <div class="select-wrap form-select">
      <Select id="np-cat" bind:value={newCategory} options={CATEGORIES} ariaLabel="Category" />
    </div>
    <p class="form-note">New products start as “Needs images” until you add training photos.</p>
  </Modal>
{/if}

{#if editing}
  <Modal title="Edit product" onclose={() => (editSku = null)}>
    {#snippet footer()}
      <button class="btn-line modal-btn" onclick={() => (editSku = null)}>Cancel</button>
      <button class="btn-red modal-btn" disabled={!formValid || saving} onclick={submitEdit}>Save changes</button>
    {/snippet}
    <label class="form-label" for="ep-name">Product name</label>
    <input id="ep-name" class="field form-input" type="text" bind:value={newName} />
    <label class="form-label" for="ep-price">Price (USD)</label>
    <input id="ep-price" class="field form-input" type="number" min="0" step="0.01" bind:value={newPrice} />
    <label class="form-label" for="ep-cat">Category</label>
    <div class="select-wrap form-select">
      <Select id="ep-cat" bind:value={newCategory} options={CATEGORIES} ariaLabel="Category" />
    </div>
    <p class="form-note">SKU {editing.sku} and its class ID stay the same.</p>
  </Modal>
{/if}

{#if imagesProduct}
  <Modal title="Manage images" width={860} fit onclose={() => (imagesSku = null)}>
    {#snippet footer()}
      <button class="btn-line modal-btn" onclick={() => (imagesSku = null)}>Done</button>
      <button class="btn-red modal-btn" disabled={imagesProduct.status === 'Retired'} onclick={() => { captureProduct = imagesProduct; imagesSku = null }}>
        <Icon name="video" size={15} /> Start guided capture
      </button>
    {/snippet}
    <label class="form-label" for="img-prod">Product</label>
    <div class="select-wrap form-select">
      <Select id="img-prod" bind:value={imagesSku} options={liveProductOptions} ariaLabel="Product" />
    </div>
    <div class="img-status">
      <span class="img-thumb" style="background: {thumbBg[imagesProduct.thumb]}">
        <ProductArt kind={imagesProduct.art} size={26} />
      </span>
      <div>
        <p class="img-count">{imagesProduct.photos} photos</p>
        <p class="img-note">
          {imagesProduct.status === 'Ready' ? 'Ready to recognize.' : 'Record a guided video session to make this product ready.'}
        </p>
      </div>
      <span class="pill {imagesProduct.status === 'Ready' ? 'pill-green' : imagesProduct.status === 'Retired' ? 'pill-gray' : 'pill-amber'} img-badge">{imagesProduct.status}</span>
    </div>
    {#key imagesSku}
      <ProductMedia sku={imagesSku} />
    {/key}
  </Modal>
{/if}

{#if captureProduct}
  <CaptureWizard product={captureProduct} onclose={() => (captureProduct = null)} ondone={captureDone} />
{/if}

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

  .stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: clamp(14px, 2vw, 24px);
    flex-shrink: 0;
  }
  .stat {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: clamp(5px, 0.8vh, 10px);
    padding: clamp(12px, 1.6vh, 18px) 20px;
  }
  .stat-label {
    font-size: 13px;
    line-height: 1.35;
    color: var(--muted);
    padding-right: 36px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stat-value {
    font-size: clamp(20px, 2.4vh, 24px);
    line-height: 1.2;
    font-weight: 600;
    letter-spacing: -0.3px;
  }
  .stat-delta {
    font-size: 12px;
    line-height: 1.35;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stat-delta.green {
    color: var(--green);
  }
  .stat-delta.amber {
    color: var(--amber);
  }
  .stat-delta.muted {
    color: var(--muted);
    font-weight: 500;
  }
  .stat-icon {
    position: absolute;
    right: 16px;
    top: clamp(12px, 1.5vh, 16px);
  }

  .table-card {
    position: relative;
    flex: 1;
    min-height: 0;
    margin-top: clamp(12px, 1.8vh, 20px);
    display: flex;
    flex-direction: column;
    padding: clamp(14px, 2vh, 22px) 22px clamp(12px, 1.6vh, 18px);
    overflow: hidden;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    flex-shrink: 0;
  }
  .search-wrap {
    position: relative;
    flex: 1;
    min-width: 180px;
    height: clamp(36px, 4.4vh, 42px);
  }
  .search {
    width: 100%;
    height: 100%;
    padding-right: 40px;
    font-weight: 400;
  }
  .search-icon {
    position: absolute;
    right: 14px;
    top: 50%;
    transform: translateY(-50%);
    display: flex;
    color: var(--muted);
    pointer-events: none;
  }
  .select-wrap {
    position: relative;
    height: clamp(36px, 4.4vh, 42px);
  }
  .cat-select {
    width: 176px;
  }
  .status-select {
    width: 176px;
  }
  .manage-btn {
    height: clamp(36px, 4.4vh, 42px);
    padding: 0 18px;
    font-size: 13px;
    white-space: nowrap;
  }

  .table {
    margin-top: clamp(10px, 1.6vh, 18px);
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
  }
  .tbody {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .trow {
    position: relative;
    display: grid;
    grid-template-columns: minmax(180px, 2.4fr) 1fr 1fr 0.8fr 130px 40px;
    align-items: center;
    gap: 12px;
    padding: 0 8px;
    flex: 0 0 auto;
    height: var(--row-h, 54px);
  }
  .tbody > .trow + .trow {
    border-top: 1px solid var(--border);
  }
  .trow-click {
    cursor: pointer;
    border-radius: 6px;
    transition: background-color 0.12s ease;
  }
  .trow-click:hover {
    background: color-mix(in srgb, var(--chip) 55%, transparent);
  }
  .trow.menu-open {
    z-index: 25;
  }
  .thead {
    flex: 0 0 auto;
    height: clamp(28px, 3.6vh, 36px);
    border-bottom: 1px solid var(--border);
  }
  .th {
    font-size: 11px;
    line-height: 1.3;
    color: var(--muted);
  }
  .product-cell {
    display: flex;
    align-items: center;
    gap: 15px;
    min-width: 0;
  }
  .thumb {
    width: clamp(32px, 4vh, 38px);
    height: clamp(32px, 4vh, 38px);
    flex-shrink: 0;
    border-radius: 8px;
    color: var(--ink);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .name {
    font-size: 14px;
    line-height: 1.35;
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cell {
    font-size: 12.5px;
    line-height: 1.35;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-badge {
    width: 112px;
    height: 26px;
    font-size: 12px;
  }
  .actions-cell {
    position: relative;
    display: flex;
    justify-content: flex-end;
  }
  .dots {
    font-size: 14px;
    line-height: 1.2;
    letter-spacing: 1px;
    color: var(--muted);
    padding: 4px 6px;
    border-radius: 6px;
    transition: color 0.12s ease, background-color 0.12s ease;
  }
  .dots:hover {
    color: var(--ink);
    background: var(--chip);
  }

  .menu-catcher {
    position: fixed;
    inset: 0;
    z-index: 15;
  }
  .row-menu {
    position: absolute;
    right: 0;
    top: 32px;
    width: 188px;
    background: var(--surface-raised);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 5px;
    z-index: 20;
    box-shadow: var(--shadow-md);
    animation: dropdownIn 0.15s cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .row-menu.up {
    top: auto;
    bottom: 32px;
    animation-name: dropdownUp;
  }
  .menu-item {
    display: flex;
    align-items: center;
    gap: 9px;
    width: 100%;
    padding: 8px 10px;
    border-radius: 7px;
    font-size: 13px;
    line-height: 1.35;
    font-weight: 500;
    color: var(--ink);
    text-align: left;
    transition: background-color 0.12s ease;
  }
  .menu-item:hover {
    background: var(--chip);
  }
  .menu-item.danger {
    color: var(--danger);
  }

  .table-empty {
    flex: 1;
    padding: 40px 24px;
  }
  .empty-btn {
    margin-top: 18px;
    height: 42px;
    padding: 0 22px;
    font-size: 13px;
  }
  .table-footer {
    margin-top: auto;
    padding-top: clamp(10px, 1.4vh, 14px);
    border-top: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-shrink: 0;
  }
  .footer-count {
    font-size: 12px;
    line-height: 1.35;
    color: var(--muted);
  }
  .pagination {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .page-btn {
    min-width: 32px;
    height: 32px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid transparent;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: 500;
    line-height: 1.2;
    color: var(--muted);
    transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .page-btn:hover:not(.active) {
    background: var(--chip);
    color: var(--ink);
  }
  .page-btn.active {
    background: var(--accent);
    color: var(--accent-ink);
    border-color: var(--accent);
  }
  .page-btn:disabled {
    opacity: 0.35;
    pointer-events: none;
  }
  .page-ellipsis {
    min-width: 24px;
    height: 32px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    color: var(--muted);
    user-select: none;
  }

  .form-label {
    display: block;
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    margin-bottom: 8px;
  }
  .form-input {
    width: 100%;
    font-weight: 400;
    margin-bottom: 18px;
  }
  .form-select {
    width: 100%;
    margin-bottom: 16px;
  }
  .form-note {
    font-size: 12px;
    line-height: 1.5;
    color: var(--muted);
  }
  .modal-btn {
    height: 42px;
    padding: 0 20px;
    font-size: 13px;
  }
  .img-status {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 16px;
    background: var(--bg);
    border-radius: 10px;
    flex-shrink: 0;
  }
  .img-thumb {
    width: 48px;
    height: 48px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--ink);
    flex-shrink: 0;
  }
  .img-count {
    font-size: 15px;
    font-weight: 500;
    margin-bottom: 4px;
  }
  .img-note {
    font-size: 12px;
    color: var(--muted);
    line-height: 1.4;
  }
  .img-badge {
    margin-left: auto;
    height: 26px;
    padding: 0 12px;
    font-size: 12px;
    flex-shrink: 0;
  }

  @media (max-width: 1000px) {
    .trow {
      grid-template-columns: minmax(140px, 2fr) 1fr 120px 40px;
    }
    .col-cat,
    .col-img {
      display: none;
    }
  }
  @media (max-width: 640px) {
    .search-wrap {
      min-width: 160px;
    }
    .trow {
      grid-template-columns: minmax(0, 1fr) 104px 36px;
      gap: 8px;
    }
    .trow > :nth-child(2) {
      display: none;
    }
  }
</style>

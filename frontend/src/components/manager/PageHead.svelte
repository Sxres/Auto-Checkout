<script>
  let { title, subtitle, children } = $props()
</script>

<div class="head">
  <div class="head-text">
    <h1 class="title">{title}</h1>
    <p class="subtitle">{subtitle}</p>
  </div>
  {#if children}
    <div class="actions">{@render children()}</div>
  {/if}
</div>

<style>
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    padding-top: clamp(12px, 2vh, 24px);
    margin-bottom: clamp(12px, 2vh, 22px);
    flex-shrink: 0;
  }
  .head-text {
    min-width: 0;
  }
  .title {
    font-size: clamp(22px, 2.8vh, 28px);
    line-height: 1.2;
    font-weight: 600;
    letter-spacing: -0.3px;
    color: var(--ink);
  }
  .subtitle {
    margin-top: clamp(4px, 0.8vh, 8px);
    font-size: 13px;
    line-height: 1.4;
    color: var(--muted);
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-shrink: 0;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  @media (max-width: 760px) {
    .head {
      flex-direction: column;
      align-items: flex-start;
      gap: 12px;
    }
    .actions {
      justify-content: flex-start;
    }
  }
</style>

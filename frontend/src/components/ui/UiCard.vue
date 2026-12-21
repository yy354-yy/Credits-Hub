<script setup lang="ts">
withDefaults(
  defineProps<{
    title?: string
    description?: string
    /** 紧凑内边距，适合表格卡 */
    flush?: boolean
    /** 去掉卡片内边距（表格/列表直接贴边） */
    bare?: boolean
  }>(),
  { flush: false, bare: false },
)
</script>

<template>
  <section class="ui-card" :class="{ 'is-flush': flush, 'is-bare': bare }">
    <header v-if="title || description || $slots.header || $slots.actions" class="ui-card__head">
      <slot name="header">
        <div class="ui-card__heading">
          <h2 v-if="title" class="ui-card__title">{{ title }}</h2>
          <p v-if="description" class="ui-card__desc">{{ description }}</p>
        </div>
        <div v-if="$slots.actions" class="ui-card__actions">
          <slot name="actions" />
        </div>
      </slot>
    </header>
    <div class="ui-card__body">
      <slot />
    </div>
    <footer v-if="$slots.footer" class="ui-card__foot">
      <slot name="footer" />
    </footer>
  </section>
</template>

<style scoped>
.ui-card {
  min-width: 0;
  background: var(--card);
  color: var(--card-foreground);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  box-shadow: var(--surface-shadow);
  overflow: hidden;
}

.ui-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--gap-3);
  padding: 18px 20px 0;
}

.ui-card.is-flush .ui-card__head {
  padding: 14px 16px 0;
}

.ui-card__heading {
  min-width: 0;
}

.ui-card__title {
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
  letter-spacing: -0.005em;
}

.ui-card__desc {
  margin-top: 2px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 19px;
}

.ui-card__actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.ui-card__body {
  padding: 16px 20px 20px;
  min-width: 0;
}

.ui-card.is-flush .ui-card__body {
  padding: 12px 16px 16px;
}

.ui-card.is-bare .ui-card__body {
  padding: 0;
}

.ui-card__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--gap-2);
  padding: 12px 16px;
  border-top: 1px solid var(--border);
  background: color-mix(in oklch, var(--secondary) 55%, var(--card));
}

@media (max-width: 767px) {
  .ui-card__head {
    padding: 14px 14px 0;
  }

  .ui-card__body {
    padding: 12px 14px 16px;
  }

  .ui-card.is-flush .ui-card__body {
    padding: 10px 14px 14px;
  }
}
</style>

<script setup lang="ts">
withDefaults(defineProps<{ keys?: string[]; size?: 'sm' | 'md' }>(), { size: 'sm' })
</script>

<template>
  <kbd v-if="keys && keys.length" class="ui-kbd" :class="`ui-kbd--${size}`">
    <template v-for="(key, index) in keys" :key="key + index">
      <span v-if="index > 0" class="ui-kbd__plus" aria-hidden="true">+</span>
      <span class="ui-kbd__key">{{ key }}</span>
    </template>
  </kbd>
  <kbd v-else class="ui-kbd" :class="`ui-kbd--${size}`"><slot /></kbd>
</template>

<style scoped>
.ui-kbd {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 5px;
  border: 1px solid var(--border);
  border-bottom-width: 2px;
  border-radius: 5px;
  background: var(--secondary);
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 14px;
  white-space: nowrap;
}

.ui-kbd--md {
  font-size: 11.5px;
  padding: 3px 6px;
}

.ui-kbd__plus {
  color: var(--muted);
  font-size: 9px;
}
</style>

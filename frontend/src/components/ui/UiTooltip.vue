<script setup lang="ts">
withDefaults(
  defineProps<{
    label: string
    side?: 'top' | 'bottom' | 'left' | 'right'
    delay?: number
  }>(),
  { side: 'top', delay: 120 },
)
</script>

<template>
  <span class="ui-tip" :class="`ui-tip--${side}`" :style="{ '--tip-delay': `${delay}ms` }">
    <slot />
    <span class="ui-tip__bubble" role="tooltip">{{ label }}</span>
  </span>
</template>

<style scoped>
.ui-tip {
  position: relative;
  display: inline-flex;
  align-items: center;
}

.ui-tip__bubble {
  position: absolute;
  z-index: 90;
  max-width: 240px;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  font-size: 11.5px;
  line-height: 16px;
  white-space: nowrap;
  opacity: 0;
  transform: translateY(2px);
  pointer-events: none;
  transition:
    opacity var(--motion-fast) var(--motion-ease),
    transform var(--motion-fast) var(--motion-ease);
  transition-delay: 0ms;
}

.ui-tip:hover .ui-tip__bubble,
.ui-tip:focus-within .ui-tip__bubble {
  opacity: 1;
  transform: none;
  transition-delay: var(--tip-delay);
}

.ui-tip--top .ui-tip__bubble {
  bottom: calc(100% + 7px);
  left: 50%;
  translate: -50% 0;
}

.ui-tip--bottom .ui-tip__bubble {
  top: calc(100% + 7px);
  left: 50%;
  translate: -50% 0;
}

.ui-tip--left .ui-tip__bubble {
  right: calc(100% + 7px);
  top: 50%;
  translate: 0 -50%;
}

.ui-tip--right .ui-tip__bubble {
  left: calc(100% + 7px);
  top: 50%;
  translate: 0 -50%;
}

@media (prefers-reduced-motion: reduce) {
  .ui-tip__bubble {
    transition: none;
  }
}
</style>

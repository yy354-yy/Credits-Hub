<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'outline' | 'destructive'
export type ButtonSize = 'sm' | 'md' | 'lg'

const props = withDefaults(
  defineProps<{
    variant?: ButtonVariant
    size?: ButtonSize
    type?: 'button' | 'submit' | 'reset'
    loading?: boolean
    disabled?: boolean
    block?: boolean
    iconOnly?: boolean
    /** 传入后渲染为 RouterLink，保留按钮外观 */
    to?: string
    ariaLabel?: string
    icon?: string
  }>(),
  { variant: 'secondary', size: 'md', type: 'button' },
)

const emit = defineEmits<{ (event: 'click', value: MouseEvent): void }>()

const isDisabled = computed(() => props.disabled || props.loading)
const tag = computed(() => (props.to ? RouterLink : 'button'))

function onClick(event: MouseEvent) {
  if (isDisabled.value) {
    event.preventDefault()
    return
  }
  emit('click', event)
}
</script>

<template>
  <component
    :is="tag"
    :to="to"
    class="ui-btn"
    :class="[`ui-btn--${variant}`, `ui-btn--${size}`, { 'is-block': block, 'is-icon': iconOnly, 'is-loading': loading }]"
    :type="to ? undefined : type"
    :disabled="to ? undefined : isDisabled"
    :aria-disabled="to && isDisabled ? 'true' : undefined"
    :aria-busy="loading ? 'true' : undefined"
    :aria-label="ariaLabel"
    @click="onClick"
  >
    <AppIcon v-if="loading" name="spinner" :size="size === 'sm' ? 13 : 15" class="spin" />
    <AppIcon v-else-if="icon" :name="icon" :size="size === 'sm' ? 13 : 15" />
    <slot />
  </component>
</template>

<style scoped>
.ui-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  font-family: var(--font);
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  text-decoration: none;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    border-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.ui-btn:hover {
  text-decoration: none;
}

.ui-btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.ui-btn:active:not(:disabled):not([aria-disabled='true']) {
  transform: translateY(0.5px);
}

.ui-btn:disabled,
.ui-btn[aria-disabled='true'] {
  opacity: 0.55;
  cursor: not-allowed;
  pointer-events: none;
}

.ui-btn--sm {
  height: 30px;
  padding: 0 10px;
  font-size: 12px;
  gap: 5px;
}

.ui-btn--md {
  height: 36px;
  padding: 0 14px;
  font-size: 13px;
}

.ui-btn--lg {
  height: 42px;
  padding: 0 18px;
  font-size: 14px;
}

.ui-btn.is-icon {
  width: 36px;
  padding: 0;
}

.ui-btn.is-icon.ui-btn--sm {
  width: 30px;
}

.ui-btn.is-icon.ui-btn--lg {
  width: 42px;
}

.ui-btn.is-block {
  width: 100%;
}

.ui-btn--primary {
  background: var(--primary);
  color: var(--primary-foreground);
  border-color: var(--primary);
  box-shadow: var(--surface-shadow);
}

.ui-btn--primary:hover:not(:disabled) {
  background: color-mix(in oklch, var(--primary) 88%, var(--foreground));
}

.ui-btn--secondary {
  background: var(--secondary);
  color: var(--secondary-foreground);
  border-color: var(--border);
}

.ui-btn--secondary:hover:not(:disabled) {
  background: var(--surface-hover);
  border-color: var(--border-hover);
}

.ui-btn--outline {
  background: transparent;
  color: var(--text);
  border-color: var(--border);
}

.ui-btn--outline:hover:not(:disabled) {
  background: var(--secondary);
  border-color: var(--border-hover);
}

.ui-btn--ghost {
  background: transparent;
  color: var(--text-secondary);
}

.ui-btn--ghost:hover:not(:disabled) {
  background: var(--secondary);
  color: var(--text);
}

.ui-btn--destructive {
  background: var(--destructive);
  color: var(--destructive-foreground);
  border-color: var(--destructive);
}

.ui-btn--destructive:hover:not(:disabled) {
  background: color-mix(in oklch, var(--destructive) 88%, var(--foreground));
}
</style>

<script setup lang="ts">
import { useAttrs, computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

defineOptions({ inheritAttrs: false })

withDefaults(
  defineProps<{
    modelValue?: string | number
    type?: string
    size?: 'sm' | 'md'
    invalid?: boolean
    disabled?: boolean
    id?: string
    placeholder?: string
    ariaLabel?: string
    /** 左侧内嵌图标名（AppIcon） */
    icon?: string
  }>(),
  { type: 'text', size: 'md', modelValue: '' },
)

const emit = defineEmits<{
  (event: 'update:modelValue', value: string): void
  (event: 'enter'): void
}>()

const attrs = useAttrs()
const inputAttrs = computed(() => attrs)
</script>

<template>
  <div class="ui-input" :class="[`ui-input--${size}`, { 'is-invalid': invalid, 'is-disabled': disabled }]">
    <AppIcon v-if="icon" name="search" :size="15" class="ui-input__icon" />
    <input
      :id="id"
      v-bind="inputAttrs"
      class="ui-input__control"
      :type="type"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      :aria-invalid="invalid ? 'true' : undefined"
      :aria-label="ariaLabel"
      @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
      @keyup.enter="emit('enter')"
    />
    <slot name="suffix" />
  </div>
</template>

<style scoped>
.ui-input {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  border: 1px solid var(--input);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text);
  transition:
    border-color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.ui-input--md {
  height: 36px;
  padding: 0 10px;
}

.ui-input--sm {
  height: 30px;
  padding: 0 8px;
}

.ui-input:hover:not(.is-disabled) {
  border-color: var(--border-hover);
}

.ui-input:focus-within {
  border-color: var(--ring);
  box-shadow: 0 0 0 3px color-mix(in oklch, var(--ring) 18%, transparent);
}

.ui-input.is-invalid {
  border-color: var(--danger);
}

.ui-input.is-disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.ui-input__icon {
  flex: none;
  color: var(--muted);
}

.ui-input__control {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: inherit;
  font-size: 13px;
}

.ui-input--sm .ui-input__control {
  font-size: 12.5px;
}

.ui-input__control::placeholder {
  color: var(--muted);
  opacity: 0.85;
}
</style>

<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue?: string | number
    options: { value: string | number; label: string; disabled?: boolean }[]
    id?: string
    size?: 'sm' | 'md'
    placeholder?: string
    disabled?: boolean
    ariaLabel?: string
  }>(),
  { modelValue: '', size: 'md' },
)

const emit = defineEmits<{ (event: 'update:modelValue', value: string): void }>()
</script>

<template>
  <div class="ui-select" :class="`ui-select--${size}`">
    <select
      :id="id"
      class="ui-select__control"
      :value="modelValue"
      :disabled="disabled"
      :aria-label="ariaLabel"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option v-if="placeholder" value="" disabled>{{ placeholder }}</option>
      <option
        v-for="option in options"
        :key="option.value"
        :value="option.value"
        :disabled="option.disabled"
      >
        {{ option.label }}
      </option>
    </select>
    <svg class="ui-select__chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
      <path d="M6 9l6 6 6-6" />
    </svg>
  </div>
</template>

<style scoped>
.ui-select {
  position: relative;
  display: flex;
  align-items: center;
  min-width: 0;
  border: 1px solid var(--input);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text);
  transition:
    border-color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.ui-select--md {
  height: 36px;
}

.ui-select--sm {
  height: 30px;
}

.ui-select:hover:not(:has(:disabled)) {
  border-color: var(--border-hover);
}

.ui-select:focus-within {
  border-color: var(--ring);
  box-shadow: 0 0 0 3px color-mix(in oklch, var(--ring) 18%, transparent);
}

.ui-select__control {
  width: 100%;
  height: 100%;
  padding: 0 30px 0 10px;
  border: 0;
  outline: none;
  appearance: none;
  background: transparent;
  color: inherit;
  font-size: 13px;
  cursor: pointer;
}

.ui-select--sm .ui-select__control {
  font-size: 12.5px;
}

.ui-select__control:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.ui-select__chevron {
  position: absolute;
  right: 9px;
  color: var(--muted);
  pointer-events: none;
}
</style>

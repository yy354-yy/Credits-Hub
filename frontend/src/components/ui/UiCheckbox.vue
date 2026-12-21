<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue?: boolean
    label?: string
    disabled?: boolean
    id?: string
    ariaLabel?: string
  }>(),
  { modelValue: false },
)

const emit = defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()
</script>

<template>
  <label class="ui-check" :class="{ 'is-disabled': disabled }">
    <input
      :id="id"
      class="ui-check__native"
      type="checkbox"
      :checked="modelValue"
      :disabled="disabled"
      :aria-label="ariaLabel"
      @change="emit('update:modelValue', ($event.target as HTMLInputElement).checked)"
    />
    <span class="ui-check__box" aria-hidden="true">
      <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
        <path d="M20 6L9 17l-5-5" />
      </svg>
    </span>
    <span v-if="label || $slots.default" class="ui-check__label"><slot>{{ label }}</slot></span>
  </label>
</template>

<style scoped>
.ui-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  user-select: none;
  min-height: 22px;
}

.ui-check.is-disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ui-check__native {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

.ui-check__box {
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  flex: none;
  border: 1px solid var(--input);
  border-radius: 4px;
  background: var(--card);
  color: transparent;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    border-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease);
}

.ui-check__native:checked + .ui-check__box {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--primary-foreground);
}

.ui-check__native:focus-visible + .ui-check__box {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.ui-check__label {
  font-size: 13px;
  color: var(--text-secondary);
}
</style>

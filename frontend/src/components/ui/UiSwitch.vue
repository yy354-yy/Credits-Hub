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
  <label class="ui-switch" :class="{ 'is-disabled': disabled }">
    <input
      :id="id"
      class="ui-switch__native"
      type="checkbox"
      role="switch"
      :checked="modelValue"
      :disabled="disabled"
      :aria-label="ariaLabel"
      @change="emit('update:modelValue', ($event.target as HTMLInputElement).checked)"
    />
    <span class="ui-switch__track" aria-hidden="true"><i /></span>
    <span v-if="label" class="ui-switch__label">{{ label }}</span>
  </label>
</template>

<style scoped>
.ui-switch {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  cursor: pointer;
  user-select: none;
  min-height: 24px;
}

.ui-switch.is-disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ui-switch__native {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}

.ui-switch__track {
  position: relative;
  width: 36px;
  height: 20px;
  flex: none;
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
  background: var(--secondary);
  transition:
    background-color var(--motion) var(--motion-ease),
    border-color var(--motion) var(--motion-ease);
}

.ui-switch__track i {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--muted);
  transition:
    transform var(--motion) var(--motion-ease),
    background-color var(--motion) var(--motion-ease);
}

.ui-switch__native:checked + .ui-switch__track {
  background: var(--primary);
  border-color: var(--primary);
}

.ui-switch__native:checked + .ui-switch__track i {
  transform: translateX(16px);
  background: var(--primary-foreground);
}

.ui-switch__native:focus-visible + .ui-switch__track {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.ui-switch__label {
  font-size: 13px;
  color: var(--text-secondary);
}
</style>

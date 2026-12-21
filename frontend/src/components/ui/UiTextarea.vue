<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue?: string
    id?: string
    rows?: number
    placeholder?: string
    invalid?: boolean
    disabled?: boolean
    ariaLabel?: string
  }>(),
  { modelValue: '', rows: 4 },
)

const emit = defineEmits<{ (event: 'update:modelValue', value: string): void }>()
</script>

<template>
  <textarea
    :id="id"
    class="ui-textarea"
    :class="{ 'is-invalid': invalid }"
    :rows="rows"
    :value="modelValue"
    :placeholder="placeholder"
    :disabled="disabled"
    :aria-invalid="invalid ? 'true' : undefined"
    :aria-label="ariaLabel"
    @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
  />
</template>

<style scoped>
.ui-textarea {
  display: block;
  width: 100%;
  min-height: 84px;
  padding: 9px 11px;
  border: 1px solid var(--input);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text);
  font: inherit;
  font-size: 13px;
  line-height: 20px;
  resize: vertical;
  transition:
    border-color var(--motion-fast) var(--motion-ease),
    box-shadow var(--motion-fast) var(--motion-ease);
}

.ui-textarea::placeholder {
  color: var(--muted);
  opacity: 0.85;
}

.ui-textarea:hover:not(:disabled) {
  border-color: var(--border-hover);
}

.ui-textarea:focus {
  outline: none;
  border-color: var(--ring);
  box-shadow: 0 0 0 3px color-mix(in oklch, var(--ring) 18%, transparent);
}

.ui-textarea.is-invalid {
  border-color: var(--danger);
}

.ui-textarea:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>

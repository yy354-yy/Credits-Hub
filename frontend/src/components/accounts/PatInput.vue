<script setup lang="ts">
import { ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

withDefaults(
  defineProps<{
    modelValue: string
    disabled?: boolean
  }>(),
  { disabled: false },
)

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const reveal = ref(false)

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLInputElement).value)
}
</script>

<template>
  <div class="field">
    <label class="field-label" for="pat-token">Qoder 访问令牌（PAT）</label>
    <div class="pat-input">
      <input
        id="pat-token"
        class="input"
        :type="reveal ? 'text' : 'password'"
        :value="modelValue"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        placeholder="粘贴在 Qoder 生成的访问令牌"
        :disabled="disabled"
        @input="onInput"
      />
      <button
        class="btn btn--icon btn--ghost pat-input__toggle"
        type="button"
        :aria-label="reveal ? '隐藏令牌' : '显示令牌'"
        :title="reveal ? '隐藏令牌' : '显示令牌'"
        :disabled="disabled"
        @click="reveal = !reveal"
      >
        <AppIcon :name="reveal ? 'eye-off' : 'eye'" :size="15" />
      </button>
    </div>
    <span class="field-hint">
      令牌只提交给本站后端校验，不进浏览器存储、不写日志；校验失败时输入会保留，方便修正后重试。
    </span>
  </div>
</template>

<style scoped>
.pat-input {
  position: relative;
}

.pat-input .input {
  padding-right: 42px;
}

.pat-input__toggle {
  position: absolute;
  top: 50%;
  right: 4px;
  transform: translateY(-50%);
}
</style>

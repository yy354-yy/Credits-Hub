<script setup lang="ts">
import { onBeforeUnmount } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

const props = withDefaults(
  defineProps<{
    modelValue: string
    fileOnly?: boolean
    fileName?: string
    disabled?: boolean
    /** 平台相关文案：不同渠道导入的东西不是一回事（登录态 JSON / API 口令 / AK-SK）。 */
    label?: string
    placeholder?: string
    hint?: string
  }>(),
  {
    fileName: '',
    disabled: false,
    label: '登录态 / 凭据',
    placeholder: '粘贴登录态 JSON 或凭据文本',
    hint: '前端不解析、不改写，整段原样提交给后端；后端校验失败时会给出人话原因，输入会保留。',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  file: [payload: { name: string; text: string }]
  error: [message: string]
}>()

const MAX_FILE_BYTES = 2 * 1024 * 1024

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLTextAreaElement).value)
}

async function onFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  await readFile(file)
}

let revision = 0
onBeforeUnmount(() => { revision++ })
async function readFile(file?: File) {
  if (!file || props.disabled) return
  const id = ++revision
  if (file.size > MAX_FILE_BYTES) {
    emit('error', '文件超过 2 MB，请选择更小的登录态 JSON 文件')
    return
  }
  try {
    const text = await file.text()
    if (id !== revision || props.disabled) return
    if (props.fileOnly) {
      try {
        const contents = JSON.parse(text)
        if (!contents || typeof contents !== 'object' || Array.isArray(contents)) throw Error()
      } catch {
        emit('error', '文件格式不正确，请重新选择 TRAE 登录文件')
        return
      }
    }
    if (!text.trim()) {
      emit('error', '文件内容为空，请重新导出后再选择')
      return
    }
    emit('file', { name: file.name, text })
  } catch {
    if (id === revision) emit('error', '读取文件失败，请重新选择文件')
  }
}
</script>

<template>
  <div class="field">
    <label class="field-label" :for="fileOnly ? undefined : 'import-auth-json'">{{ label }}</label>
    <textarea v-if="!fileOnly"
      id="import-auth-json"
      class="input import-input"
      :value="modelValue"
      rows="6"
      autocomplete="off"
      spellcheck="false"
      :placeholder="placeholder"
      :disabled="disabled"
      @input="onInput"
    ></textarea>
    <div class="import-input__row" :class="{ 'drop-area': fileOnly }"
      @dragover.prevent @drop.prevent="readFile($event.dataTransfer?.files[0])">
      <label class="btn btn--sm import-input__file" :class="{ 'is-disabled': disabled }">
        <AppIcon name="upload" :size="14" />
        选择文件
        <input
          class="sr-only"
          type="file"
          accept=".json,application/json,.txt,text/plain"
          :disabled="disabled"
          @change="onFile"
        />
      </label>
      <span v-if="fileName" class="small muted import-input__name" :title="fileName">{{ fileName }}</span>
      <span v-else-if="fileOnly" class="small muted">或拖入 storage.json</span>
      <span v-else-if="!fileOnly" class="small muted">粘贴或上传任选一种</span>
    </div>
    <span class="field-hint">{{ hint }}</span>
  </div>
</template>

<style scoped>
.drop-area { padding: 14px; border: 1px dashed var(--border); border-radius: 12px; flex-wrap: wrap; }

.import-input {
  min-height: 120px;
  resize: vertical;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  line-height: 18px;
}

.import-input__row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.import-input__file {
  cursor: pointer;
}

.import-input__file.is-disabled {
  opacity: 0.5;
  pointer-events: none;
}

.import-input__name {
  overflow: hidden;
  max-width: 100%;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

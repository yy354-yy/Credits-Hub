<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { trapTabKey } from '@/utils/focusTrap'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    width?: string
    closeOnEscape?: boolean
    closable?: boolean
  }>(),
  { width: '480px', closeOnEscape: true, closable: true },
)

const emit = defineEmits<{ close: [] }>()

const panel = ref<HTMLElement | null>(null)
let previousFocus: HTMLElement | null = null
let previousOverflow = ''

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (!props.closeOnEscape) return
    event.stopPropagation()
    emit('close')
    return
  }
  trapTabKey(event, panel.value)
}

async function activate() {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  document.addEventListener('keydown', onKeydown)
  await nextTick()
  panel.value?.focus()
}

function deactivate() {
  document.body.style.overflow = previousOverflow
  document.removeEventListener('keydown', onKeydown)
  previousFocus?.focus?.()
  previousFocus = null
}

watch(
  () => props.open,
  (open) => {
    if (open) void activate()
    else deactivate()
  },
)

onBeforeUnmount(() => {
  if (props.open) deactivate()
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" class="modal">
        <div
          ref="panel"
          class="modal__panel"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
          :style="{ maxWidth: width }"
        >
          <header class="modal__head">
            <h2 class="modal__title">{{ title }}</h2>
            <button
              v-if="closable"
              class="btn btn--icon btn--ghost"
              type="button"
              aria-label="关闭"
              @click="emit('close')"
            >
              <AppIcon name="x" :size="17" />
            </button>
          </header>
          <div class="modal__body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal__foot">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 8vh 16px 24px;
  background: var(--overlay);
  overflow-y: auto;
}

.modal__panel {
  width: 100%;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow);
  outline: none;
}

.modal__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
}

.modal__title {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
}

.modal__body {
  padding: 20px;
}

.modal__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 14px 20px;
  border-top: 1px solid var(--border);
  flex-wrap: wrap;
}

.modal-enter-active,
.modal-leave-active {
  transition: opacity 160ms ease;
}

.modal-enter-active .modal__panel,
.modal-leave-active .modal__panel {
  transition: transform 160ms ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-from .modal__panel,
.modal-leave-to .modal__panel {
  transform: translateY(8px);
}

@media (max-width: 767px) {
  .modal {
    padding: 4vh 12px 16px;
  }
}
</style>

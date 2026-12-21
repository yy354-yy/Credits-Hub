<script setup lang="ts">
import { nextTick, ref, watch, onBeforeUnmount } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { trapTabKey } from '@/utils/focusTrap'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    description?: string
    width?: string
    /** 按 Escape 是否关闭；默认 true */
    dismissible?: boolean
    labelledBy?: string
  }>(),
  { width: '460px', dismissible: true },
)

const emit = defineEmits<{ (event: 'close'): void }>()

const panelRef = ref<HTMLElement | null>(null)
let restoreFocus: HTMLElement | null = null

function close() {
  emit('close')
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    if (props.dismissible) close()
    return
  }
  trapTabKey(event, panelRef.value)
}

watch(
  () => props.open,
  async (open) => {
    if (typeof document === 'undefined') return
    if (open) {
      restoreFocus = document.activeElement as HTMLElement | null
      document.addEventListener('keydown', onKeydown)
      await nextTick()
      const target = panelRef.value?.querySelector<HTMLElement>(
        'input, textarea, select, button, [href], [tabindex]:not([tabindex="-1"])',
      )
      ;(target ?? panelRef.value)?.focus()
    } else {
      document.removeEventListener('keydown', onKeydown)
      restoreFocus?.focus?.()
      restoreFocus = null
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="ui-dialog">
      <div v-if="open" class="ui-dialog" role="presentation">
        <div class="ui-dialog__scrim" aria-hidden="true" />
        <div
          ref="panelRef"
          class="ui-dialog__panel"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="labelledBy ?? 'ui-dialog-title'"
          :style="{ '--dialog-width': width }"
          tabindex="-1"
        >
          <header class="ui-dialog__head">
            <div class="ui-dialog__heading">
              <h2 :id="labelledBy ?? 'ui-dialog-title'" class="ui-dialog__title">{{ title }}</h2>
              <p v-if="description" class="ui-dialog__desc">{{ description }}</p>
            </div>
            <button class="ui-dialog__close" type="button" aria-label="关闭" @click="close">
              <AppIcon name="x" :size="16" />
            </button>
          </header>
          <div class="ui-dialog__body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="ui-dialog__foot">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.ui-dialog {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: grid;
  place-items: center;
  padding: 20px;
}

.ui-dialog__scrim {
  position: absolute;
  inset: 0;
  background: var(--overlay);
  backdrop-filter: blur(2px);
}

.ui-dialog__panel {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  width: min(var(--dialog-width, 460px), calc(100vw - 32px));
  max-height: min(86vh, 760px);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  overflow: hidden;
  outline: none;
}

.ui-dialog__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 17px 18px 12px;
}

.ui-dialog__title {
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
}

.ui-dialog__desc {
  margin-top: 2px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 19px;
}

.ui-dialog__close {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.ui-dialog__close:hover {
  background: var(--secondary);
  color: var(--text);
}

.ui-dialog__close:focus-visible {
  outline: 2px solid var(--ring);
}

.ui-dialog__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 4px 18px 18px;
  overflow-y: auto;
}

.ui-dialog__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 18px;
  border-top: 1px solid var(--border);
  background: color-mix(in oklch, var(--secondary) 45%, var(--popover));
}

.ui-dialog-enter-active,
.ui-dialog-leave-active {
  transition: opacity var(--motion) var(--motion-ease);
}

.ui-dialog-enter-from,
.ui-dialog-leave-to {
  opacity: 0;
}

.ui-dialog-enter-active .ui-dialog__panel {
  animation: ui-dialog-in var(--motion) var(--motion-ease);
}

@keyframes ui-dialog-in {
  from {
    opacity: 0;
    transform: translateY(6px) scale(0.985);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .ui-dialog-enter-active .ui-dialog__panel {
    animation: none;
  }
}
</style>

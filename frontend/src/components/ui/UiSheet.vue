<script setup lang="ts">
import { nextTick, ref, watch, onBeforeUnmount } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { trapTabKey } from '@/utils/focusTrap'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    description?: string
    side?: 'right' | 'left'
    width?: string
    dismissible?: boolean
  }>(),
  { side: 'right', width: '420px', dismissible: true },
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
    <Transition :name="`ui-sheet-${side}`">
      <div v-if="open" class="ui-sheet" :class="`ui-sheet--${side}`" role="presentation">
        <div class="ui-sheet__scrim" aria-hidden="true" />
        <aside
          ref="panelRef"
          class="ui-sheet__panel"
          role="dialog"
          aria-modal="true"
          aria-labelledby="ui-sheet-title"
          :style="{ '--sheet-width': width }"
          tabindex="-1"
        >
          <header class="ui-sheet__head">
            <div>
              <h2 id="ui-sheet-title" class="ui-sheet__title">{{ title }}</h2>
              <p v-if="description" class="ui-sheet__desc">{{ description }}</p>
            </div>
            <button class="ui-sheet__close" type="button" aria-label="关闭" @click="close">
              <AppIcon name="x" :size="16" />
            </button>
          </header>
          <div class="ui-sheet__body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="ui-sheet__foot">
            <slot name="footer" />
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.ui-sheet {
  position: fixed;
  inset: 0;
  z-index: 100;
}

.ui-sheet__scrim {
  position: absolute;
  inset: 0;
  background: var(--overlay);
  backdrop-filter: blur(2px);
}

.ui-sheet__panel {
  position: absolute;
  top: 0;
  bottom: 0;
  display: flex;
  flex-direction: column;
  width: min(var(--sheet-width, 420px), calc(100vw - 40px));
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  outline: none;
}

.ui-sheet--right .ui-sheet__panel {
  right: 0;
  border-left: 1px solid var(--border);
  border-radius: var(--radius-lg) 0 0 var(--radius-lg);
}

.ui-sheet--left .ui-sheet__panel {
  left: 0;
  border-right: 1px solid var(--border);
  border-radius: 0 var(--radius-lg) var(--radius-lg) 0;
}

.ui-sheet__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 17px 18px 12px;
  border-bottom: 1px solid var(--border);
}

.ui-sheet__title {
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
}

.ui-sheet__desc {
  margin-top: 2px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 19px;
}

.ui-sheet__close {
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

.ui-sheet__close:hover {
  background: var(--secondary);
  color: var(--text);
}

.ui-sheet__close:focus-visible {
  outline: 2px solid var(--ring);
}

.ui-sheet__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 18px;
}

.ui-sheet__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 18px;
  border-top: 1px solid var(--border);
  background: color-mix(in oklch, var(--secondary) 45%, var(--popover));
}

.ui-sheet-right-enter-active,
.ui-sheet-right-leave-active,
.ui-sheet-left-enter-active,
.ui-sheet-left-leave-active {
  transition: opacity var(--motion) var(--motion-ease);
}

.ui-sheet-right-enter-active .ui-sheet__panel,
.ui-sheet-right-leave-active .ui-sheet__panel,
.ui-sheet-left-enter-active .ui-sheet__panel,
.ui-sheet-left-leave-active .ui-sheet__panel {
  transition: transform var(--motion) var(--motion-ease);
}

.ui-sheet-right-enter-from,
.ui-sheet-right-leave-to,
.ui-sheet-left-enter-from,
.ui-sheet-left-leave-to {
  opacity: 0;
}

.ui-sheet-right-enter-from .ui-sheet__panel,
.ui-sheet-right-leave-to .ui-sheet__panel {
  transform: translateX(24px);
}

.ui-sheet-left-enter-from .ui-sheet__panel,
.ui-sheet-left-leave-to .ui-sheet__panel {
  transform: translateX(-24px);
}

@media (prefers-reduced-motion: reduce) {
  .ui-sheet-right-enter-active .ui-sheet__panel,
  .ui-sheet-right-leave-active .ui-sheet__panel,
  .ui-sheet-left-enter-active .ui-sheet__panel,
  .ui-sheet-left-leave-active .ui-sheet__panel {
    transition: none;
  }
}
</style>

<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { useUiStore, type ToastKind } from '@/stores/ui'

const ui = useUiStore()

const iconByKind: Record<ToastKind, string> = {
  success: 'check',
  info: 'info',
  warning: 'alert-triangle',
  error: 'alert-circle',
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-host" aria-live="polite" aria-atomic="false">
      <TransitionGroup name="toast">
        <div
          v-for="toast in ui.toasts"
          :key="toast.id"
          class="toast"
          :class="`toast--${toast.kind}`"
          :role="toast.kind === 'error' ? 'alert' : 'status'"
        >
          <AppIcon :name="iconByKind[toast.kind]" :size="16" />
          <span class="toast__text">{{ toast.text }}</span>
          <button class="toast__close" type="button" aria-label="关闭提示" @click="ui.dismiss(toast.id)">
            <AppIcon name="x" :size="14" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-host {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 80;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-width: min(400px, calc(100vw - 32px));
  pointer-events: none;
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  box-shadow: var(--shadow);
  color: var(--text);
  font-size: 13px;
  line-height: 20px;
  pointer-events: auto;
}

.toast .icon {
  margin-top: 2px;
  flex: none;
}

.toast--success .icon {
  color: var(--success);
}

.toast--info .icon {
  color: var(--accent);
}

.toast--warning .icon {
  color: var(--warning);
}

.toast--error .icon {
  color: var(--danger);
}

.toast--error {
  border-color: var(--danger);
}

.toast__text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}

.toast__close {
  flex: none;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.toast__close:hover {
  background: var(--surface-raised);
  color: var(--text);
}

.toast-enter-active,
.toast-leave-active {
  transition:
    opacity 160ms ease,
    transform 160ms ease;
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

@media (max-width: 767px) {
  .toast-host {
    left: 16px;
    right: 16px;
    bottom: 16px;
    max-width: none;
  }
}
</style>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

const props = withDefaults(
  defineProps<{
    label?: string
    icon?: string
    align?: 'left' | 'right'
    width?: string
    disabled?: boolean
    /** 仅图标的紧凑触发器 */
    compact?: boolean
  }>(),
  { align: 'right', width: '190px', icon: 'more-horizontal' },
)

const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)
const menuRef = ref<HTMLElement | null>(null)
const triggerRef = ref<HTMLButtonElement | null>(null)

function toggle() {
  if (props.disabled) return
  open.value = !open.value
}

function close(restore = false) {
  if (!open.value) return
  open.value = false
  if (restore) triggerRef.value?.focus()
}

function onDocumentPointer(event: PointerEvent) {
  if (!rootRef.value?.contains(event.target as Node)) close()
}

function onKeydown(event: KeyboardEvent) {
  if (!open.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    close(true)
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const items = Array.from(
    menuRef.value?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? [],
  )
  if (items.length === 0) return
  const index = items.indexOf(document.activeElement as HTMLElement)
  if (event.key === 'ArrowDown') items[(index + 1) % items.length]?.focus()
  else items[(index - 1 + items.length) % items.length]?.focus()
}

watch(open, async (value) => {
  if (typeof document === 'undefined') return
  if (value) {
    document.addEventListener('pointerdown', onDocumentPointer)
    document.addEventListener('keydown', onKeydown)
    await nextTick()
    menuRef.value?.querySelector<HTMLElement>('[role="menuitem"]:not([disabled])')?.focus()
  } else {
    document.removeEventListener('pointerdown', onDocumentPointer)
    document.removeEventListener('keydown', onKeydown)
  }
})

onBeforeUnmount(() => {
  if (typeof document === 'undefined') return
  document.removeEventListener('pointerdown', onDocumentPointer)
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div ref="rootRef" class="ui-dropdown">
    <button
      ref="triggerRef"
      class="ui-dropdown__trigger"
      :class="{ 'is-compact': compact, 'is-open': open }"
      type="button"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-label="label ?? '更多操作'"
      :title="label"
      :disabled="disabled"
      @click="toggle"
    >
      <AppIcon :name="icon" :size="compact ? 16 : 15" />
      <span v-if="label && !compact" class="ui-dropdown__label">{{ label }}</span>
      <AppIcon v-if="label && !compact" name="chevron-down" :size="13" class="ui-dropdown__caret" />
    </button>

    <Transition name="ui-dropdown">
      <div
        v-if="open"
        ref="menuRef"
        class="ui-dropdown__menu"
        :class="`is-${align}`"
        :style="{ '--menu-width': width }"
        role="menu"
        @click="close(true)"
      >
        <slot />
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.ui-dropdown {
  position: relative;
  display: inline-flex;
}

.ui-dropdown__trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    border-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease);
}

.ui-dropdown__trigger:hover:not(:disabled) {
  border-color: var(--border-hover);
  color: var(--text);
}

.ui-dropdown__trigger.is-open {
  border-color: var(--ring);
  color: var(--text);
}

.ui-dropdown__trigger:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.ui-dropdown__trigger.is-compact {
  width: 30px;
  padding: 0;
  justify-content: center;
  border-color: transparent;
  background: transparent;
}

.ui-dropdown__trigger.is-compact:hover:not(:disabled) {
  background: var(--secondary);
  border-color: var(--border);
}

.ui-dropdown__trigger:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.ui-dropdown__caret {
  color: var(--muted);
}

.ui-dropdown__menu {
  position: absolute;
  top: calc(100% + 5px);
  z-index: 70;
  display: flex;
  flex-direction: column;
  gap: 1px;
  width: var(--menu-width, 190px);
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  transform-origin: top;
}

.ui-dropdown__menu.is-right {
  right: 0;
}

.ui-dropdown__menu.is-left {
  left: 0;
}

.ui-dropdown__menu :deep([role='menuitem']),
.ui-dropdown__menu :deep(button),
.ui-dropdown__menu :deep(a) {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 32px;
  padding: 0 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}

.ui-dropdown__menu :deep([role='menuitem']:hover),
.ui-dropdown__menu :deep(button:hover),
.ui-dropdown__menu :deep(a:hover) {
  background: var(--secondary);
  color: var(--text);
  text-decoration: none;
}

.ui-dropdown__menu :deep([role='menuitem']:focus-visible),
.ui-dropdown__menu :deep(button:focus-visible),
.ui-dropdown__menu :deep(a:focus-visible) {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.ui-dropdown__menu :deep(.is-danger) {
  color: var(--danger);
}

.ui-dropdown__menu :deep(.is-danger:hover) {
  background: var(--tone-danger-bg);
  color: var(--danger);
}

.ui-dropdown-enter-active,
.ui-dropdown-leave-active {
  transition:
    opacity var(--motion-fast) var(--motion-ease),
    transform var(--motion-fast) var(--motion-ease);
}

.ui-dropdown-enter-from,
.ui-dropdown-leave-to {
  opacity: 0;
  transform: translateY(-3px) scale(0.985);
}
</style>

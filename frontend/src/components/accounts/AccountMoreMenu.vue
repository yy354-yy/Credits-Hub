<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import type { AccountVM } from '@/utils/accountVm'

const props = withDefaults(
  defineProps<{
    account: AccountVM
    busy?: boolean
    compact?: boolean
  }>(),
  { busy: false, compact: false },
)

const emit = defineEmits<{
  login: [account: AccountVM]
  queryBalance: [account: AccountVM]
  checkin: [account: AccountVM]
  rename: [account: AccountVM]
  schedule: [account: AccountVM]
  refresh: [account: AccountVM]
  balances: [account: AccountVM]
  logs: [account: AccountVM]
  toggle: [account: AccountVM]
  revoke: [account: AccountVM]
  delete: [account: AccountVM]
}>()

const canRefresh = computed(
  () => props.account.platformId === 'workbuddy_cn' && props.account.authState === 'ACTIVE',
)

const open = ref(false)
const trigger = ref<HTMLButtonElement | null>(null)
const panel = ref<HTMLElement | null>(null)
const position = ref({ top: '0px', right: '0px' })

const menuStyle = computed(() => ({ top: position.value.top, right: position.value.right }))

function place() {
  const button = trigger.value
  if (!button) return
  const rect = button.getBoundingClientRect()
  const panelHeight = 430
  const top =
    rect.bottom + 6 + panelHeight > window.innerHeight
      ? Math.max(8, rect.top - 6 - panelHeight)
      : rect.bottom + 6
  position.value = {
    top: `${Math.round(top)}px`,
    right: `${Math.round(Math.max(8, window.innerWidth - rect.right))}px`,
  }
}

function close() {
  open.value = false
}

async function toggle() {
  open.value = !open.value
  if (!open.value) return
  await nextTick()
  place()
  panel.value?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus()
}

function run(action: () => void) {
  close()
  action()
}

function onPointerDown(event: PointerEvent) {
  const target = event.target as Node | null
  if (!target) return
  if (panel.value?.contains(target) || trigger.value?.contains(target)) return
  close()
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.stopPropagation()
    close()
    trigger.value?.focus()
  }
}

watch(open, (value) => {
  if (value) {
    document.addEventListener('pointerdown', onPointerDown, true)
    document.addEventListener('keydown', onKeydown)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
  } else {
    document.removeEventListener('pointerdown', onPointerDown, true)
    document.removeEventListener('keydown', onKeydown)
    window.removeEventListener('resize', close)
    window.removeEventListener('scroll', close, true)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerDown, true)
  document.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', close)
  window.removeEventListener('scroll', close, true)
})
</script>

<template>
  <button
    ref="trigger"
    class="btn btn--ghost more-trigger"
    :class="compact ? 'btn--sm btn--icon' : 'btn--sm'"
    type="button"
    aria-haspopup="menu"
    :aria-expanded="open"
    :aria-label="`${account.label} 的更多操作`"
    @click.stop="toggle"
  >
    <AppIcon v-if="compact" name="more-horizontal" :size="16" />
    <template v-else>
      更多
      <AppIcon name="chevron-down" :size="13" />
    </template>
  </button>

  <Teleport to="body">
    <div v-if="open" ref="panel" class="account-menu" role="menu" :style="menuStyle" :aria-label="`${account.label} 的操作`">
      <button
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="!account.canAuthorize || busy"
        :title="account.authReason || account.authActionLabel"
        @click="run(() => emit('login', account))"
      >
        <AppIcon name="key" :size="14" />
        {{ account.authActionLabel }}
      </button>
      <button
        v-if="account.showBalance"
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="!account.canQueryBalance || busy"
        :title="account.balanceReason || '立即查询额度'"
        @click="run(() => emit('queryBalance', account))"
      >
        <AppIcon name="refresh" :size="14" />
        立即查询额度
      </button>
      <button
        v-if="account.showCheckin"
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="!account.canCheckin || busy"
        :title="account.checkinReason || '立即签到'"
        @click="run(() => emit('checkin', account))"
      >
        <AppIcon name="check" :size="14" />
        立即签到
      </button>
      <div class="account-menu__divider" role="separator"></div>
      <button class="account-menu__item" type="button" role="menuitem" @click="run(() => emit('rename', account))">
        <AppIcon name="edit" :size="14" />
        修改昵称
      </button>
      <button class="account-menu__item" type="button" role="menuitem" @click="run(() => emit('schedule', account))">
        <AppIcon name="calendar" :size="14" />
        任务配置
      </button>
      <button
        v-if="canRefresh"
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="busy"
        @click="run(() => emit('refresh', account))"
      >
        <AppIcon name="refresh" :size="14" />
        立即续期
      </button>
      <button
        v-if="account.showBalance"
        class="account-menu__item"
        type="button"
        role="menuitem"
        @click="run(() => emit('balances', account))"
      >
        <AppIcon name="wallet" :size="14" />
        查看额度明细
      </button>
      <button class="account-menu__item" type="button" role="menuitem" @click="run(() => emit('logs', account))">
        <AppIcon name="runs" :size="14" />
        查看日志
      </button>
      <div class="account-menu__divider" role="separator"></div>
      <button
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="busy"
        @click="run(() => emit('toggle', account))"
      >
        <AppIcon :name="account.enabled ? 'pause' : 'play'" :size="14" />
        {{ account.enabled ? '停用账号' : '启用账号' }}
      </button>
      <button
        v-if="account.authState !== 'UNBOUND'"
        class="account-menu__item"
        type="button"
        role="menuitem"
        :disabled="busy"
        @click="run(() => emit('revoke', account))"
      >
        <AppIcon name="unlink" :size="14" />
        解除授权
      </button>
      <button
        class="account-menu__item account-menu__item--danger"
        type="button"
        role="menuitem"
        :disabled="busy"
        @click="run(() => emit('delete', account))"
      >
        <AppIcon name="trash" :size="14" />
        删除账号
      </button>
    </div>
  </Teleport>
</template>

<style scoped>
.more-trigger {
  flex: none;
}

.account-menu {
  position: fixed;
  z-index: 82;
  width: 190px;
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  box-shadow: var(--shadow-float);
}

.account-menu__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 34px;
  padding: 0 9px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  white-space: nowrap;
}

.account-menu__item:hover:not(:disabled) {
  background: var(--surface-raised);
  color: var(--text);
}

.account-menu__item:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.account-menu__item--danger {
  color: var(--danger);
}

.account-menu__divider {
  height: 1px;
  margin: 4px 0;
  background: var(--border);
}
</style>

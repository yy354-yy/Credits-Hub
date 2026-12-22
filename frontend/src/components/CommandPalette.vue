<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import UiKbd from '@/components/ui/UiKbd.vue'
import { useAccountsStore } from '@/stores/accounts'
import { usePlatformsStore } from '@/stores/platforms'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'

interface PageEntry {
  kind: 'page'
  id: string
  label: string
  hint: string
  icon: string
  to: string
  adminOnly?: boolean
}

interface AccountEntry {
  kind: 'account'
  id: string
  label: string
  hint: string
  icon: string
  accountId: string
}

type Entry = PageEntry | AccountEntry

const router = useRouter()
const ui = useUiStore()
const accounts = useAccountsStore()
const platforms = usePlatformsStore()
const session = useSessionStore()

const query = ref('')
const activeIndex = ref(0)
const inputRef = ref<HTMLInputElement | null>(null)
const listRef = ref<HTMLElement | null>(null)
let restoreFocus: HTMLElement | null = null

const PAGES: PageEntry[] = [
  { kind: 'page', id: 'p-overview', label: '总览', hint: '额度与签到概览', icon: 'overview', to: '/' },
  { kind: 'page', id: 'p-providers', label: '供应商', hint: '平台目录与授权状态', icon: 'layers', to: '/providers' },
  { kind: 'page', id: 'p-accounts', label: '账号管理', hint: '账号、授权与自动签到', icon: 'accounts', to: '/accounts' },
  { kind: 'page', id: 'p-gateway', label: 'API 网关', hint: '密钥与通道', icon: 'server', to: '/gateway' },
  { kind: 'page', id: 'p-logs', label: '调用记录', hint: '逐条网关调用明细', icon: 'list', to: '/gateway/logs' },
  { kind: 'page', id: 'p-stats', label: '调用统计', hint: '调用量、成功率与积分', icon: 'activity', to: '/gateway/stats' },
  {
    kind: 'page',
    id: 'p-zm',
    label: 'ZM调用统计',
    hint: '芝麻通道按手机号聚合',
    icon: 'user',
    to: '/gateway/zm-stats',
    adminOnly: true,
  },
  { kind: 'page', id: 'p-guide', label: '接入指南', hint: 'Claude Code、Cursor、SDK 配置', icon: 'help', to: '/gateway/guide' },
  { kind: 'page', id: 'p-schedule', label: '签到配置', hint: '账号签到时间与时区', icon: 'calendar', to: '/schedule' },
  { kind: 'page', id: 'p-runs', label: '执行记录', hint: '任务历史与余额快照', icon: 'runs', to: '/runs' },
  {
    kind: 'page',
    id: 'p-users',
    label: '用户管理',
    hint: 'Hub 用户、角色与停用',
    icon: 'user',
    to: '/users',
    adminOnly: true,
  },
  { kind: 'page', id: 'p-settings', label: '系统设置', hint: '外观、通知与账号安全', icon: 'settings', to: '/settings' },
  { kind: 'page', id: 'p-announcements', label: '系统公告', hint: '发布与管理站内公告', icon: 'bell', to: '/announcements', adminOnly: true },
]

const pages = computed(() => PAGES.filter((page) => !page.adminOnly || session.isAdmin))

const accountEntries = computed<AccountEntry[]>(() =>
  accounts.items.map((account) => ({
    kind: 'account',
    id: `a-${account.id}`,
    label: account.label || account.id,
    hint: platforms.find(account.platform_id)?.display_name ?? account.platform_id,
    icon: 'accounts',
    accountId: account.id,
  })),
)

const normalized = computed(() => query.value.trim().toLowerCase())

const filteredPages = computed(() => {
  const q = normalized.value
  if (!q) return pages.value
  return pages.value.filter(
    (page) => page.label.toLowerCase().includes(q) || page.hint.toLowerCase().includes(q),
  )
})

const filteredAccounts = computed(() => {
  const q = normalized.value
  if (!q) return accountEntries.value.slice(0, 6)
  return accountEntries.value
    .filter(
      (entry) =>
        entry.label.toLowerCase().includes(q) ||
        entry.hint.toLowerCase().includes(q) ||
        entry.accountId.toLowerCase().includes(q),
    )
    .slice(0, 8)
})

const entries = computed<Entry[]>(() => [...filteredPages.value, ...filteredAccounts.value])

const groups = computed(() => {
  const result: { title: string; start: number; items: Entry[] }[] = []
  if (filteredPages.value.length > 0) {
    result.push({ title: '页面', start: 0, items: filteredPages.value })
  }
  if (filteredAccounts.value.length > 0) {
    result.push({
      title: normalized.value ? '匹配账号' : '账号',
      start: filteredPages.value.length,
      items: filteredAccounts.value,
    })
  }
  return result
})

function flatIndex(groupStart: number, offset: number): number {
  return groupStart + offset
}

watch(
  () => ui.commandOpen,
  async (open) => {
    if (open) {
      restoreFocus = document.activeElement as HTMLElement | null
      query.value = ''
      activeIndex.value = 0
      await nextTick()
      inputRef.value?.focus()
      if (!accounts.loaded) void accounts.load()
      if (!platforms.loaded) void platforms.load()
    } else {
      restoreFocus?.focus?.()
      restoreFocus = null
    }
  },
)

watch(query, () => {
  activeIndex.value = 0
})

function close() {
  ui.closeCommand()
}

function move(delta: number) {
  const total = entries.value.length
  if (total === 0) return
  activeIndex.value = (activeIndex.value + delta + total) % total
  void nextTick(() => {
    listRef.value
      ?.querySelector<HTMLElement>(`[data-index="${activeIndex.value}"]`)
      ?.scrollIntoView({ block: 'nearest' })
  })
}

function run(entry: Entry) {
  close()
  if (entry.kind === 'page') {
    void router.push(entry.to)
    return
  }
  void router.push({ path: '/accounts', query: { account: entry.accountId } })
}

function onInputKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    move(1)
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    move(-1)
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const entry = entries.value[activeIndex.value]
    if (entry) run(entry)
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    close()
    return
  }
  if (event.key !== 'Tab') return
  const panel = listRef.value?.closest('.palette__panel') as HTMLElement | null
  if (!panel) return
  const focusable = panel.querySelectorAll<HTMLElement>(
    'input, button, a[href], [tabindex]:not([tabindex="-1"])',
  )
  if (focusable.length === 0) return
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.removeEventListener('keydown', onKeydown)
})

watch(
  () => ui.commandOpen,
  (open) => {
    if (typeof document === 'undefined') return
    if (open) document.addEventListener('keydown', onKeydown)
    else document.removeEventListener('keydown', onKeydown)
  },
)
</script>

<template>
  <Teleport to="body">
    <Transition name="palette">
      <div v-if="ui.commandOpen" class="palette" role="presentation">
        <div class="palette__scrim" aria-hidden="true" @click="close" />
        <div class="palette__panel" role="dialog" aria-modal="true" aria-label="命令面板">
          <div class="palette__search">
            <AppIcon name="search" :size="17" class="palette__search-icon" />
            <input
              ref="inputRef"
              v-model="query"
              class="palette__input"
              type="text"
              role="combobox"
              aria-expanded="true"
              aria-controls="palette-results"
              aria-autocomplete="list"
              placeholder="搜索页面或账号…"
              autocomplete="off"
              spellcheck="false"
              @keydown="onInputKeydown"
            />
            <UiKbd>Esc</UiKbd>
          </div>

          <div id="palette-results" ref="listRef" class="palette__results" role="listbox" aria-label="搜索结果">
            <template v-for="group in groups" :key="group.title">
              <p class="palette__group-title">{{ group.title }}</p>
              <button
                v-for="(entry, offset) in group.items"
                :key="entry.id"
                class="palette__item"
                :class="{ 'is-active': flatIndex(group.start, offset) === activeIndex }"
                type="button"
                role="option"
                :data-index="flatIndex(group.start, offset)"
                :aria-selected="flatIndex(group.start, offset) === activeIndex"
                @mousemove="activeIndex = flatIndex(group.start, offset)"
                @click="run(entry)"
              >
                <span class="palette__item-icon" aria-hidden="true">
                  <AppIcon :name="entry.icon" :size="16" />
                </span>
                <span class="palette__item-text">
                  <span class="palette__item-label">{{ entry.label }}</span>
                  <span class="palette__item-hint">{{ entry.hint }}</span>
                </span>
                <AppIcon v-if="entry.kind === 'page'" name="arrow-right" :size="14" class="palette__item-arrow" />
              </button>
            </template>

            <p v-if="entries.length === 0" class="palette__empty">
              没有匹配的页面或账号。试试「网关」「设置」或账号名称。
            </p>
          </div>

          <footer class="palette__foot">
            <span><UiKbd>↑</UiKbd><UiKbd>↓</UiKbd> 选择</span>
            <span><UiKbd>Enter</UiKbd> 打开</span>
            <span><UiKbd>Esc</UiKbd> 关闭</span>
            <span class="palette__foot-account">{{ accounts.items.length }} 个账号</span>
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.palette {
  position: fixed;
  inset: 0;
  z-index: 120;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 12vh 16px 16px;
}

.palette__scrim {
  position: absolute;
  inset: 0;
  background: var(--overlay);
  backdrop-filter: blur(3px);
}

.palette__panel {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  width: min(600px, 100%);
  max-height: min(62vh, 560px);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  overflow: hidden;
}

.palette__search {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}

.palette__search-icon {
  color: var(--muted);
  flex: none;
}

.palette__input {
  flex: 1;
  min-width: 0;
  height: 28px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text);
  font-size: 14.5px;
}

.palette__input::placeholder {
  color: var(--muted);
}

.palette__results {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 6px;
}

.palette__group-title {
  padding: 8px 10px 4px;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.palette__item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  text-align: left;
  cursor: pointer;
}

.palette__item.is-active {
  background: var(--accent-soft);
  color: var(--accent);
}

.palette__item:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.palette__item-icon {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--muted);
}

.palette__item.is-active .palette__item-icon {
  color: var(--accent);
  border-color: color-mix(in oklch, var(--primary) 30%, var(--border));
}

.palette__item-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.25;
}

.palette__item-label {
  font-size: 13px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.palette__item-hint {
  font-size: 11px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.palette__item-arrow {
  color: var(--muted);
  flex: none;
}

.palette__empty {
  padding: 26px 16px;
  color: var(--muted);
  font-size: 12.5px;
  text-align: center;
}

.palette__foot {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding: 8px 14px;
  border-top: 1px solid var(--border);
  background: color-mix(in oklch, var(--secondary) 45%, var(--popover));
  color: var(--muted);
  font-size: 11px;
}

.palette__foot span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.palette__foot-account {
  margin-left: auto;
}

.palette-enter-active,
.palette-leave-active {
  transition: opacity var(--motion) var(--motion-ease);
}

.palette-enter-active .palette__panel {
  animation: palette-in var(--motion) var(--motion-ease);
}

.palette-enter-from,
.palette-leave-to {
  opacity: 0;
}

@keyframes palette-in {
  from {
    opacity: 0;
    transform: translateY(-6px) scale(0.99);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .palette-enter-active .palette__panel {
    animation: none;
  }
}
</style>

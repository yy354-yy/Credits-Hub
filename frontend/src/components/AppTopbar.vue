<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'
import UiKbd from './ui/UiKbd.vue'
import { useUiStore } from '@/stores/ui'
import { useSessionStore } from '@/stores/session'
import { useSettingsStore } from '@/stores/settings'
import type { ThemeMode } from '@/stores/ui'

interface Crumb {
  label: string
  to?: string
}

const ui = useUiStore()
const session = useSessionStore()
const settings = useSettingsStore()
const route = useRoute()
const router = useRouter()
const themeRef = ref<HTMLDetailsElement | null>(null)
const menuRef = ref<HTMLDetailsElement | null>(null)
const burgerRef = ref<HTMLButtonElement | null>(null)

const crumbs = computed<Crumb[]>(() => {
  const meta = route.meta.breadcrumb as Crumb[] | undefined
  if (meta && meta.length > 0) return meta
  return [{ label: String(route.meta.title ?? '总览') }]
})

const scheduleState = computed<{ label: string; tone: string; icon: string }>(() => {
  if (settings.error) return { label: '调度状态未知', tone: 'danger', icon: 'alert-triangle' }
  if (!settings.data) return { label: '同步中', tone: 'muted', icon: 'refresh' }
  if (settings.data.paused) return { label: '调度已暂停', tone: 'warning', icon: 'pause' }
  return { label: '调度在线', tone: 'success', icon: 'activity' }
})

const THEME_OPTIONS: { value: ThemeMode; label: string; hint: string; icon: string }[] = [
  { value: 'light', label: '浅色', hint: '始终使用明色主题', icon: 'sun' },
  { value: 'dark', label: '深色', hint: '始终使用暗色主题', icon: 'moon' },
  { value: 'system', label: '跟随系统', hint: '随操作系统明暗自动切换', icon: 'settings' },
]

const themeIcon = computed(() => {
  if (ui.themeMode === 'system') return 'sliders'
  return ui.themeMode === 'dark' ? 'moon' : 'sun'
})

const themeLabel = computed(() => {
  if (ui.themeMode === 'system') return '跟随系统'
  return ui.themeMode === 'dark' ? '深色主题' : '浅色主题'
})

const initial = computed(() => (session.username?.trim().charAt(0) ?? '管').toUpperCase())

function pickTheme(mode: ThemeMode) {
  ui.setThemeMode(mode)
  closeMenu()
  themeRef.value?.querySelector('summary')?.focus()
}

function closeMenu() {
  menuRef.value?.removeAttribute('open')
  themeRef.value?.removeAttribute('open')
}

function dismissOutside(event: Event) {
  if (!(event.target instanceof Node)) return
  for (const menu of [themeRef.value, menuRef.value]) {
    if (menu?.open && !menu.contains(event.target)) menu.open = false
  }
}

function dismissEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  const menu = [themeRef.value, menuRef.value].find(item => item?.open)
  if (!menu) return
  closeMenu()
  menu.querySelector('summary')?.focus()
}

onMounted(() => {
  document.addEventListener('pointerdown', dismissOutside)
  document.addEventListener('focusin', dismissOutside)
  document.addEventListener('keydown', dismissEscape)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', dismissOutside)
  document.removeEventListener('focusin', dismissOutside)
  document.removeEventListener('keydown', dismissEscape)
})

async function onLogout() {
  closeMenu()
  try {
    await session.logout()
  } finally {
    ui.notify('info', '已退出登录')
    await router.push({ name: 'login' })
  }
}

watch(
  () => route.fullPath,
  () => closeMenu(),
)

// 移动抽屉关闭后把焦点还给汉堡按钮。
watch(
  () => ui.mobileNavOpen,
  async (open, previous) => {
    if (previous && !open) {
      await nextTick()
      burgerRef.value?.focus()
    }
  },
)
</script>

<template>
  <header class="topbar">
    <div class="topbar__lead">
      <button
        ref="burgerRef"
        class="topbar__icon-btn topbar__menu"
        type="button"
        aria-label="打开导航"
        :aria-expanded="ui.mobileNavOpen"
        @click="ui.mobileNavOpen = true"
      >
        <AppIcon name="menu" :size="20" />
      </button>

      <button
        class="topbar__icon-btn topbar__collapse"
        type="button"
        :aria-label="ui.sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
        :aria-expanded="!ui.sidebarCollapsed"
        :title="ui.sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
        @click="ui.toggleSidebar()"
      >
        <AppIcon :name="ui.sidebarCollapsed ? 'chevron-right' : 'chevron-left'" :size="17" />
      </button>

      <nav class="crumbs" aria-label="面包屑">
        <template v-for="(crumb, index) in crumbs" :key="`${crumb.label}-${index}`">
          <RouterLink v-if="crumb.to" class="crumbs__item crumbs__item--link" :to="crumb.to">
            {{ crumb.label }}
          </RouterLink>
          <span
            v-else
            class="crumbs__item"
            :aria-current="index === crumbs.length - 1 ? 'page' : undefined"
          >
            {{ crumb.label }}
          </span>
          <span v-if="index < crumbs.length - 1" class="crumbs__sep" aria-hidden="true">/</span>
        </template>
      </nav>
    </div>

    <div class="topbar__actions">
      <span class="topbar__schedule" :class="`topbar__schedule--${scheduleState.tone}`">
        <AppIcon :name="scheduleState.icon" :size="13" />
        <span>{{ scheduleState.label }}</span>
      </span>

      <button class="topbar__search" type="button" aria-label="打开命令面板" @click="ui.openCommand()">
        <AppIcon name="search" :size="15" />
        <span class="topbar__search-label">搜索页面或账号…</span>
        <UiKbd :keys="['Ctrl', 'K']" />
      </button>

      <button
        class="topbar__icon-btn topbar__search-icon"
        type="button"
        title="搜索（Ctrl K）"
        aria-label="打开命令面板"
        @click="ui.openCommand()"
      >
        <AppIcon name="search" :size="18" />
      </button>

      <details ref="themeRef" class="theme-menu">
        <summary
          class="topbar__icon-btn theme-menu__trigger"
          :title="`主题：${themeLabel}`"
          :aria-label="`切换主题，当前 ${themeLabel}`"
        >
          <AppIcon :name="themeIcon" :size="17" />
        </summary>
        <div class="menu-panel theme-menu__panel" role="menu" aria-label="主题">
          <p class="menu-panel__label">外观主题</p>
          <button
            v-for="option in THEME_OPTIONS"
            :key="option.value"
            class="menu-item"
            type="button"
            role="menuitemradio"
            :aria-checked="ui.themeMode === option.value"
            :title="option.hint"
            @click="pickTheme(option.value)"
          >
            <AppIcon :name="option.icon" :size="15" />
            <span class="menu-item__text">{{ option.label }}</span>
            <AppIcon v-if="ui.themeMode === option.value" name="check" :size="14" class="menu-item__check" />
          </button>
        </div>
      </details>

      <button
        class="topbar__icon-btn"
        type="button"
        title="刷新当前页"
        aria-label="刷新当前页"
        @click="ui.requestRefresh()"
      >
        <AppIcon name="refresh" :size="17" />
      </button>

      <details ref="menuRef" class="user-menu">
        <summary class="user-menu__trigger">
          <span class="user-menu__avatar" aria-hidden="true">{{ initial }}</span>
          <span class="user-menu__name">{{ session.username ?? '管理员' }}</span>
          <AppIcon name="chevron-down" :size="14" class="user-menu__caret" />
        </summary>
        <div class="menu-panel user-menu__panel" role="menu">
          <div class="user-menu__meta">
            <span class="user-menu__meta-name">{{ session.username ?? '—' }}</span>
            <span class="user-menu__meta-role">{{ session.isAdmin ? '管理员' : '普通用户' }}</span>
          </div>
          <RouterLink class="menu-item" to="/settings" role="menuitem" @click="closeMenu">
            <AppIcon name="settings" :size="15" />
            <span class="menu-item__text">系统设置</span>
          </RouterLink>
          <RouterLink
            v-if="session.isAdmin"
            class="menu-item"
            to="/users"
            role="menuitem"
            @click="closeMenu"
          >
            <AppIcon name="user" :size="15" />
            <span class="menu-item__text">用户管理</span>
          </RouterLink>
          <button class="menu-item is-danger" type="button" role="menuitem" @click="onLogout">
            <AppIcon name="logout" :size="15" />
            <span class="menu-item__text">退出登录</span>
          </button>
        </div>
      </details>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  height: var(--topbar-h);
  padding: 0 18px 0 14px;
  background: var(--topbar);
  border-bottom: 1px solid var(--border);
  backdrop-filter: blur(8px);
}

.topbar__lead {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.topbar__menu {
  display: none;
}

.topbar__icon-btn {
  display: inline-grid;
  place-items: center;
  width: 32px;
  height: 32px;
  flex: none;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease),
    border-color var(--motion-fast) var(--motion-ease);
}

.topbar__icon-btn:hover {
  background: var(--secondary);
  border-color: var(--border);
  color: var(--text);
}

.topbar__icon-btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

.crumbs {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 12.5px;
  line-height: 20px;
  white-space: nowrap;
  overflow: hidden;
  padding-left: 2px;
}

.crumbs__item {
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
}

.crumbs__item--link:hover {
  color: var(--text-secondary);
}

.crumbs__item[aria-current='page'] {
  color: var(--text);
  font-weight: 500;
}

.crumbs__sep {
  color: var(--border-hover);
}

.topbar__actions {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
  min-width: 0;
}

.topbar__schedule {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 9px;
  border-radius: var(--radius-full);
  border: 1px solid transparent;
  font-size: 11px;
  white-space: nowrap;
}

.topbar__schedule--success {
  color: var(--success);
  background: var(--tone-success-bg);
}

.topbar__schedule--warning {
  color: var(--warning);
  background: var(--tone-warning-bg);
}

.topbar__schedule--danger {
  color: var(--danger);
  background: var(--tone-danger-bg);
}

.topbar__schedule--muted {
  color: var(--muted);
  background: var(--secondary);
}

.topbar__search {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 32px;
  padding: 0 8px 0 10px;
  margin-right: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease);
}

.topbar__search:hover {
  border-color: var(--border-hover);
  color: var(--text-secondary);
}

.topbar__search:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.topbar__search-label {
  color: var(--muted);
}

.topbar__search-icon {
  display: none;
}

.menu-panel {
  position: absolute;
  right: 0;
  top: calc(100% + 7px);
  z-index: 85;
  min-width: 190px;
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
}

.menu-panel__label {
  padding: 6px 9px 4px;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 33px;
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

.menu-item:hover {
  background: var(--secondary);
  color: var(--text);
  text-decoration: none;
}

.menu-item:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.menu-item__text {
  flex: 1;
}

.menu-item__check {
  color: var(--accent);
}

.menu-item.is-danger {
  color: var(--danger);
}

.menu-item.is-danger:hover {
  background: var(--tone-danger-bg);
  color: var(--danger);
}

.theme-menu {
  position: relative;
}

.theme-menu__trigger {
  list-style: none;
}

.theme-menu__trigger::-webkit-details-marker {
  display: none;
}

.theme-menu__panel {
  min-width: 176px;
}

.user-menu {
  position: relative;
}

.user-menu__trigger {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 32px;
  padding: 0 7px 0 4px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  color: var(--text-secondary);
  font-size: 12.5px;
  cursor: pointer;
  list-style: none;
  user-select: none;
}

.user-menu__trigger::-webkit-details-marker {
  display: none;
}

.user-menu__trigger:hover {
  background: var(--secondary);
  border-color: var(--border);
}

.user-menu__trigger:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

.user-menu__avatar {
  display: grid;
  place-items: center;
  width: 25px;
  height: 25px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
  font-weight: 700;
}

.user-menu__panel {
  min-width: 200px;
}

.user-menu__meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 7px 9px 9px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 5px;
}

.user-menu__meta-name {
  font-size: 12.5px;
  font-weight: 600;
}

.user-menu__meta-role {
  font-size: 10.5px;
  color: var(--muted);
}

@media (max-width: 1180px) {
  .topbar__search-label {
    display: none;
  }

  .topbar__search {
    width: 32px;
    padding: 0;
    justify-content: center;
  }
}

@media (max-width: 1023px) {
  .topbar {
    padding: 0 12px 0 10px;
  }
}

@media (max-width: 767px) {
  .topbar {
    gap: 6px;
    padding: 0 10px;
  }

  .topbar__menu {
    display: inline-grid;
  }

  .topbar__collapse {
    display: none;
  }

  .crumbs__item:not(:last-of-type),
  .crumbs__sep {
    display: none;
  }

  .topbar__schedule {
    display: none;
  }

  .topbar__search {
    display: none;
  }

  .topbar__search-icon {
    display: inline-grid;
  }

  .user-menu__name,
  .user-menu__caret {
    display: none;
  }
}
</style>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { usePlatformsStore } from '@/stores/platforms'
import { describeError } from '@/utils/status'

const ui = useUiStore()
const session = useSessionStore()
const platforms = usePlatformsStore()
const route = useRoute()
const router = useRouter()
const asideRef = ref<HTMLElement | null>(null)
const closeRef = ref<HTMLButtonElement | null>(null)
const loggingOut = ref(false)

const collapsed = computed(() => ui.sidebarCollapsed && !ui.mobileNavOpen)
const initial = computed(() => (session.username?.trim().charAt(0) ?? '管').toUpperCase())
const roleLabel = computed(() => (session.isAdmin ? '管理员' : '普通用户'))
const platformCount = computed(() => platforms.items.length)

interface NavItem {
  to: string
  label: string
  icon: string
  exact?: boolean
  adminOnly?: boolean
}

const allGroups: { title: string; items: NavItem[] }[] = [
  {
    title: '工作台',
    items: [
      { to: '/', label: '总览', icon: 'overview', exact: true },
      { to: '/providers', label: '供应商', icon: 'layers' },
      { to: '/accounts', label: '账号管理', icon: 'accounts' },
    ],
  },
  {
    title: '网关',
    items: [
      { to: '/gateway', label: 'API 网关', icon: 'server', exact: true },
      { to: '/gateway/logs', label: '调用记录', icon: 'list' },
      { to: '/gateway/stats', label: '调用统计', icon: 'activity' },
      { to: '/gateway/zm-stats', label: 'ZM调用统计', icon: 'user', adminOnly: true },
      { to: '/gateway/guide', label: '接入指南', icon: 'help' },
    ],
  },
  {
    title: '任务管理',
    items: [
      { to: '/schedule', label: '签到配置', icon: 'calendar' },
      { to: '/runs', label: '执行记录', icon: 'runs' },
    ],
  },
  {
    title: '系统',
    items: [
      { to: '/users', label: '用户管理', icon: 'user', adminOnly: true },
      { to: '/settings', label: '系统设置', icon: 'settings' },
    ],
  },
]

const groups = computed(() =>
  allGroups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => !item.adminOnly || session.isAdmin),
    }))
    .filter((group) => group.items.length > 0),
)

function isActive(item: NavItem): boolean {
  if (item.exact) return route.path === item.to
  return route.path === item.to || route.path.startsWith(`${item.to}/`)
}

function closeMobile() {
  ui.mobileNavOpen = false
}

function focusables(): HTMLElement[] {
  const root = asideRef.value
  if (!root) return []
  return Array.from(
    root.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((el) => el.offsetParent !== null)
}

function onKeydown(event: KeyboardEvent) {
  if (!ui.mobileNavOpen) return
  if (event.key === 'Escape') {
    event.preventDefault()
    closeMobile()
    return
  }
  if (event.key !== 'Tab') return
  const items = focusables()
  if (items.length === 0) return
  const first = items[0]
  const last = items[items.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

async function logout() {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    await session.logout()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    loggingOut.value = false
    ui.notify('info', '已退出登录')
    await router.push({ name: 'login' })
  }
}

watch(
  () => ui.mobileNavOpen,
  async (open) => {
    if (open) {
      await nextTick()
      closeRef.value?.focus()
    }
  },
)

watch(
  () => route.fullPath,
  () => {
    if (ui.mobileNavOpen) closeMobile()
  },
)
</script>

<template>
  <aside
    ref="asideRef"
    class="sidebar"
    :class="{ 'sidebar--collapsed': collapsed, 'sidebar--open': ui.mobileNavOpen }"
    aria-label="主导航"
    @keydown="onKeydown"
  >
    <div class="sidebar__brand-row">
      <RouterLink class="brand" to="/" aria-label="Credits Hub 总览" @click="closeMobile">
        <span class="brand__mark" aria-hidden="true">
          <AppIcon name="layers" :size="18" />
        </span>
        <span v-if="!collapsed" class="brand__text">
          <span class="brand__name">Credits Hub</span>
          <span class="brand__sub">额度与签到</span>
        </span>
      </RouterLink>
      <button
        ref="closeRef"
        class="sidebar__close"
        type="button"
        aria-label="关闭导航"
        @click="closeMobile"
      >
        <AppIcon name="x" :size="18" />
      </button>
    </div>

    <RouterLink
      v-if="!collapsed"
      class="workspace"
      to="/providers"
      title="管理平台与工作区"
      @click="closeMobile"
    >
      <span class="workspace__avatar" aria-hidden="true">WS</span>
      <span class="workspace__text">
        <span class="workspace__name">默认工作区</span>
        <span class="workspace__meta">{{ platformCount }} 个平台</span>
      </span>
      <AppIcon name="chevron-down" :size="14" class="workspace__chevron" />
    </RouterLink>
    <RouterLink
      v-else
      class="workspace workspace--mini"
      to="/providers"
      title="默认工作区"
      aria-label="默认工作区"
      @click="closeMobile"
    >
      <AppIcon name="layers" :size="16" />
    </RouterLink>

    <nav class="sidebar__nav" aria-label="页面导航">
      <div v-for="group in groups" :key="group.title" class="nav-group">
        <p class="nav-group__title">{{ group.title }}</p>
        <RouterLink
          v-for="item in group.items"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ 'is-active': isActive(item) }"
          :title="collapsed ? item.label : undefined"
          :aria-current="isActive(item) ? 'page' : undefined"
          @click="closeMobile"
        >
          <AppIcon :name="item.icon" :size="17" />
          <span v-if="!collapsed" class="nav-item__label">{{ item.label }}</span>
          <span v-if="collapsed" class="nav-item__tip" role="tooltip">{{ item.label }}</span>
        </RouterLink>
      </div>
    </nav>

    <div class="sidebar__foot">
      <button
        class="sidebar__collapse"
        type="button"
        :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
        :aria-expanded="!collapsed"
        :title="collapsed ? '展开侧栏' : '收起侧栏'"
        @click="ui.toggleSidebar()"
      >
        <AppIcon :name="collapsed ? 'chevron-right' : 'chevron-left'" :size="16" />
        <span v-if="!collapsed">收起侧栏</span>
      </button>

      <div v-if="!collapsed" class="user-card">
        <span class="user-card__avatar" aria-hidden="true">{{ initial }}</span>
        <span class="user-card__text">
          <span class="user-card__name">{{ session.username ?? '管理员' }}</span>
          <span class="user-card__role">{{ roleLabel }}</span>
        </span>
        <button
          class="user-card__logout"
          type="button"
          title="退出登录"
          aria-label="退出登录"
          :disabled="loggingOut"
          @click="logout"
        >
          <AppIcon name="logout" :size="15" />
        </button>
      </div>
      <button
        v-else
        class="user-card user-card--mini"
        type="button"
        title="退出登录"
        aria-label="退出登录"
        :disabled="loggingOut"
        @click="logout"
      >
        <span class="user-card__avatar" aria-hidden="true">{{ initial }}</span>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  padding: 14px 12px 12px;
  background: var(--sidebar);
  border-right: 1px solid var(--sidebar-border, var(--border));
  color: var(--sidebar-foreground, var(--text));
  overflow-y: auto;
  overflow-x: hidden;
  z-index: 60;
}

.sidebar__brand-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 4px 10px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  color: var(--text);
  text-decoration: none;
}

.brand:hover {
  text-decoration: none;
}

.brand__mark {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--accent-soft);
  color: var(--accent);
}

.brand__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.18;
}

.brand__name {
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.brand__sub {
  font-size: 10.5px;
  color: var(--muted);
  white-space: nowrap;
}

.sidebar__close {
  display: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.workspace {
  display: flex;
  align-items: center;
  gap: 9px;
  margin: 0 0 10px;
  padding: 8px 9px;
  border: 1px solid var(--sidebar-border, var(--border));
  border-radius: var(--radius-sm);
  background: color-mix(in oklch, var(--card) 55%, transparent);
  color: var(--text);
  text-decoration: none;
  min-width: 0;
}

.workspace:hover {
  border-color: var(--border-hover);
  text-decoration: none;
}

.workspace:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.workspace__avatar {
  display: grid;
  place-items: center;
  width: 25px;
  height: 25px;
  flex: none;
  border-radius: 6px;
  background: var(--primary);
  color: var(--primary-foreground);
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.workspace__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.2;
}

.workspace__name {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workspace__meta {
  font-size: 10.5px;
  color: var(--muted);
}

.workspace__chevron {
  color: var(--muted);
  flex: none;
}

.workspace--mini {
  justify-content: center;
  padding: 8px 0;
}

.sidebar__nav {
  display: flex;
  flex-direction: column;
  gap: 0;
  min-height: 0;
}

.nav-group + .nav-group {
  margin-top: 12px;
}

.nav-group__title {
  margin: 0 0 4px;
  padding: 0 10px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 18px;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 36px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  font-size: 13px;
  text-decoration: none;
  transition:
    background-color var(--motion-fast) var(--motion-ease),
    color var(--motion-fast) var(--motion-ease);
  white-space: nowrap;
}

.nav-item:hover {
  background: var(--sidebar-accent, var(--surface-raised));
  color: var(--text);
  text-decoration: none;
}

.nav-item.is-active {
  background: var(--sidebar-accent, var(--accent-soft));
  color: var(--accent);
  font-weight: 600;
}

.nav-item.is-active::before {
  content: '';
  position: absolute;
  left: -12px;
  top: 7px;
  bottom: 7px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--primary);
}

.nav-item:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.nav-item .icon {
  flex: none;
  opacity: 0.9;
}

.nav-item__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.nav-item__tip {
  position: absolute;
  left: calc(100% + 10px);
  top: 50%;
  translate: 0 -50%;
  z-index: 90;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--popover);
  color: var(--popover-foreground);
  box-shadow: var(--surface-shadow-raised);
  font-size: 11.5px;
  font-weight: 400;
  white-space: nowrap;
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--motion-fast) var(--motion-ease);
}

.nav-item:hover .nav-item__tip,
.nav-item:focus-visible .nav-item__tip {
  opacity: 1;
}

.sidebar__foot {
  margin-top: auto;
  padding-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sidebar__collapse {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 30px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
}

.sidebar__collapse:hover {
  background: var(--sidebar-accent, var(--surface-raised));
  color: var(--text);
}

.sidebar__collapse:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.user-card {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 8px;
  border: 1px solid var(--sidebar-border, var(--border));
  border-radius: var(--radius-sm);
  background: color-mix(in oklch, var(--card) 50%, transparent);
  min-width: 0;
}

.user-card__avatar {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
  font-weight: 700;
}

.user-card__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.25;
}

.user-card__name {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-card__role {
  font-size: 10.5px;
  color: var(--muted);
}

.user-card__logout {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.user-card__logout:hover {
  background: var(--tone-danger-bg);
  color: var(--danger);
}

.user-card--mini {
  width: 100%;
  justify-content: center;
  padding: 5px;
  cursor: pointer;
}

/* 折叠为 60px 图标栏 */
.sidebar--collapsed {
  padding-inline: 9px;
}

.sidebar--collapsed .brand {
  margin-inline: auto;
}

.sidebar--collapsed .nav-group__title {
  height: 1px;
  margin: 12px 4px 8px;
  padding: 0;
  background: var(--sidebar-border, var(--border));
  color: transparent;
}

.sidebar--collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.sidebar--collapsed .nav-item.is-active::before {
  left: -9px;
}

.sidebar--collapsed .sidebar__collapse {
  justify-content: center;
}

@media (max-width: 767px) {
  .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    width: 276px;
    max-width: calc(100vw - 44px);
    height: 100dvh;
    transform: translateX(-100%);
    transition: transform var(--motion) var(--motion-ease);
    box-shadow: var(--surface-shadow-raised);
    padding-bottom: calc(20px + env(safe-area-inset-bottom));
  }

  .sidebar--open {
    transform: translateX(0);
  }

  .sidebar__close {
    display: grid;
  }

  .sidebar__collapse {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sidebar {
    transition: none;
  }
}
</style>

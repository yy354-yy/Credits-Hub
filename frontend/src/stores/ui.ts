import { defineStore } from 'pinia'
import { ref } from 'vue'

export type Theme = 'light' | 'dark'
export type ThemeMode = 'light' | 'dark' | 'system'
export type Density = 'comfortable' | 'compact'
export type AccountsView = 'card' | 'table'
export type ToastKind = 'success' | 'info' | 'warning' | 'error'

export interface ToastItem {
  id: number
  kind: ToastKind
  text: string
}

const THEME_KEY = 'hub.theme'
const THEME_MODE_KEY = 'hub.theme-mode'
const DENSITY_KEY = 'hub.density'
const SIDEBAR_KEY = 'hub.sidebar-collapsed'
const ACCOUNTS_VIEW_KEY = 'hub.accounts-view'

/** 三态主题：默认跟随系统；旧版只有 hub.theme，做一次兼容读取。 */
function readThemeMode(): ThemeMode {
  try {
    const mode = localStorage.getItem(THEME_MODE_KEY)
    if (mode === 'light' || mode === 'dark' || mode === 'system') return mode
    return localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'system'
  } catch {
    return 'system'
  }
}

function readDensity(): Density {
  try {
    return localStorage.getItem(DENSITY_KEY) === 'compact' ? 'compact' : 'comfortable'
  } catch {
    return 'comfortable'
  }
}

function readSidebar(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === '1'
  } catch {
    return false
  }
}

/** 仅非敏感展示偏好；不存账号、授权或令牌信息。默认表格：全局账号页是密集列表。 */
function readAccountsView(): AccountsView {
  try {
    return localStorage.getItem(ACCOUNTS_VIEW_KEY) === 'table' ? 'table' : 'card'
  } catch {
    return 'card'
  }
}

function systemPrefersDark(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return true
  return window.matchMedia('(prefers-color-scheme: dark)').matches
}

function resolveTheme(mode: ThemeMode): Theme {
  if (mode === 'system') return systemPrefersDark() ? 'dark' : 'light'
  return mode
}

/** localStorage 只保存主题、密度与侧栏折叠（docs/07 §5）。 */
export const useUiStore = defineStore('ui', () => {
  const theme = ref<Theme>('dark')
  const themeMode = ref<ThemeMode>('system')
  const density = ref<Density>('comfortable')
  const sidebarCollapsed = ref(false)
  const accountsView = ref<AccountsView>('card')
  const mobileNavOpen = ref(false)
  const commandOpen = ref(false)
  const toasts = ref<ToastItem[]>([])
  /** 顶栏「刷新」按钮的自增信号，各页 watch 后重新拉取 */
  const refreshTick = ref(0)
  let toastSeq = 0
  let mediaQuery: MediaQueryList | null = null

  function writePreference(key: string, value: string) {
    try {
      localStorage.setItem(key, value)
    } catch {
      /* 隐私模式下忽略 */
    }
  }

  function applyResolvedTheme(next: Theme) {
    theme.value = next
    document.documentElement.dataset.theme = next
    document.documentElement.style.colorScheme = next
  }

  /** 显式切到明/暗（兼容旧调用）：同时把偏好从 system 改成该主题。 */
  function applyTheme(next: Theme) {
    themeMode.value = next
    writePreference(THEME_MODE_KEY, next)
    writePreference(THEME_KEY, next)
    applyResolvedTheme(next)
  }

  function setThemeMode(mode: ThemeMode) {
    themeMode.value = mode
    writePreference(THEME_MODE_KEY, mode)
    const next = resolveTheme(mode)
    writePreference(THEME_KEY, next)
    applyResolvedTheme(next)
  }

  /** 顶栏按钮：明 → 暗 → 跟随系统 → 明。 */
  function cycleThemeMode() {
    const order: ThemeMode[] = ['light', 'dark', 'system']
    const index = order.indexOf(themeMode.value)
    setThemeMode(order[(index + 1) % order.length])
  }

  function setDensity(next: Density) {
    density.value = next
    writePreference(DENSITY_KEY, next)
    if (next === 'compact') document.documentElement.dataset.density = 'compact'
    else delete document.documentElement.dataset.density
  }

  function init() {
    themeMode.value = readThemeMode()
    applyResolvedTheme(resolveTheme(themeMode.value))
    writePreference(THEME_KEY, theme.value)
    sidebarCollapsed.value = readSidebar()
    accountsView.value = readAccountsView()
    density.value = readDensity()
    if (density.value === 'compact') document.documentElement.dataset.density = 'compact'

    if (typeof window !== 'undefined' && window.matchMedia) {
      mediaQuery = window.matchMedia('(prefers-color-scheme: dark)')
      mediaQuery.addEventListener('change', () => {
        if (themeMode.value !== 'system') return
        applyResolvedTheme(resolveTheme('system'))
        writePreference(THEME_KEY, theme.value)
      })
    }
  }

  function toggleTheme() {
    applyTheme(theme.value === 'dark' ? 'light' : 'dark')
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
    writePreference(SIDEBAR_KEY, sidebarCollapsed.value ? '1' : '0')
  }

  function setAccountsView(next: AccountsView) {
    accountsView.value = next
    writePreference(ACCOUNTS_VIEW_KEY, next)
  }

  function openCommand() {
    commandOpen.value = true
  }

  function closeCommand() {
    commandOpen.value = false
  }

  function toggleCommand() {
    commandOpen.value = !commandOpen.value
  }

  function requestRefresh() {
    refreshTick.value += 1
  }

  function notify(kind: ToastKind, text: string, ttl = 4200) {
    const id = ++toastSeq
    toasts.value = [...toasts.value, { id, kind, text }]
    if (ttl > 0) {
      window.setTimeout(() => dismiss(id), ttl)
    }
    return id
  }

  function dismiss(id: number) {
    toasts.value = toasts.value.filter((toast) => toast.id !== id)
  }

  return {
    theme,
    themeMode,
    density,
    sidebarCollapsed,
    accountsView,
    mobileNavOpen,
    commandOpen,
    toasts,
    refreshTick,
    init,
    toggleTheme,
    applyTheme,
    setThemeMode,
    cycleThemeMode,
    setDensity,
    toggleSidebar,
    setAccountsView,
    openCommand,
    closeCommand,
    toggleCommand,
    requestRefresh,
    notify,
    dismiss,
  }
})

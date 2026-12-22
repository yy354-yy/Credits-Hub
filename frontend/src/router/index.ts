import { createRouter, createWebHistory } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import { useSessionStore } from '@/stores/session'

interface Crumb {
  label: string
  to?: string
}

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    title?: string
    breadcrumb?: Crumb[]
    /** 仅界面层显隐：真正的权限判定在服务端 */
    adminOnly?: boolean
  }
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    {
      path: '/',
      name: 'overview',
      component: () => import('@/views/OverviewView.vue'),
      meta: { title: '总览', breadcrumb: [{ label: '工作台' }, { label: '总览' }] },
    },
    {
      path: '/providers',
      name: 'providers',
      component: () => import('@/views/providers/ProviderCatalogView.vue'),
      meta: { title: '供应商', breadcrumb: [{ label: '工作台' }, { label: '供应商' }] },
    },
    {
      path: '/providers/:providerId',
      name: 'provider-detail',
      component: () => import('@/views/providers/ProviderDetailView.vue'),
      meta: {
        title: '平台详情',
        breadcrumb: [
          { label: '工作台' },
          { label: '供应商', to: '/providers' },
          { label: '平台详情' },
        ],
      },
    },
    {
      path: '/accounts',
      name: 'accounts',
      component: () => import('@/views/AccountsView.vue'),
      meta: { title: '账号管理', breadcrumb: [{ label: '工作台' }, { label: '账号管理' }] },
    },
    {
      path: '/gateway',
      name: 'gateway',
      component: () => import('@/views/GatewayView.vue'),
      meta: { title: 'API 网关', breadcrumb: [{ label: '网关' }, { label: 'API 网关' }] },
    },
    {
      path: '/gateway/logs',
      name: 'gateway-logs',
      component: () => import('@/views/gateway/GatewayLogsView.vue'),
      meta: { title: '调用记录', breadcrumb: [{ label: '网关' }, { label: '调用记录' }] },
    },
    {
      path: '/gateway/stats',
      name: 'gateway-stats',
      component: () => import('@/views/gateway/GatewayStatsView.vue'),
      meta: { title: '调用统计', breadcrumb: [{ label: '网关' }, { label: '调用统计' }] },
    },
    {
      path: '/gateway/zm-stats',
      name: 'gateway-zm-stats',
      component: () => import('@/views/gateway/ZmStatsView.vue'),
      meta: {
        title: 'ZM调用统计',
        adminOnly: true,
        breadcrumb: [{ label: '网关' }, { label: 'ZM调用统计' }],
      },
    },
    {
      path: '/gateway/guide',
      name: 'gateway-guide',
      component: () => import('@/views/AgentSetupView.vue'),
      meta: { title: '接入指南', breadcrumb: [{ label: '网关' }, { label: '接入指南' }] },
    },
    {
      path: '/users',
      name: 'users',
      component: () => import('@/views/UsersView.vue'),
      meta: {
        title: '用户管理',
        adminOnly: true,
        breadcrumb: [{ label: '系统' }, { label: '用户管理' }],
      },
    },
    {
      path: '/announcements',
      name: 'announcements',
      component: () => import('@/views/AnnouncementsView.vue'),
      meta: {
        title: '系统公告',
        adminOnly: true,
        breadcrumb: [{ label: '系统' }, { label: '系统公告' }],
      },
    },
    {
      path: '/schedule',
      name: 'schedule',
      component: () => import('@/views/CheckinConfigView.vue'),
      meta: { title: '签到配置', breadcrumb: [{ label: '任务管理' }, { label: '签到配置' }] },
    },
    {
      path: '/runs',
      name: 'runs',
      component: () => import('@/views/RecordsView.vue'),
      meta: { title: '执行记录', breadcrumb: [{ label: '任务管理' }, { label: '执行记录' }] },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
      meta: { title: '系统设置', breadcrumb: [{ label: '系统' }, { label: '系统设置' }] },
    },
    // 旧地址保留兼容跳转（含查询参数），不产生 404。
    {
      path: '/records',
      redirect: (to) => ({ path: '/runs', query: to.query, hash: to.hash }),
    },
    {
      path: '/balances',
      redirect: (to) => ({ path: '/runs', query: { ...to.query, tab: 'balances' }, hash: to.hash }),
    },
    {
      path: '/logs',
      redirect: (to) => ({ path: '/runs', query: to.query, hash: to.hash }),
    },
    {
      path: '/tasks',
      redirect: (to) => ({ path: '/schedule', query: to.query, hash: to.hash }),
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior() {
    // AppShell 是唯一滚动容器，路由切换由它负责回到顶部；
    // 浏览器返回时由列表页恢复自己的位置。
    return { left: 0, top: 0 }
  },
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  document.title = to.meta.title ? `${to.meta.title} · Credits Hub` : 'Credits Hub'

  if (to.meta.public) {
    if (to.name === 'login') {
      if (!session.checked) await session.ensureSession()
      if (session.authenticated) return { path: '/' }
    }
    return true
  }

  if (!session.checked) {
    await session.ensureSession()
  }
  if (!session.authenticated) {
    return { name: 'login', query: to.fullPath !== '/' ? { redirect: to.fullPath } : {} }
  }
  if (to.meta.adminOnly && !session.isAdmin) {
    return { path: '/' }
  }
  return true
})

// 发布后，已打开的标签页可能仍在请求上一版的路由文件。
// 只有站内切换才重新加载，首次加载失败时不会重复刷新。
router.onError((error, to, from) => {
  const message = error instanceof Error ? error.message : String(error)
  const missingChunk = /dynamically imported module|importing a module script failed|unable to preload css|loading (css )?chunk/i.test(message)
  if (missingChunk && from.matched.length && navigator.onLine) {
    const target = new URL(router.resolve(to.fullPath).href, window.location.href)
    if (target.origin === window.location.origin) {
      window.location.assign(target.href)
      return
    }
  }
  console.error('页面加载失败', error)
  document.title = from.meta.title ? `${from.meta.title} · Credits Hub` : 'Credits Hub'
  useUiStore().notify('error', '页面加载失败，请检查网络后刷新重试。')
})

export default router

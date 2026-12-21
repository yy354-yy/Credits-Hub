import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { onUnauthorized } from './api/client'
import { useSessionStore } from './stores/session'
import { useUiStore } from './stores/ui'
import './styles/tokens.css'
import './styles/chronicle.css'
import './styles/glass.css'

function bootstrap() {
  // 只走真实 /api/v1。
  const app = createApp(App)
  const pinia = createPinia()
  app.use(pinia)

  const ui = useUiStore(pinia)
  ui.init()

  const session = useSessionStore(pinia)
  onUnauthorized(() => {
    session.clear()
    session.checked = true
    const current = router.currentRoute.value
    // 深链未登录时，守卫（router/index.ts）也会跳登录；两边都跳会互相覆盖，
    // 早先的实现直接 replace({name:'login'}) 会把守卫写好的 ?redirect 冲掉。
    // 这里统一补上 redirect，去处以当前已解析路由为准，未解析时退回浏览地址。
    const from =
      current.matched.length > 0
        ? current.fullPath
        : `${window.location.pathname}${window.location.search}${window.location.hash}`
    if (router.currentRoute.value.name !== 'login' && !from.startsWith('/login')) {
      const redirect = from && from !== '/' ? { redirect: from } : {}
      void router.replace({ name: 'login', query: redirect })
    }
  })

  app.use(router)
  app.mount('#app')
}

void bootstrap()

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { getSession, login as loginRequest, logout as logoutRequest } from '@/api/endpoints'
import { ApiError, setCsrfToken } from '@/api/client'
import type { SessionInfo, UserRole } from '@/api/types'

/**
 * 会话只存在服务端 HttpOnly Cookie；这里仅存用户名、CSRF 与过期时间，
 * 不写 localStorage（docs/07 §5）。
 * role 只用于界面显隐（网关「用户管理」入口）；真正的权限判定永远在服务端。
 */
export const useSessionStore = defineStore('session', () => {
  const username = ref<string | null>(null)
  const csrfToken = ref<string | null>(null)
  const expiresAt = ref<string | null>(null)
  const role = ref<UserRole>('user')
  const userId = ref<number | null>(null)
  const checked = ref(false)
  const loading = ref(false)

  const authenticated = computed(() => Boolean(username.value))
  const isAdmin = computed(() => role.value === 'admin')

  function applySession(data: SessionInfo) {
    username.value = data.username
    csrfToken.value = data.csrf_token
    expiresAt.value = data.expires_at
    role.value = data.role ?? 'user'
    userId.value = data.user_id ?? null
    setCsrfToken(data.csrf_token)
  }

  function clear() {
    username.value = null
    csrfToken.value = null
    expiresAt.value = null
    role.value = 'user'
    userId.value = null
    setCsrfToken(null)
  }

  async function ensureSession(): Promise<boolean> {
    if (checked.value && authenticated.value) return true
    loading.value = true
    try {
      const session = await getSession()
      applySession(session)
      return true
    } catch (error) {
      clear()
      if (!(error instanceof ApiError) || error.status !== 401) {
        // 网络错误也按未登录处理，由页面提示重试
      }
      return false
    } finally {
      checked.value = true
      loading.value = false
    }
  }

  async function login(user: string, password: string): Promise<void> {
    loading.value = true
    try {
      await loginRequest(user, password)
      // 契约要求登录后再取一次 session，以服务端返回为准
      const session = await getSession()
      applySession(session)
      checked.value = true
    } finally {
      loading.value = false
    }
  }

  async function logout(): Promise<void> {
    try {
      await logoutRequest()
    } finally {
      clear()
      checked.value = true
    }
  }

  return {
    username,
    csrfToken,
    expiresAt,
    role,
    userId,
    checked,
    loading,
    authenticated,
    isAdmin,
    ensureSession,
    login,
    logout,
    clear,
    applySession,
  }
})

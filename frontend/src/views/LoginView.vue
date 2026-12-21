<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import UiKbd from '@/components/ui/UiKbd.vue'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { ApiError } from '@/api/client'
import { describeError } from '@/utils/status'

const session = useSessionStore()
const ui = useUiStore()
const router = useRouter()
const route = useRoute()

const username = ref('')
const password = ref('')
const error = ref<string | null>(null)
const submitting = ref(false)
const usernameInput = ref<HTMLInputElement | null>(null)

const redirect = computed(() => {
  const value = route.query.redirect
  return typeof value === 'string' && value.startsWith('/') ? value : '/'
})

const themeIcon = computed(() => {
  if (ui.themeMode === 'system') return 'sliders'
  return ui.theme === 'dark' ? 'moon' : 'sun'
})

const themeLabel = computed(() => {
  if (ui.themeMode === 'system') return '跟随系统'
  return ui.theme === 'dark' ? '深色主题' : '浅色主题'
})

onMounted(() => {
  usernameInput.value?.focus()
})

async function submit() {
  error.value = null
  if (!username.value.trim() || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  submitting.value = true
  try {
    await session.login(username.value.trim(), password.value)
    password.value = ''
    // A new session must not reuse the previous user's Pinia data or pending requests.
    const destination = new URL(router.resolve(redirect.value).href, window.location.href)
    window.location.replace(destination.origin === window.location.origin ? destination.href : '/')
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      // 登录失败统一提示，不区分用户名/密码错误
      error.value = '登录失败，请检查用户名或密码'
    } else if (err instanceof ApiError && err.status === 429) {
      error.value = '尝试过于频繁，请稍后再试'
    } else {
      error.value = describeError(err)
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login">
    <section class="login__aside" aria-label="产品介绍">
      <div class="login__aside-inner">
        <div class="login__brand">
          <span class="login__mark" aria-hidden="true">
            <AppIcon name="layers" :size="20" />
          </span>
          <span class="login__brand-text">
            <span class="login__brand-name">Credits Hub</span>
            <span class="login__brand-sub">AI 额度与签到控制台</span>
          </span>
        </div>

        <div class="login__pitch">
          <h2 class="login__headline">一个工作台，<br />管理你的 AI 额度。</h2>
        </div>

        <ul class="login__points">
          <li>
            <span class="login__point-icon" aria-hidden="true"><AppIcon name="accounts" :size="15" /></span>
            <span>
              <strong>账号与授权一处管理</strong>
            </span>
          </li>
          <li>
            <span class="login__point-icon" aria-hidden="true"><AppIcon name="calendar" :size="15" /></span>
            <span>
              <strong>签到与余额自动同步</strong>
            </span>
          </li>
          <li>
            <span class="login__point-icon" aria-hidden="true"><AppIcon name="server" :size="15" /></span>
            <span>
              <strong>网关密钥与调用明细</strong>
            </span>
          </li>
        </ul>

      </div>
    </section>

    <main class="login__main">
      <div class="login__main-top">
        <span class="login__mobile-brand">
          <span class="login__mark" aria-hidden="true"><AppIcon name="layers" :size="18" /></span>
          <span class="login__brand-name">Credits Hub</span>
        </span>
        <button
          class="login__theme"
          type="button"
          :aria-label="`切换主题，当前 ${themeLabel}`"
          :title="`主题：${themeLabel}`"
          @click="ui.cycleThemeMode()"
        >
          <AppIcon :name="themeIcon" :size="17" />
        </button>
      </div>

      <section class="login__card" aria-labelledby="login-title">
        <div class="login__intro">
          <h1 id="login-title" class="login__title">登录 Credits Hub</h1>
          <p class="login__sub">使用工作台账号继续</p>
        </div>

        <form class="login__form" novalidate @submit.prevent="submit">
          <div class="field">
            <label class="field-label" for="login-username">用户名</label>
            <input
              id="login-username"
              ref="usernameInput"
              v-model="username"
              class="input"
              type="text"
              name="username"
              autocomplete="username"
              spellcheck="false"
              :disabled="submitting"
            />
          </div>

          <div class="field">
            <label class="field-label" for="login-password">密码</label>
            <input
              id="login-password"
              v-model="password"
              class="input"
              type="password"
              name="password"
              autocomplete="current-password"
              :disabled="submitting"
            />
          </div>

          <div v-if="error" class="alert alert--danger" role="alert">
            <AppIcon name="alert-circle" :size="16" />
            <div class="alert__body">{{ error }}</div>
          </div>

          <button class="btn btn--primary btn--block login__submit" type="submit" :disabled="submitting">
            <AppIcon v-if="submitting" name="spinner" :size="16" />
            {{ submitting ? '登录中…' : '登录' }}
          </button>
        </form>

        <div class="login__hint">
          <span>按 <UiKbd :keys="['Enter']" /> 提交</span>
          <span class="login__hint-dot" aria-hidden="true">·</span>
          <span>支持明暗主题</span>
        </div>
      </section>

    </main>
  </div>
</template>

<style scoped>
.login {
  display: grid;
  grid-template-columns: minmax(0, 1.02fr) minmax(0, 1fr);
  min-height: 100vh;
  background: var(--bg);
}

/* ---------- 左侧品牌面板 ---------- */
.login__aside {
  position: relative;
  display: flex;
  align-items: center;
  padding: 48px clamp(28px, 5vw, 72px);
  overflow: hidden;
  background:
    radial-gradient(120% 90% at 8% 0%, color-mix(in oklch, var(--primary) 30%, transparent) 0%, transparent 58%),
    radial-gradient(90% 80% at 100% 100%, color-mix(in oklch, var(--chart-2) 22%, transparent) 0%, transparent 60%),
    var(--sidebar);
  border-right: 1px solid var(--border);
}

.login__aside::after {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(color-mix(in oklch, var(--border) 55%, transparent) 1px, transparent 1px),
    linear-gradient(90deg, color-mix(in oklch, var(--border) 55%, transparent) 1px, transparent 1px);
  background-size: 44px 44px;
  mask-image: radial-gradient(75% 65% at 50% 42%, black 0%, transparent 100%);
  opacity: 0.5;
  pointer-events: none;
}

.login__aside-inner {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 34px;
  width: 100%;
  max-width: 460px;
  margin-inline: auto;
}

.login__brand {
  display: flex;
  align-items: center;
  gap: 10px;
}

.login__mark {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--accent-soft);
  color: var(--accent);
  flex: none;
}

.login__brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.login__brand-name {
  font-size: 14px;
  font-weight: 600;
}

.login__brand-sub {
  font-size: 11px;
  color: var(--muted);
}

.login__pitch {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.login__eyebrow {
  color: var(--accent);
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.login__headline {
  font-size: clamp(24px, 2.6vw, 32px);
  line-height: 1.34;
  font-weight: 600;
  letter-spacing: -0.02em;
  max-width: 22ch;
}

.login__lede {
  max-width: 38ch;
  color: var(--muted);
  font-size: 13.5px;
  line-height: 22px;
}

.login__points {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.login__points li {
  display: flex;
  gap: 11px;
  align-items: flex-start;
}

.login__point-icon {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  margin-top: 1px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--card);
  color: var(--accent);
}

.login__points strong {
  display: block;
  font-size: 13px;
  font-weight: 600;
  line-height: 20px;
}

.login__points em {
  display: block;
  color: var(--muted);
  font-style: normal;
  font-size: 12px;
  line-height: 19px;
}

.login__aside-foot {
  padding-top: 6px;
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: 11.5px;
  line-height: 18px;
}

/* ---------- 右侧登录区 ---------- */
.login__main {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 18px;
  padding: 28px clamp(20px, 5vw, 56px);
  min-width: 0;
}

.login__main-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  align-self: center;
  width: 100%;
  max-width: 400px;
}

.login__mobile-brand {
  display: none;
  align-items: center;
  gap: 8px;
}

.login__theme {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  margin-left: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--card);
  color: var(--text-secondary);
  cursor: pointer;
}

.login__theme:hover {
  border-color: var(--border-hover);
  color: var(--text);
}

.login__theme:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

.login__card {
  align-self: center;
  width: 100%;
  max-width: 400px;
  padding: 26px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--card);
  box-shadow: var(--surface-shadow-raised);
}

.login__intro {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-bottom: 20px;
}

.login__title {
  font-size: 21px;
  line-height: 29px;
  font-weight: 600;
  letter-spacing: -0.015em;
}

.login__sub {
  font-size: 12px;
  line-height: 18px;
  color: var(--muted);
}

.login__form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.login__submit {
  height: 40px;
  margin-top: 2px;
}

.login__hint {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 16px;
  padding-top: 13px;
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: 11px;
}

.login__hint span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.login__hint-dot {
  color: var(--border-hover);
}

.login__foot {
  align-self: center;
  width: 100%;
  max-width: 400px;
  text-align: center;
  color: var(--muted);
}

.login__foot code {
  color: var(--text);
}

@media (max-width: 900px) {
  .login {
    grid-template-columns: minmax(0, 1fr);
  }

  .login__aside {
    display: none;
  }

  .login__main {
    justify-content: flex-start;
    padding-top: 7vh;
  }

  .login__mobile-brand {
    display: flex;
  }
}

@media (max-width: 767px) {
  .login__card {
    padding: 22px 18px;
    border-radius: var(--radius-md);
  }

  .login__main {
    padding-top: 5vh;
  }
}
</style>

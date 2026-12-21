<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import AppModal from '@/components/AppModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import ErrorState from '@/components/ErrorState.vue'
import SkeletonBlock from '@/components/SkeletonBlock.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiDropdown from '@/components/ui/UiDropdown.vue'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { createUser, deleteUser, getUsers, patchUser } from '@/api/endpoints'
import type { HubUser, UserRole } from '@/api/types'
import { describeError } from '@/utils/status'
import { formatTimestamp } from '@/utils/format'

const session = useSessionStore()
const ui = useUiStore()

const loading = ref(false)
const error = ref<string | null>(null)
const users = ref<HubUser[]>([])

const search = ref('')
const roleFilter = ref<'all' | 'admin' | 'user'>('all')
const statusFilter = ref<'all' | 'enabled' | 'disabled'>('all')

const createOpen = ref(false)
const creating = ref(false)
const createError = ref<string | null>(null)
const createForm = reactive({ username: '', password: '', role: '' as UserRole | '' })

const resetTarget = ref<HubUser | null>(null)
const resetPassword = ref('')
const resetting = ref(false)
const resetError = ref<string | null>(null)

const deleteTarget = ref<HubUser | null>(null)
const deleting = ref(false)

const busyId = ref<number | null>(null)

const columns = [
  { key: 'user', label: '用户' },
  { key: 'role', label: '角色' },
  { key: 'status', label: '状态' },
  { key: 'created', label: '创建时间' },
  { key: 'actions', label: '操作', align: 'right' as const, width: '72px' },
]

const adminCount = computed(() => users.value.filter((user) => user.role === 'admin').length)
const enabledCount = computed(() => users.value.filter((user) => user.enabled === 1).length)

const filteredUsers = computed(() => {
  const query = search.value.trim().toLowerCase()
  return users.value.filter((user) => {
    if (roleFilter.value !== 'all' && user.role !== roleFilter.value) return false
    if (statusFilter.value === 'enabled' && user.enabled !== 1) return false
    if (statusFilter.value === 'disabled' && user.enabled === 1) return false
    if (query && !user.username.toLowerCase().includes(query)) return false
    return true
  })
})

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = null
  try {
    users.value = (await getUsers()).users
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  createForm.username = ''
  createForm.password = ''
  createForm.role = ''
  createError.value = null
  createOpen.value = true
}

async function submitCreate() {
  if (creating.value) return
  createError.value = null
  const username = createForm.username.trim()
  if (username.length < 3) {
    createError.value = '用户名至少 3 个字符'
    return
  }
  if (createForm.password.length < 8) {
    createError.value = '密码至少 8 个字符'
    return
  }
  if (!createForm.role) {
    createError.value = '请选择用户角色'
    return
  }
  creating.value = true
  try {
    await createUser(username, createForm.password, createForm.role)
    createOpen.value = false
    ui.notify('success', `已创建用户 ${username}`)
    await load()
  } catch (err) {
    createError.value = describeError(err)
  } finally {
    creating.value = false
  }
}

async function toggleEnabled(user: HubUser) {
  if (busyId.value !== null || user.id === session.userId) return
  busyId.value = user.id
  try {
    await patchUser(user.id, { enabled: user.enabled === 0 })
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyId.value = null
  }
}

async function toggleRole(user: HubUser) {
  if (busyId.value !== null || user.id === session.userId) return
  busyId.value = user.id
  const next: UserRole = user.role === 'admin' ? 'user' : 'admin'
  try {
    await patchUser(user.id, { role: next })
    ui.notify('success', `${user.username} 现在是${next === 'admin' ? '管理员' : '普通用户'}`)
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyId.value = null
  }
}

function openReset(user: HubUser) {
  resetTarget.value = user
  resetPassword.value = ''
  resetError.value = null
}

async function submitReset() {
  const target = resetTarget.value
  if (!target || resetting.value) return
  resetError.value = null
  if (resetPassword.value.length < 8) {
    resetError.value = '新密码至少 8 个字符'
    return
  }
  resetting.value = true
  try {
    await patchUser(target.id, { password: resetPassword.value })
    resetTarget.value = null
    ui.notify('success', `${target.username} 的密码已重置`)
  } catch (err) {
    resetError.value = describeError(err)
  } finally {
    resetting.value = false
  }
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await deleteUser(target.id)
    deleteTarget.value = null
    ui.notify('success', '用户已删除')
    await load()
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    deleting.value = false
  }
}

watch(
  () => ui.refreshTick,
  () => {
    void load()
  },
)

onMounted(async () => {
  if (!session.checked) await session.ensureSession()
  await load()
})
</script>

<template>
  <div class="page users-page">
    <PageHeader
      title="用户管理"
    >
      <template #actions>
        <button class="btn" type="button" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新
        </button>
        <button class="btn btn--primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建用户
        </button>
      </template>
    </PageHeader>

    <ErrorState v-if="error && users.length === 0" :message="error" title="用户列表加载失败" @retry="load" />

    <div v-else-if="loading && users.length === 0" class="card">
      <SkeletonBlock :rows="4" />
    </div>

    <UiCard v-else bare>
      <div class="users-toolbar">
        <div class="users-toolbar__search">
          <UiInput v-model="search" icon="search" placeholder="搜索用户名…" size="sm" aria-label="搜索用户名" />
        </div>
        <div class="ui-chips" role="group" aria-label="角色筛选">
          <button
            v-for="choice in [
              { value: 'all', label: '全部角色' },
              { value: 'admin', label: '管理员' },
              { value: 'user', label: '普通用户' },
            ] as const"
            :key="choice.value"
            class="ui-chip"
            :class="{ 'is-active': roleFilter === choice.value }"
            type="button"
            @click="roleFilter = choice.value"
          >
            {{ choice.label }}
          </button>
        </div>
        <div class="ui-chips" role="group" aria-label="状态筛选">
          <button
            v-for="choice in [
              { value: 'all', label: '全部状态' },
              { value: 'enabled', label: '启用' },
              { value: 'disabled', label: '已停用' },
            ] as const"
            :key="choice.value"
            class="ui-chip"
            :class="{ 'is-active': statusFilter === choice.value }"
            type="button"
            @click="statusFilter = choice.value"
          >
            {{ choice.label }}
          </button>
        </div>
        <div class="users-toolbar__stats">
          <UiBadge tone="neutral">{{ users.length }} 个用户</UiBadge>
          <UiBadge tone="accent">{{ adminCount }} 管理员</UiBadge>
          <UiBadge tone="success">{{ enabledCount }} 启用</UiBadge>
        </div>
      </div>

      <div class="users-count">
        <span>共 {{ filteredUsers.length }} 条</span>
        <span class="muted">停用后该用户无法登录，已签发的 Key 也会立即失效。</span>
      </div>

      <UiTable :columns="columns" :empty="filteredUsers.length === 0" empty-title="没有匹配的用户" empty-description="调整筛选或搜索词后再试。">
        <tr v-for="user in filteredUsers" :key="user.id">
          <td>
            <div class="user-cell">
              <span class="user-cell__avatar" aria-hidden="true">{{ user.username.charAt(0).toUpperCase() }}</span>
              <span class="user-cell__name">{{ user.username }}</span>
              <UiBadge v-if="user.id === session.userId" tone="accent">当前登录</UiBadge>
            </div>
          </td>
          <td>
            <UiBadge :tone="user.role === 'admin' ? 'accent' : 'neutral'">
              {{ user.role === 'admin' ? '管理员' : '普通用户' }}
            </UiBadge>
          </td>
          <td>
            <UiBadge :tone="user.enabled ? 'success' : 'danger'" dot>
              {{ user.enabled ? '启用' : '已停用' }}
            </UiBadge>
          </td>
          <td class="small nowrap">{{ formatTimestamp(user.created_at) }}</td>
          <td class="is-right">
            <UiDropdown compact label="更多操作">
              <button
                role="menuitem"
                type="button"
                :disabled="busyId === user.id || user.id === session.userId"
                @click="toggleRole(user)"
              >
                <AppIcon name="shield" :size="14" />
                {{ user.role === 'admin' ? '降为普通用户' : '设为管理员' }}
              </button>
              <button role="menuitem" type="button" @click="openReset(user)">
                <AppIcon name="key" :size="14" />
                重置密码
              </button>
              <button
                role="menuitem"
                type="button"
                :disabled="busyId === user.id || user.id === session.userId"
                @click="toggleEnabled(user)"
              >
                <AppIcon :name="user.enabled ? 'pause' : 'play'" :size="14" />
                {{ user.enabled ? '停用账号' : '启用账号' }}
              </button>
              <button
                class="is-danger"
                role="menuitem"
                type="button"
                :disabled="user.id === session.userId"
                @click="deleteTarget = user"
              >
                <AppIcon name="trash" :size="14" />
                删除用户
              </button>
            </UiDropdown>
          </td>
        </tr>
      </UiTable>

      <template #footer>
        <p class="field-hint users-foot">
          「当前登录」这一行不能停用、不能降级、不能删除 —— 避免把自己锁在外面。
        </p>
        <UiBadge tone="neutral">{{ filteredUsers.length }} / {{ users.length }}</UiBadge>
      </template>
    </UiCard>

    <AppModal :open="createOpen" title="新建用户" width="460px" @close="createOpen = false">
      <div class="field">
        <label class="field-label" for="new-username">用户名</label>
        <input
          id="new-username"
          v-model="createForm.username"
          class="input"
          type="text"
          autocomplete="off"
          spellcheck="false"
          maxlength="64"
        />
        <span class="field-hint">3–64 个字符；登录名，创建后不可改。</span>
      </div>

      <div class="field">
        <label class="field-label" for="new-password">初始密码</label>
        <input
          id="new-password"
          v-model="createForm.password"
          class="input"
          type="password"
          autocomplete="new-password"
          maxlength="512"
        />
        <span class="field-hint">至少 8 个字符；建议让本人登录后自行改掉。</span>
      </div>

      <div class="field">
        <label class="field-label" for="new-role">角色</label>
        <select id="new-role" v-model="createForm.role" class="select">
          <option disabled value="">请选择角色</option>
          <option value="user">普通用户（只看自己的账号与 Key）</option>
          <option value="admin">管理员（可管理所有用户）</option>
        </select>
      </div>

      <div v-if="createError" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ createError }}</div>
      </div>

      <template #footer>
        <button class="btn" type="button" :disabled="creating" @click="createOpen = false">取消</button>
        <button class="btn btn--primary" type="button" :disabled="creating" @click="submitCreate">
          <AppIcon :name="creating ? 'spinner' : 'user'" :size="15" :class="{ spin: creating }" />
          {{ creating ? '创建中…' : '创建用户' }}
        </button>
      </template>
    </AppModal>

    <AppModal
      :open="resetTarget !== null"
      :title="`重置 ${resetTarget?.username ?? ''} 的密码`"
      width="440px"
      @close="resetTarget = null"
    >
      <div class="field">
        <label class="field-label" for="reset-password">新密码</label>
        <input
          id="reset-password"
          v-model="resetPassword"
          class="input"
          type="password"
          autocomplete="new-password"
          maxlength="512"
        />
        <span class="field-hint">至少 8 个字符；对方已登录的会话会在下次请求时失效。</span>
      </div>

      <div v-if="resetError" class="alert alert--danger" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">{{ resetError }}</div>
      </div>

      <template #footer>
        <button class="btn" type="button" :disabled="resetting" @click="resetTarget = null">取消</button>
        <button class="btn btn--primary" type="button" :disabled="resetting" @click="submitReset">
          {{ resetting ? '提交中…' : '重置密码' }}
        </button>
      </template>
    </AppModal>

    <ConfirmDialog
      :open="deleteTarget !== null"
      title="删除用户"
      :message="`删除「${deleteTarget?.username ?? ''}」后，该用户的账号归属与网关 Key 一并消失，且不可恢复。`"
      confirm-label="删除"
      danger
      :loading="deleting"
      @confirm="confirmDelete"
      @close="deleteTarget = null"
    />
  </div>
</template>

<style scoped>
.users-page {
  display: flex;
  flex-direction: column;
  gap: var(--gap-4);
}

.users-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}

.users-toolbar__search {
  width: 200px;
  flex: 0 1 220px;
}

.users-toolbar__stats {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  flex-wrap: wrap;
}

.users-count {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 14px 0;
  color: var(--muted);
  font-size: 11.5px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.user-cell__avatar {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  flex: none;
  border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--secondary);
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 600;
}

.user-cell__name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.users-foot {
  margin: 0;
  text-align: left;
}

@media (max-width: 767px) {
  .users-toolbar__search {
    flex-basis: 100%;
    width: 100%;
  }

  .users-toolbar__stats {
    margin-left: 0;
  }
}
</style>

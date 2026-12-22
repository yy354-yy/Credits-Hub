<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import AppModal from '@/components/AppModal.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiCard from '@/components/ui/UiCard.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import {
  createAnnouncement,
  deleteAnnouncement,
  getAnnouncements,
  offlineAnnouncement,
  publishAnnouncement,
  updateAnnouncement,
} from '@/api/endpoints'
import { ApiError } from '@/api/client'
import type { Announcement, AnnouncementLevel, AnnouncementStatus } from '@/api/types'
import { describeError } from '@/utils/status'
import { formatDateTime } from '@/utils/format'
import { useAnnouncementsStore } from '@/stores/announcements'
import { useUiStore } from '@/stores/ui'

const PAGE_SIZE = 20

const announcements = useAnnouncementsStore()
const ui = useUiStore()

const loading = ref(false)
const error = ref<string | null>(null)
const items = ref<Announcement[]>([])
const total = ref(0)
const page = ref(1)
const statusFilter = ref<'' | AnnouncementStatus>('')
const busyId = ref<string | null>(null)

const modalOpen = ref(false)
const editing = ref<Announcement | null>(null)
const saving = ref(false)
const formError = ref<string | null>(null)
const fieldErrors = reactive<Record<string, string>>({})

const form = reactive({
  title: '',
  body: '',
  level: 'info' as AnnouncementLevel,
  pinned: false,
  expiresAt: '',
})

const deleteTarget = ref<Announcement | null>(null)
const deleting = ref(false)

const LEVEL_OPTIONS: { value: AnnouncementLevel; label: string; tone: 'info' | 'warning' | 'danger' }[] = [
  { value: 'info', label: '普通公告', tone: 'info' },
  { value: 'warning', label: '重要提醒', tone: 'warning' },
  { value: 'critical', label: '紧急通知', tone: 'danger' },
]

const STATUS_OPTIONS: { value: '' | AnnouncementStatus; label: string }[] = [
  { value: '', label: '全部状态' },
  { value: 'draft', label: '草稿' },
  { value: 'published', label: '已发布' },
  { value: 'offline', label: '已下线' },
]

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

function levelMeta(level: AnnouncementLevel) {
  return LEVEL_OPTIONS.find((item) => item.value === level) ?? LEVEL_OPTIONS[0]
}

function statusMeta(status: AnnouncementStatus): { label: string; tone: 'neutral' | 'success' | 'warning' } {
  if (status === 'published') return { label: '已发布', tone: 'success' }
  if (status === 'offline') return { label: '已下线', tone: 'warning' }
  return { label: '草稿', tone: 'neutral' }
}

function toInputDateTime(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function fromInputDateTime(value: string): string | null {
  if (!value.trim()) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

function clearErrors() {
  formError.value = null
  for (const key of Object.keys(fieldErrors)) delete fieldErrors[key]
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const data = await getAnnouncements({
      status: statusFilter.value,
      page: page.value,
      page_size: PAGE_SIZE,
    })
    items.value = data.items
    total.value = data.total
  } catch (err) {
    error.value = describeError(err)
  } finally {
    loading.value = false
  }
}

function changeStatusFilter(value: '' | AnnouncementStatus) {
  statusFilter.value = value
  page.value = 1
  void load()
}

function goPage(next: number) {
  const target = Math.min(pageCount.value, Math.max(1, next))
  if (target === page.value) return
  page.value = target
  void load()
}

function openCreate() {
  editing.value = null
  form.title = ''
  form.body = ''
  form.level = 'info'
  form.pinned = false
  form.expiresAt = ''
  clearErrors()
  modalOpen.value = true
}

function openEdit(item: Announcement) {
  editing.value = item
  form.title = item.title
  form.body = item.body
  form.level = item.level
  form.pinned = item.pinned
  form.expiresAt = toInputDateTime(item.expires_at)
  clearErrors()
  modalOpen.value = true
}

function validateForm(): boolean {
  clearErrors()
  if (!form.title.trim()) fieldErrors.title = '请输入公告标题'
  else if (form.title.trim().length > 120) fieldErrors.title = '标题最多 120 个字'
  if (!form.body.trim()) fieldErrors.body = '请输入公告正文'
  else if (form.body.trim().length > 4000) fieldErrors.body = '正文最多 4000 个字'
  if (form.expiresAt) {
    const expires = new Date(form.expiresAt)
    if (Number.isNaN(expires.getTime())) fieldErrors.expires_at = '有效期时间格式不正确'
    else if (expires.getTime() <= Date.now()) fieldErrors.expires_at = '有效期必须晚于当前时间'
  }
  return Object.keys(fieldErrors).length === 0
}

async function save() {
  if (!validateForm() || saving.value) return
  saving.value = true
  const payload = {
    title: form.title.trim(),
    body: form.body.trim(),
    level: form.level,
    pinned: form.pinned,
    expires_at: fromInputDateTime(form.expiresAt),
  }
  try {
    if (editing.value) await updateAnnouncement(editing.value.id, payload)
    else await createAnnouncement(payload)
    modalOpen.value = false
    ui.notify('success', editing.value ? '公告已更新' : '公告已创建')
    await load()
    await announcements.loadActive(true)
  } catch (err) {
    const message = describeError(err)
    formError.value = message
    if (err instanceof ApiError) {
      const code = String((err as ApiError & { code?: string }).code ?? '')
      if (code === 'VALIDATION_ERROR' && message.includes('title')) fieldErrors.title = message
      if (message.includes('expires_at')) fieldErrors.expires_at = message
    }
  } finally {
    saving.value = false
  }
}

async function publish(item: Announcement) {
  if (busyId.value) return
  busyId.value = String(item.id)
  try {
    await publishAnnouncement(item.id)
    ui.notify('success', `已发布公告「${item.title}」`)
    await load()
    await announcements.loadActive(true)
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyId.value = null
  }
}

async function offline(item: Announcement) {
  if (busyId.value) return
  busyId.value = String(item.id)
  try {
    await offlineAnnouncement(item.id)
    ui.notify('success', `已下线公告「${item.title}」`)
    await load()
    await announcements.loadActive(true)
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    busyId.value = null
  }
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await deleteAnnouncement(target.id)
    deleteTarget.value = null
    ui.notify('success', `已删除公告「${target.title}」`)
    if (items.value.length === 1 && page.value > 1) page.value -= 1
    await load()
    await announcements.loadActive(true)
  } catch (err) {
    ui.notify('error', describeError(err))
  } finally {
    deleting.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="announcements-page">
    <PageHeader
      eyebrow="系统"
      title="系统公告"
      description="发布站内公告，已发布且未过期的公告会展示在所有登录用户页面顶部；置顶公告优先展示。"
    >
      <template #actions>
        <button class="btn btn--primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建公告
        </button>
      </template>
    </PageHeader>

    <div class="announcement-toolbar">
      <div class="status-chips" role="group" aria-label="按状态筛选公告">
        <button
          v-for="option in STATUS_OPTIONS"
          :key="option.value || 'all'"
          class="chip"
          :class="{ 'is-active': statusFilter === option.value }"
          type="button"
          :aria-pressed="statusFilter === option.value"
          @click="changeStatusFilter(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
      <button class="btn btn--sm" type="button" :disabled="loading" @click="load">
        <AppIcon :name="loading ? 'spinner' : 'refresh'" :size="13" :class="{ spin: loading }" />
        刷新
      </button>
    </div>

    <ErrorState v-if="error" :message="error" @retry="load" />

    <UiCard v-else flush>
      <div v-if="loading && items.length === 0" class="announcement-loading small muted">加载中…</div>
      <EmptyState
        v-else-if="items.length === 0"
        icon="bell"
        title="还没有公告"
        :text="statusFilter ? '当前状态下没有公告，换一个筛选看看。' : '点击右上角「新建公告」创建第一条系统公告。'"
      />
      <ul v-else class="announcement-list">
        <li v-for="item in items" :key="item.id" class="announcement-item">
          <div class="announcement-item__main">
            <div class="announcement-item__head">
              <UiBadge :tone="levelMeta(item.level).tone">{{ levelMeta(item.level).label }}</UiBadge>
              <UiBadge :tone="statusMeta(item.status).tone" dot>{{ statusMeta(item.status).label }}</UiBadge>
              <UiBadge v-if="item.pinned" tone="accent">置顶</UiBadge>
              <h2 class="announcement-item__title">{{ item.title }}</h2>
            </div>
            <p class="announcement-item__body">{{ item.body }}</p>
            <dl class="announcement-item__meta">
              <div>
                <dt>发布时间</dt>
                <dd>{{ item.published_at ? formatDateTime(item.published_at) : '未发布' }}</dd>
              </div>
              <div>
                <dt>有效期至</dt>
                <dd>{{ item.expires_at ? formatDateTime(item.expires_at) : '长期有效' }}</dd>
              </div>
              <div>
                <dt>最近更新</dt>
                <dd>{{ item.updated_at ? formatDateTime(item.updated_at) : '—' }}</dd>
              </div>
            </dl>
          </div>
          <div class="announcement-item__actions">
            <button
              v-if="item.status !== 'published'"
              class="btn btn--sm btn--primary"
              type="button"
              :disabled="busyId === String(item.id)"
              @click="publish(item)"
            >
              <AppIcon name="upload" :size="13" />
              {{ busyId === String(item.id) ? '发布中…' : '发布' }}
            </button>
            <button
              v-else
              class="btn btn--sm"
              type="button"
              :disabled="busyId === String(item.id)"
              @click="offline(item)"
            >
              <AppIcon name="pause" :size="13" />
              {{ busyId === String(item.id) ? '下线中…' : '下线' }}
            </button>
            <button class="btn btn--sm" type="button" @click="openEdit(item)">
              <AppIcon name="edit" :size="13" />
              编辑
            </button>
            <button class="btn btn--sm btn--danger" type="button" @click="deleteTarget = item">
              <AppIcon name="trash" :size="13" />
              删除
            </button>
          </div>
        </li>
      </ul>
      <template v-if="total > 0" #footer>
        <div class="announcement-pager">
          <span class="small muted">共 {{ total }} 条 · 第 {{ page }} / {{ pageCount }} 页</span>
          <div class="announcement-pager__btns">
            <button class="btn btn--sm" type="button" :disabled="page <= 1 || loading" @click="goPage(page - 1)">
              <AppIcon name="chevron-left" :size="13" />
              上一页
            </button>
            <button class="btn btn--sm" type="button" :disabled="page >= pageCount || loading" @click="goPage(page + 1)">
              下一页
              <AppIcon name="chevron-right" :size="13" />
            </button>
          </div>
        </div>
      </template>
    </UiCard>

    <AppModal
      :open="modalOpen"
      :title="editing ? '编辑公告' : '新建公告'"
      width="620px"
      :closable="!saving"
      :close-on-escape="!saving"
      @close="modalOpen = false"
    >
      <form id="announcement-form" class="announcement-form" novalidate @submit.prevent="save">
        <div class="field">
          <label class="field-label" for="announcement-title">标题</label>
          <input
            id="announcement-title"
            v-model="form.title"
            class="input"
            type="text"
            maxlength="120"
            placeholder="例如：12 月 25 日 02:00–03:00 系统维护"
            :disabled="saving"
            :aria-invalid="Boolean(fieldErrors.title)"
          />
          <span v-if="fieldErrors.title" class="field-error">
            <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.title }}
          </span>
        </div>

        <div class="announcement-form__row">
          <div class="field">
            <label class="field-label" for="announcement-level">级别</label>
            <select id="announcement-level" v-model="form.level" class="select" :disabled="saving">
              <option v-for="option in LEVEL_OPTIONS" :key="option.value" :value="option.value">
                {{ option.label }}
              </option>
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="announcement-expires">有效期至（可选）</label>
            <input
              id="announcement-expires"
              v-model="form.expiresAt"
              class="input"
              type="datetime-local"
              :disabled="saving"
              :aria-invalid="Boolean(fieldErrors.expires_at)"
            />
            <span v-if="fieldErrors.expires_at" class="field-error">
              <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.expires_at }}
            </span>
            <span v-else class="field-hint">留空表示发布后长期有效，直到手动下线。</span>
          </div>
        </div>

        <div class="field">
          <label class="field-label" for="announcement-body">正文</label>
          <textarea
            id="announcement-body"
            v-model="form.body"
            class="textarea"
            rows="6"
            maxlength="4000"
            placeholder="公告正文，支持换行；请勿包含账号、Key 等敏感信息。"
            :disabled="saving"
            :aria-invalid="Boolean(fieldErrors.body)"
          ></textarea>
          <span v-if="fieldErrors.body" class="field-error">
            <AppIcon name="alert-circle" :size="12" />{{ fieldErrors.body }}
          </span>
        </div>

        <div class="announcement-form__switch">
          <div>
            <span class="field-label">置顶展示</span>
            <p class="field-hint">置顶公告优先排序；多条公告会按置顶、发布时间依次展示。</p>
          </div>
          <UiSwitch v-model="form.pinned" :disabled="saving" :label="form.pinned ? '已置顶' : '不置顶'" />
        </div>

        <p v-if="formError" class="alert alert--danger" role="alert">{{ formError }}</p>
      </form>
      <template #footer>
        <button class="btn" type="button" :disabled="saving" @click="modalOpen = false">取消</button>
        <button class="btn btn--primary" type="submit" form="announcement-form" :disabled="saving">
          {{ saving ? '保存中…' : editing ? '保存修改' : '创建草稿' }}
        </button>
      </template>
    </AppModal>

    <ConfirmDialog
      :open="Boolean(deleteTarget)"
      title="删除公告"
      :message="deleteTarget ? `将永久删除公告「${deleteTarget.title}」，已展示的公告会从用户页面移除。` : ''"
      confirm-label="删除"
      danger
      :loading="deleting"
      @close="deleteTarget = null"
      @confirm="confirmDelete"
    />
  </div>
</template>

<style scoped>
.announcements-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.announcement-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.status-chips {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.chip {
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
  transition:
    background-color 120ms ease-out,
    border-color 120ms ease-out,
    color 120ms ease-out;
}

.chip:hover {
  border-color: var(--border-hover);
  color: var(--text);
}

.chip.is-active {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.announcement-loading {
  display: flex;
  justify-content: center;
  padding: 28px;
}

.announcement-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}

.announcement-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 18px;
  border-bottom: 1px solid var(--border);
}

.announcement-item:last-child {
  border-bottom: 0;
}

.announcement-item__main {
  min-width: 0;
  flex: 1 1 auto;
}

.announcement-item__head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.announcement-item__title {
  margin: 0 0 0 4px;
  color: var(--text);
  font-size: 14px;
  font-weight: 650;
  line-height: 22px;
  overflow-wrap: anywhere;
}

.announcement-item__body {
  margin: 8px 0 0;
  max-width: 78ch;
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 21px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.announcement-item__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin: 10px 0 0;
}

.announcement-item__meta div {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.announcement-item__meta dt {
  color: var(--muted);
  font-size: 11.5px;
}

.announcement-item__meta dd {
  margin: 0;
  color: var(--text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.announcement-item__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
  flex: 0 0 auto;
}

.announcement-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-top: 1px solid var(--border);
}

.announcement-pager__btns {
  display: flex;
  gap: 6px;
}

.announcement-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.announcement-form__row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.announcement-form__switch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}

.announcement-form__switch .field-hint {
  margin: 2px 0 0;
}

@media (max-width: 767px) {
  .announcement-item {
    flex-direction: column;
    gap: 10px;
  }

  .announcement-item__actions {
    justify-content: flex-start;
  }

  .announcement-form__row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

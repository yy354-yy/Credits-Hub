<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import StatusBadge from './StatusBadge.vue'
import CopyButton from './CopyButton.vue'
import ErrorState from './ErrorState.vue'
import { cancelJob, getJob } from '@/api/endpoints'
import { usePlatformsStore } from '@/stores/platforms'
import { useUiStore } from '@/stores/ui'
import { describeError, explainJobError, isSettledState, operationLabel, sourceLabel } from '@/utils/status'
import { formatAmount, formatBalance, formatDateTime, formatDuration, unitLabel } from '@/utils/format'
import { startPoller, type Poller } from '@/utils/polling'
import { trapTabKey } from '@/utils/focusTrap'
import type { Job, JobDetail } from '@/api/types'

const props = defineProps<{
  open: boolean
  jobId: string | null
}>()

const emit = defineEmits<{ close: [] }>()

const platforms = usePlatformsStore()
const ui = useUiStore()

const detail = ref<JobDetail | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const cancelError = ref<string | null>(null)
const cancelling = ref(false)
const pollStopped = ref(false)
const panel = ref<HTMLElement | null>(null)

const MAX_POLL_MS = 180_000
let poller: Poller | null = null
let pollStartedAt = 0
let previousFocus: HTMLElement | null = null
let previousOverflow = ''

const job = computed<Job | null>(() => detail.value?.job ?? null)
const phases = computed(() => detail.value?.phases ?? [])
const platformName = computed(() =>
  job.value ? platforms.byId.get(job.value.platform_id)?.display_name ?? job.value.platform_id : '',
)
const explanation = computed(() => explainJobError(job.value))
const canCancel = computed(() => job.value?.state === 'QUEUED')

const PHASE_LABELS: Record<string, string> = {
  QUEUE: '排队',
  PRECHECK: '预检',
  EXECUTE: '执行',
  QUERY: '查询',
  SEND: '发送',
  RECONCILE: '对账',
  FINISH: '完成',
}

function phaseLabel(phase: string): string {
  return PHASE_LABELS[phase] ?? phase
}

async function fetchDetail(): Promise<boolean> {
  if (!props.jobId) return true
  try {
    const data = await getJob(props.jobId)
    detail.value = data
    error.value = null
    if (isSettledState(data.job.state)) {
      pollStopped.value = true
      return true
    }
    if (Date.now() - pollStartedAt > MAX_POLL_MS) {
      pollStopped.value = true
      return true
    }
    return false
  } finally {
    loading.value = false
  }
}

function stopPolling() {
  poller?.stop()
  poller = null
}

function startPolling() {
  stopPolling()
  if (!props.jobId) return
  pollStartedAt = Date.now()
  pollStopped.value = false
  loading.value = !detail.value
  error.value = null
  cancelError.value = null
  poller = startPoller({
    tick: fetchDetail,
    intervalMs: 2000,
    isHidden: () => document.visibilityState === 'hidden',
    onError: (err) => {
      error.value = describeError(err)
    },
  })
}

async function manualRefresh() {
  if (!props.jobId) return
  if (!poller || poller.stopped) {
    pollStartedAt = Date.now()
    pollStopped.value = false
    loading.value = true
    poller = startPoller({
      tick: fetchDetail,
      intervalMs: 2000,
      isHidden: () => document.visibilityState === 'hidden',
      onError: (err) => {
        error.value = describeError(err)
      },
    })
    return
  }
  poller.poke()
}

async function onCancel() {
  if (!props.jobId) return
  cancelling.value = true
  cancelError.value = null
  try {
    await cancelJob(props.jobId)
    ui.notify('success', '任务已取消（QUEUED 状态才可取消）')
    await manualRefresh()
  } catch (err) {
    // 409 等错误必须显示失败，不能当作成功
    cancelError.value = describeError(err)
    ui.notify('error', cancelError.value)
  } finally {
    cancelling.value = false
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    emit('close')
    return
  }
  trapTabKey(event, panel.value)
}

function onVisible() {
  if (props.open && document.visibilityState === 'visible' && poller && !poller.stopped) {
    poller.poke()
  }
}

async function activate() {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  document.addEventListener('keydown', onKeydown)
  document.addEventListener('visibilitychange', onVisible)
  await nextTick()
  panel.value?.focus()
}

function deactivate() {
  stopPolling()
  document.body.style.overflow = previousOverflow
  document.removeEventListener('keydown', onKeydown)
  document.removeEventListener('visibilitychange', onVisible)
  previousFocus?.focus?.()
  previousFocus = null
}

watch(
  () => props.open,
  (open) => {
    if (open) {
      detail.value = null
      void activate()
      startPolling()
    } else {
      deactivate()
    }
  },
)

watch(
  () => props.jobId,
  () => {
    if (!props.open) return
    detail.value = null
    startPolling()
  },
)

onMounted(() => {
  if (props.open) {
    void activate()
    startPolling()
  }
})

onBeforeUnmount(() => {
  stopPolling()
  document.removeEventListener('keydown', onKeydown)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div v-if="open" class="drawer-root">
        <aside
          ref="panel"
          class="drawer"
          role="dialog"
          aria-modal="true"
          aria-label="任务详情"
          tabindex="-1"
        >
          <header class="drawer__head">
            <div class="drawer__head-text">
              <span class="drawer__eyebrow">任务详情</span>
              <h2 class="drawer__title">
                {{ job ? `${job.account_label} · ${operationLabel(job.operation)}` : '加载中…' }}
              </h2>
            </div>
            <button class="btn btn--icon btn--ghost" type="button" aria-label="关闭任务详情" @click="emit('close')">
              <AppIcon name="x" :size="18" />
            </button>
          </header>

          <div class="drawer__body">
            <div v-if="loading && !job" class="stack--sm">
              <div class="skeleton skeleton--line" style="height: 20px"></div>
              <div class="skeleton skeleton--line" style="height: 14px"></div>
              <div class="skeleton skeleton--line" style="height: 14px; width: 70%"></div>
            </div>

            <ErrorState v-else-if="error && !job" :message="error" @retry="manualRefresh" />

            <template v-else-if="job">
              <div v-if="error" class="alert alert--warning">
                <AppIcon name="alert-triangle" :size="16" />
                <div class="alert__body">{{ error }}（显示上次成功读取的数据）</div>
              </div>

              <div class="drawer__layout">
                <div class="drawer__main">
                  <div class="drawer__status">
                    <StatusBadge :value="job.state" />
                    <span class="muted small">{{ sourceLabel(job.source) }}触发</span>
                    <span v-if="pollStopped && !isSettledState(job.state)" class="small muted">
                      已停止自动刷新（超过 3 分钟），可手动刷新
                    </span>
                    <span v-else-if="!isSettledState(job.state)" class="small muted drawer__polling">
                      <AppIcon name="refresh" :size="12" class="spin" />
                      每 2 秒刷新，页面隐藏时暂停
                    </span>
                  </div>

                  <div
                    v-if="explanation"
                    class="alert"
                    :class="job.state === 'SUCCESS' || job.state === 'ALREADY' ? 'alert--success' : 'alert--warning'"
                  >
                    <AppIcon :name="job.state === 'SUCCESS' || job.state === 'ALREADY' ? 'check' : 'alert-triangle'" :size="16" />
                    <div class="alert__body">{{ explanation }}</div>
                  </div>

                  <div v-if="cancelError" class="alert alert--danger" role="alert">
                    <AppIcon name="alert-circle" :size="16" />
                    <div class="alert__body">
                      <div class="alert__title">取消失败</div>
                      {{ cancelError }}
                    </div>
                  </div>

                  <section v-if="job.result" class="drawer__section">
                    <h3 class="drawer__section-title">结果</h3>
                    <dl class="kv">
                      <div class="kv__row">
                        <dt>奖励</dt>
                        <dd>
                          <template v-if="job.result.reward">
                            <span class="tnum">{{ formatAmount(job.result.reward.amount) }}</span>
                            <span class="unit">{{ unitLabel(job.result.reward.unit) }}</span>
                          </template>
                          <span v-else>—</span>
                        </dd>
                      </div>
                      <div class="kv__row">
                        <dt>余额</dt>
                        <dd>
                          <template v-if="job.result.balance">
                            <span class="tnum">{{ formatBalance(job.result.balance.remaining) }}</span>
                            <span class="unit">{{ unitLabel(job.result.unit) }}</span>
                            <StatusBadge :value="job.result.balance.completeness" kind="completeness" size="sm" />
                          </template>
                          <span v-else>—</span>
                        </dd>
                      </div>
                      <div class="kv__row"><dt>证据来源</dt><dd>{{ job.result.evidence ?? '—' }}</dd></div>
                      <div class="kv__row"><dt>契约版本</dt><dd>{{ job.result.contract_version ?? '—' }}</dd></div>
                      <div class="kv__row"><dt>观测时间</dt><dd>{{ formatDateTime(job.result.observed_at) }}</dd></div>
                    </dl>
                  </section>

                  <section class="drawer__section">
                    <h3 class="drawer__section-title">阶段时间线</h3>
                    <p v-if="phases.length === 0" class="small muted">暂无阶段记录（任务尚未开始执行）。</p>
                    <ol v-else class="timeline">
                      <li v-for="(phase, index) in phases" :key="index" class="timeline__item">
                        <span class="timeline__dot" aria-hidden="true"></span>
                        <div class="timeline__content">
                          <div class="timeline__row">
                            <strong>{{ phaseLabel(phase.phase) }}</strong>
                            <StatusBadge :value="phase.state" size="sm" />
                            <span class="muted small">第 {{ phase.attempt_no }} 次</span>
                            <span v-if="phase.http_status" class="tag">HTTP {{ phase.http_status }}</span>
                          </div>
                          <div class="small muted">
                            {{ formatDateTime(phase.started_at) }} → {{ formatDateTime(phase.finished_at) }}
                          </div>
                          <p v-if="phase.safe_message" class="small timeline__message">{{ phase.safe_message }}</p>
                          <code v-if="phase.safe_code" class="tag">{{ phase.safe_code }}</code>
                        </div>
                      </li>
                    </ol>
                  </section>
                </div>

                <aside class="drawer__aside" aria-label="任务元信息">
                  <section class="drawer__section drawer__meta-card">
                    <h3 class="drawer__section-title">基本信息</h3>
                    <dl class="kv">
                      <div class="kv__row"><dt>平台</dt><dd>{{ platformName }}</dd></div>
                      <div class="kv__row"><dt>账号</dt><dd>{{ job.account_label }}</dd></div>
                      <div class="kv__row"><dt>业务日期</dt><dd>{{ job.business_date }}</dd></div>
                      <div class="kv__row"><dt>创建时间</dt><dd>{{ formatDateTime(job.created_at) }}</dd></div>
                      <div class="kv__row"><dt>完成时间</dt><dd>{{ job.completed_at ? formatDateTime(job.completed_at) : '—' }}</dd></div>
                      <div class="kv__row"><dt>尝试次数</dt><dd>{{ job.attempts }}</dd></div>
                      <div class="kv__row"><dt>耗时</dt><dd>{{ formatDuration(job.created_at, job.completed_at) }}</dd></div>
                      <div class="kv__row">
                        <dt>trace_id</dt>
                        <dd class="kv__trace">
                          <code>{{ job.trace_id ?? '—' }}</code>
                          <CopyButton v-if="job.trace_id" :text="job.trace_id" small />
                        </dd>
                      </div>
                    </dl>
                  </section>
                </aside>
              </div>
            </template>
          </div>

          <footer class="drawer__foot">
            <button class="btn" type="button" @click="manualRefresh">
              <AppIcon name="refresh" :size="15" />
              刷新
            </button>
            <span class="spacer"></span>
            <button
              v-if="canCancel"
              class="btn btn--danger"
              type="button"
              :disabled="cancelling"
              @click="onCancel"
            >
              {{ cancelling ? '取消中…' : '取消任务' }}
            </button>
            <button class="btn btn--primary" type="button" @click="emit('close')">关闭</button>
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>


<style scoped>
.drawer-root {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  justify-content: flex-end;
  background: var(--overlay);
}

.drawer {
  display: flex;
  flex-direction: column;
  width: min(760px, 100vw);
  height: 100vh;
  height: 100dvh;
  background: var(--surface);
  border-left: 1px solid var(--border);
  box-shadow: var(--shadow);
  outline: none;
}

/* F2：右侧 Sheet 两栏（主体 + 元信息卡）。 */
.drawer__layout {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(220px, 0.85fr);
  gap: 18px;
  align-items: start;
}

.drawer__main {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.drawer__aside {
  min-width: 0;
}

.drawer__meta-card {
  position: sticky;
  top: 0;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-raised);
}

.drawer__meta-card .drawer__section-title {
  margin-top: 0;
}

@media (max-width: 900px) {
  .drawer {
    width: min(560px, 100vw);
  }

  .drawer__layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .drawer__aside {
    order: -1;
  }
}


.drawer__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
}

.drawer__eyebrow {
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.08em;
}

.drawer__title {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
  margin-top: 2px;
  word-break: break-word;
}

.drawer__body {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.drawer__status {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.drawer__polling {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.drawer__section {
  border-top: 1px solid var(--border);
  padding-top: 14px;
}

.drawer__section-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 10px;
}

.kv {
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 13px;
}

.kv__row {
  display: grid;
  grid-template-columns: 84px minmax(0, 1fr);
  gap: 10px;
  align-items: baseline;
}

.kv dt {
  color: var(--muted);
  font-size: 12px;
}

.kv dd {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  word-break: break-word;
}

.kv__trace code {
  word-break: break-all;
  color: var(--text);
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 0;
}

.timeline__item {
  position: relative;
  display: flex;
  gap: 12px;
  padding: 0 0 16px;
}

.timeline__item::before {
  content: '';
  position: absolute;
  left: 4px;
  top: 14px;
  bottom: 0;
  width: 1px;
  background: var(--border);
}

.timeline__item:last-child::before {
  display: none;
}

.timeline__dot {
  flex: none;
  width: 9px;
  height: 9px;
  margin-top: 6px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-bg);
}

.timeline__content {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.timeline__row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 13px;
}

.timeline__message {
  color: var(--text);
}

.drawer__foot {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 20px;
  border-top: 1px solid var(--border);
  background: var(--surface);
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 160ms ease;
}

.drawer-enter-active .drawer,
.drawer-leave-active .drawer {
  transition: transform 180ms ease;
}

.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}

.drawer-enter-from .drawer,
.drawer-leave-to .drawer {
  transform: translateX(24px);
}

@media (max-width: 767px) {
  .drawer-root {
    align-items: flex-end;
  }

  .drawer {
    width: 100%;
    height: 92vh;
    height: 92dvh;
    border-left: 0;
    border-top: 1px solid var(--border);
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  }

  .drawer-enter-from .drawer,
  .drawer-leave-to .drawer {
    transform: translateY(24px);
  }

  .kv__row {
    grid-template-columns: 76px minmax(0, 1fr);
  }
}
</style>


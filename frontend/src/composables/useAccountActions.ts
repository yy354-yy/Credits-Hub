/**
 * 账号操作的唯一入口（M12-B）。
 *
 * 页面只负责确认弹窗与布局；发起任务、轮询、刷新单一事实来源都在这里。
 * 详情页和全局账号页共享同一份 busy/feedback，所以同一账号的“查询中/签到中”
 * 在两处都能看到，不会各自发一套请求。
 */
import { reactive, ref } from 'vue'
import {
  getJob,
  patchAccount,
  postBalance,
  postCheckin,
  refreshAccountToken,
  revokeAuthorization,
} from '@/api/endpoints'
import { ApiError } from '@/api/client'
import { describeAuthSessionError, tokenRefreshMessage } from '@/utils/authSession'
import { useAccountsStore } from '@/stores/accounts'
import { useBalancesStore } from '@/stores/balances'
import { useSettingsStore } from '@/stores/settings'
import { useTodayStore } from '@/stores/today'
import { useUiStore } from '@/stores/ui'
import {
  describeError,
  describeSkipCode,
  explainJobError,
  isSettledState,
  jobStateMeta,
  type Tone,
} from '@/utils/status'
import { todayIsoIn } from '@/utils/format'
import type { Account, Job } from '@/api/types'
import type { AccountVM } from '@/utils/accountVm'

export type ActionKind = 'balance' | 'checkin' | 'refresh' | 'toggle' | 'rename' | 'revoke' | 'delete'

export interface Feedback {
  tone: Tone
  text: string
}

export interface BatchResult {
  submitted: number
  skipped: { accountId: string; reason: string }[]
  settled: Job[]
}

const WAIT_LIMIT_MS = 45_000

const busy = reactive<Record<string, ActionKind | undefined>>({})
const feedback = reactive<Record<string, Feedback | undefined>>({})
const batchBusy = ref(false)
const controllers = new Set<AbortController>()

function setFeedback(id: string, tone: Tone, text: string) {
  feedback[id] = { tone, text }
}

function clearFeedback(id: string) {
  delete feedback[id]
}

function busyFor(id: string): ActionKind | null {
  return busy[id] ?? null
}

function feedbackFor(id: string): Feedback | null {
  return feedback[id] ?? null
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

function newController(): AbortController {
  const controller = new AbortController()
  controllers.add(controller)
  return controller
}

function release(controller: AbortController) {
  controllers.delete(controller)
}

async function waitForJob(jobId: string, signal?: AbortSignal): Promise<Job | null> {
  const startedAt = Date.now()
  let last: Job | null = null
  while (Date.now() - startedAt < WAIT_LIMIT_MS) {
    if (signal?.aborted) return last
    try {
      const detail = await getJob(jobId, signal)
      last = detail.job
      if (isSettledState(detail.job.state)) return detail.job
    } catch {
      if (signal?.aborted) return last
      /* 单次读取失败不终止，继续等到终态或超时。 */
    }
    await sleep(1500)
  }
  return last
}

async function refreshAfterWrite(): Promise<void> {
  const accounts = useAccountsStore()
  const balances = useBalancesStore()
  const today = useTodayStore()
  const settings = useSettingsStore()
  await Promise.all([accounts.load(true), balances.load(true)])
  await accounts.loadStatuses(true)
  await today.load(today.date ?? todayIsoIn(settings.data?.timezone), true)
}

function foundAccount(id: string): Account | null {
  return useAccountsStore().find(id)
}

function notifyTone(tone: Tone): 'success' | 'info' | 'warning' | 'error' {
  if (tone === 'success') return 'success'
  if (tone === 'danger') return 'error'
  if (tone === 'warning') return 'warning'
  return 'info'
}

export function useAccountActions() {
  async function queryBalance(vm: AccountVM): Promise<void> {
    if (busy[vm.id]) return
    const ui = useUiStore()
    if (!vm.canQueryBalance) {
      setFeedback(vm.id, 'warning', vm.balanceReason)
      ui.notify('warning', vm.balanceReason)
      return
    }
    clearFeedback(vm.id)
    busy[vm.id] = 'balance'
    const controller = newController()
    try {
      const result = await postBalance([vm.id])
      if (result.cached.length > 0) {
        await useBalancesStore().load(true)
        setFeedback(vm.id, 'info', '使用 300 秒内的余额快照，没有新建任务')
        ui.notify('info', '使用 300 秒内的余额快照，没有新建任务')
        return
      }
      if (result.skipped.length > 0) {
        const text = describeSkipCode(result.skipped[0].code)
        setFeedback(vm.id, 'warning', text)
        ui.notify('warning', text)
        return
      }
      if (result.job_ids.length === 0) {
        setFeedback(vm.id, 'warning', '后端没有返回任务编号，本次未确认结果')
        return
      }
      ui.notify('info', '余额查询已提交，正在确认结果…')
      const job = await waitForJob(result.job_ids[0], controller.signal)
      await useBalancesStore().load(true)
      if (!job) {
        setFeedback(vm.id, 'info', '已提交，结果确认中；稍后刷新查看')
        return
      }
      if (job.state === 'SUCCESS') {
        setFeedback(vm.id, 'success', '余额已更新')
        ui.notify('success', '余额已更新')
        return
      }
      const meta = jobStateMeta(job.state)
      const reason = explainJobError(job)
      setFeedback(vm.id, meta.tone, reason ? `${meta.label}：${reason}` : meta.label)
      ui.notify(notifyTone(meta.tone), reason ?? meta.label)
    } catch (err) {
      if (controller.signal.aborted) return
      const message = describeError(err)
      setFeedback(vm.id, 'danger', message)
      ui.notify('error', message)
    } finally {
      release(controller)
      busy[vm.id] = undefined
    }
  }

  async function checkin(vm: AccountVM): Promise<void> {
    if (busy[vm.id]) return
    const ui = useUiStore()
    if (!vm.canCheckin) {
      setFeedback(vm.id, 'warning', vm.checkinReason)
      ui.notify('warning', vm.checkinReason)
      return
    }
    clearFeedback(vm.id)
    busy[vm.id] = 'checkin'
    const controller = newController()
    try {
      const result = await postCheckin([vm.id])
      if (result.skipped.length > 0) {
        const text = describeSkipCode(result.skipped[0].code)
        setFeedback(vm.id, 'warning', text)
        ui.notify('warning', text)
        return
      }
      if (result.job_ids.length === 0) {
        setFeedback(vm.id, 'warning', '后端没有返回任务编号，本次未确认结果')
        return
      }
      ui.notify('info', '签到任务已提交，正在确认结果…')
      const job = await waitForJob(result.job_ids[0], controller.signal)
      if (job) useTodayStore().upsert(job)
      if (!job) {
        setFeedback(vm.id, 'info', '已提交，结果确认中；稍后刷新查看')
        return
      }
      const meta = jobStateMeta(job.state)
      const reason = explainJobError(job)
      setFeedback(vm.id, meta.tone, reason ? `${meta.label}：${reason}` : meta.label)
      const successText =
        job.state === 'SUCCESS'
          ? `已签到：${vm.label}`
          : job.state === 'ALREADY'
            ? `${vm.label} 今天已签过`
            : null
      ui.notify(notifyTone(meta.tone), successText ?? reason ?? meta.label)
      await refreshAfterWrite()
    } catch (err) {
      if (controller.signal.aborted) return
      const message = describeError(err)
      setFeedback(vm.id, 'danger', message)
      ui.notify('error', message)
    } finally {
      release(controller)
      busy[vm.id] = undefined
    }
  }

  async function refreshToken(vm: AccountVM): Promise<void> {
    if (busy[vm.id]) return
    const ui = useUiStore()
    const accounts = useAccountsStore()
    busy[vm.id] = 'refresh'
    clearFeedback(vm.id)
    try {
      const result = await refreshAccountToken(vm.id)
      if (!result.refreshed) {
        setFeedback(vm.id, 'warning', '后端未确认续期，请稍后重试')
        ui.notify('warning', '后端未确认续期，请稍后重试')
        return
      }
      setFeedback(vm.id, 'success', '登录状态已续期')
      ui.notify('success', tokenRefreshMessage(result.expires_at))
      await accounts.loadStatuses(true)
      await accounts.load(true)
    } catch (err) {
      let message = describeAuthSessionError(err)
      if (err instanceof ApiError && (err.status === 404 || err.status === 405)) {
        message = '后端版本不支持续期接口（/accounts/{id}/token/refresh 尚未上线），请升级后端后重试'
      }
      const status = err instanceof ApiError ? err.status : 0
      setFeedback(vm.id, status === 409 ? 'warning' : 'danger', message)
      ui.notify(status === 409 ? 'warning' : 'error', message)
      if (status === 409) await accounts.loadStatuses(true)
    } finally {
      busy[vm.id] = undefined
    }
  }

  async function toggle(vm: AccountVM): Promise<void> {
    if (busy[vm.id]) return
    const ui = useUiStore()
    const accounts = useAccountsStore()
    busy[vm.id] = 'toggle'
    clearFeedback(vm.id)
    try {
      const updated = await patchAccount(vm.id, { enabled: !vm.enabled })
      accounts.replace(updated)
      ui.notify('info', updated.enabled ? '账号已启用' : '账号已停用，排队中的任务已取消')
      await refreshAfterWrite()
    } catch (err) {
      ui.notify('error', describeError(err))
      await accounts.load(true)
    } finally {
      busy[vm.id] = undefined
    }
  }

  async function rename(vm: AccountVM, label: string): Promise<boolean> {
    if (busy[vm.id]) return false
    const ui = useUiStore()
    const trimmed = label.trim()
    if (trimmed.length < 1 || trimmed.length > 40) {
      ui.notify('warning', '账号名称需为 1–40 字符')
      return false
    }
    busy[vm.id] = 'rename'
    try {
      const updated = await patchAccount(vm.id, { label: trimmed })
      useAccountsStore().replace(updated)
      ui.notify('success', '账号名称已更新')
      return true
    } catch (err) {
      ui.notify('error', describeError(err))
      return false
    } finally {
      busy[vm.id] = undefined
    }
  }

  async function revoke(vm: AccountVM): Promise<boolean> {
    if (busy[vm.id]) return false
    const ui = useUiStore()
    busy[vm.id] = 'revoke'
    try {
      await revokeAuthorization(vm.id)
      ui.notify('success', '已解除本站绑定；第三方官方登录不受影响')
      await refreshAfterWrite()
      return true
    } catch (err) {
      ui.notify('error', describeError(err))
      return false
    } finally {
      busy[vm.id] = undefined
    }
  }

  async function remove(vm: AccountVM): Promise<boolean> {
    if (busy[vm.id]) return false
    const ui = useUiStore()
    busy[vm.id] = 'delete'
    try {
      await useAccountsStore().archive(vm.id)
      ui.notify('success', '账号已删除：调度已停止、本站凭据已清理，历史记录按后端保留')
      await refreshAfterWrite()
      return true
    } catch (err) {
      ui.notify('error', describeError(err))
      return false
    } finally {
      busy[vm.id] = undefined
    }
  }

  /**
   * 批量查询/签到：只提交明确勾选的账号；本地先算跳过原因，后端再返回 skipped。
   * 202 只提示“已排队”，最终结果以任务终态为准。
   */
  async function batch(kind: 'balance' | 'checkin', vms: AccountVM[]): Promise<BatchResult> {
    const ui = useUiStore()
    const skipped: { accountId: string; reason: string }[] = []
    const ready = vms.filter((vm) => {
      const reason = kind === 'balance' ? vm.balanceReason : vm.checkinReason
      if (reason) {
        skipped.push({ accountId: vm.id, reason })
        return false
      }
      return true
    })
    if (ready.length === 0) {
      ui.notify('warning', skipped[0]?.reason ?? '没有可执行的账号')
      return { submitted: 0, skipped, settled: [] }
    }
    batchBusy.value = true
    try {
      const ids = ready.map((vm) => vm.id)
      const result =
        kind === 'balance' ? await postBalance(ids) : await postCheckin(ids)
      for (const item of result.skipped) {
        skipped.push({ accountId: item.account_id, reason: describeSkipCode(item.code) })
      }
      if (result.job_ids.length === 0) {
        ui.notify('warning', '后端没有返回任务编号，本次未确认结果')
        return { submitted: 0, skipped, settled: [] }
      }
      ui.notify('info', `已提交 ${result.job_ids.length} 个任务，正在确认结果…`)
      const jobs = await Promise.all(result.job_ids.map((id) => waitForJob(id)))
      if (kind === 'checkin') {
        const today = useTodayStore()
        for (const job of jobs) if (job) today.upsert(job)
      }
      await refreshAfterWrite()
      const settled = jobs.filter((job): job is Job => Boolean(job))
      const success = settled.filter((job) => job.state === 'SUCCESS' || job.state === 'ALREADY').length
      if (kind === 'balance') {
        ui.notify('success', `余额已更新：${settled.length} 个账号返回结果`)
      } else if (settled.length === 0) {
        ui.notify('warning', '签到结果还没确认，请稍后刷新记录')
      } else {
        const rest = settled.length - success
        ui.notify(
          'success',
          `已签到 ${success} 个账号${rest > 0 ? `，另有 ${rest} 个需要关注` : ''}`,
        )
      }
      return { submitted: result.job_ids.length, skipped, settled }
    } catch (err) {
      ui.notify('error', describeError(err))
      return { submitted: 0, skipped, settled: [] }
    } finally {
      batchBusy.value = false
    }
  }

  function abortAll() {
    for (const controller of controllers) controller.abort()
    controllers.clear()
  }

  return {
    busy,
    feedback,
    batchBusy,
    busyFor,
    feedbackFor,
    clearFeedback,
    foundAccount,
    queryBalance,
    checkin,
    refreshToken,
    toggle,
    rename,
    revoke,
    remove,
    batch,
    abortAll,
  }
}

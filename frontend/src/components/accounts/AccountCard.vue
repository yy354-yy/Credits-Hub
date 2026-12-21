<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import AccountMoreMenu from './AccountMoreMenu.vue'
import type { AccountVM } from '@/utils/accountVm'
import type { Tone } from '@/utils/status'

const props = withDefaults(
  defineProps<{
    account: AccountVM
    busyAction?: string | null
    feedback?: { tone: Tone; text: string } | null
    showProvider?: boolean
    clickable?: boolean
    highlight?: boolean
  }>(),
  {
    busyAction: null,
    feedback: null,
    showProvider: false,
    clickable: false,
    highlight: false,
  },
)

const emit = defineEmits<{
  open: [account: AccountVM]
  openJob: [jobId: string]
  provider: [account: AccountVM]
  queryBalance: [account: AccountVM]
  checkin: [account: AccountVM]
  login: [account: AccountVM]
  refresh: [account: AccountVM]
  rename: [account: AccountVM]
  schedule: [account: AccountVM]
  balances: [account: AccountVM]
  logs: [account: AccountVM]
  toggle: [account: AccountVM]
  revoke: [account: AccountVM]
  delete: [account: AccountVM]
}>()

const busy = computed(() => Boolean(props.busyAction))
/** 指标列数随平台能力变化：没有 BALANCE_READ 就不显示余额，没有签到能力就不显示签到。 */
const metricCount = computed(
  () => (props.account.showBalance ? 1 : 0) + (props.account.showCheckin ? 2 : 0),
)
const balanceText = computed(() => {
  if (props.account.balances.length === 0) return '—'
  return null
})
const scheduleHint = computed(() => {
  if (!props.account.scheduleKnown) return '调度信息未读取'
  if (!props.account.enabled) return '账号已停用，不参与自动任务'
  if (!props.account.scheduleEnabled) return '自动签到未开启'
  return props.account.nextRunAt ? '已开启调度' : '已开启，等待排期'
})
</script>

<template>
  <article
    class="acc-card"
    :class="{
      'acc-card--attention': account.attention,
      'acc-card--disabled': !account.enabled,
      'acc-card--highlight': highlight,
      'acc-card--clickable': clickable,
    }"
    :aria-busy="busy"
  >
    <header class="acc-card__head">
      <div class="acc-card__identity">
        <button
          class="acc-card__name"
          type="button"
          :disabled="!clickable"
          :title="clickable ? `打开 ${account.label} 详情` : account.label"
          @click="clickable && emit('open', account)"
        >
          {{ account.label }}
        </button>
        <p v-if="showProvider || account.identity" class="acc-card__subject" :title="account.identity ?? undefined">
          <span v-if="showProvider" class="acc-card__provider">
            <button type="button" class="link-button" @click="emit('provider', account)">
              {{ account.platformName }}
            </button>
            <span aria-hidden="true">·</span>
            {{ account.platformRegion }}
            <span v-if="account.identity" aria-hidden="true">·</span>
          </span>
          {{ account.identity }}
        </p>
      </div>
      <div class="acc-card__tags">
        <span v-if="account.statusText" class="badge badge--muted">{{ account.statusText }}</span>
        <span class="badge" :class="`badge--${account.authTone}`" :title="account.authHint ?? undefined">
          <AppIcon :name="account.authIcon" :size="12" />
          {{ account.authLabel }}
        </span>
        <AccountMoreMenu
          :account="account"
          :busy="busy"
          compact
          @rename="emit('rename', $event)"
          @schedule="emit('schedule', $event)"
          @refresh="emit('refresh', $event)"
          @balances="emit('balances', $event)"
          @logs="emit('logs', $event)"
          @toggle="emit('toggle', $event)"
          @revoke="emit('revoke', $event)"
          @delete="emit('delete', $event)"
        />
      </div>
    </header>

    <div
      class="acc-card__body"
      :class="{
        'acc-card__body--metrics-1': metricCount === 1,
        'acc-card__body--metrics-2': metricCount === 2,
      }"
    >
      <section v-if="account.showBalance" class="acc-metric acc-metric--balance">
        <p class="acc-metric__label">
          余额
          <span v-if="account.historical" class="badge badge--warning badge--mini">历史数据</span>
        </p>
        <template v-if="account.balances.length > 0">
          <p v-for="line in account.balances" :key="line.key" class="acc-metric__amount">
            <span class="acc-metric__number">{{ line.amount }}</span>
            <span class="acc-metric__unit">{{ line.unit || account.platformUnit || '单位未知' }}</span>
            <span v-if="line.stale" class="acc-metric__stale">非最新快照</span>
          </p>
        </template>
        <p v-else class="acc-metric__amount">
          <span class="acc-metric__number acc-metric__number--empty">{{ balanceText }}</span>
        </p>
        <p v-if="account.historical" class="acc-metric__note">未授权，仅显示历史余额</p>
        <p v-else-if="account.balanceStale" class="acc-metric__note">最近一次快照已过期</p>
      </section>

      <section v-if="account.showCheckin" class="acc-metric">
        <p class="acc-metric__label">今日签到</p>
        <p class="acc-metric__state" :class="`text--${account.checkinTone}`">
          <AppIcon :name="account.checkinIcon" :size="15" />
          {{ account.checkinLabel }}
        </p>
        <button
          v-if="account.checkinJobId"
          class="link-button acc-metric__link"
          type="button"
          @click="emit('openJob', account.checkinJobId)"
        >
          查看结果
        </button>
        <p v-else-if="account.checkinHint" class="acc-metric__note">{{ account.checkinHint }}</p>
      </section>

      <section v-if="account.showCheckin" class="acc-metric">
        <p class="acc-metric__label">今日领取</p>
        <p v-if="account.rewardAmount" class="acc-metric__amount">
          <span class="acc-metric__number acc-metric__number--reward">+{{ account.rewardAmount }}</span>
          <span class="acc-metric__unit">{{ account.rewardUnit ?? '' }}</span>
        </p>
        <p v-else class="acc-metric__number acc-metric__number--empty">—</p>

      </section>
    </div>

    <details class="account-timing">
      <summary><AppIcon class="timing-chevron" name="chevron-right" :size="14" />同步与到期
        <span v-if="account.authExpiry" :class="`text--${account.authExpiryTone}`">授权到期 {{ account.authExpiry }}</span>
        <span v-else-if="account.scheduleLabel && account.scheduleLabel !== '—'">{{ account.scheduleLabel }}</span>
      </summary>
      <dl class="acc-card__aux">
        <div>
          <dt>最近同步</dt>
          <dd>{{ account.lastSyncAt ?? '—' }}</dd>
        </div>
        <div>
          <dt>最早到期</dt>
          <dd>{{ account.earliestExpiry ?? '—' }}</dd>
        </div>
        <div>
          <dt>自动签到</dt>
          <dd :title="scheduleHint">{{ account.scheduleLabel }}</dd>
        </div>
        <div v-if="account.authExpiry">
          <dt>授权到期</dt>
          <dd :class="`text--${account.authExpiryTone}`">{{ account.authExpiry }}</dd>
        </div>
      </dl>
    </details>

    <p v-if="feedback" class="acc-card__feedback" :class="`text--${feedback.tone}`" role="status">
      {{ feedback.text }}
    </p>

    <footer class="acc-card__actions">
      <button
        v-if="account.showBalance"
        class="btn btn--sm"
        type="button"
        :disabled="!account.canQueryBalance || busy"
        :title="account.balanceReason || '查询该账号余额'"
        @click="emit('queryBalance', account)"
      >
        <AppIcon :name="busyAction === 'balance' ? 'spinner' : 'refresh'" :size="14" />
        {{ busyAction === 'balance' ? '查询中' : '查询余额' }}
      </button>
      <button
        v-if="account.showCheckin"
        class="btn btn--sm"
        type="button"
        :disabled="!account.canCheckin || busy"
        :title="account.checkinReason || '提交签到任务'"
        @click="emit('checkin', account)"
      >
        <AppIcon :name="busyAction === 'checkin' ? 'spinner' : 'check'" :size="14" />
        {{ busyAction === 'checkin' ? '提交中' : '签到' }}
      </button>
      <button
        class="btn btn--sm"
        :class="account.authState === 'ACTIVE' ? '' : 'btn--primary'"
        type="button"
        :disabled="!account.canAuthorize || busy"
        :title="account.authReason || '打开官方登录会话'"
        @click="emit('login', account)"
      >
        <AppIcon name="key" :size="14" />
        {{ account.authActionLabel }}
      </button>
    </footer>
  </article>
</template>

<style scoped>
.acc-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: 15px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  transition: border-color var(--motion-fast) var(--motion-ease), transform var(--motion-fast) var(--motion-ease);
}

.acc-card:hover {
  border-color: var(--border-hover);
}

.acc-card--attention {
  border-left: 2px solid var(--danger);
}

.acc-card--disabled {
  background: var(--surface-subtle);
}

.acc-card--highlight {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.acc-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.acc-card__identity {
  min-width: 0;
}

.acc-card__name {
  display: block;
  max-width: 100%;
  overflow: hidden;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text);
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.acc-card__name:not(:disabled) {
  cursor: pointer;
}

.acc-card__name:not(:disabled):hover {
  color: var(--accent);
}

.acc-card__subject {
  margin-top: 1px;
  overflow: hidden;
  color: var(--muted);
  font-size: 11px;
  line-height: 17px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.acc-card__provider {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.acc-card__tags {
  display: flex;
  flex: none;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.badge--mini {
  height: 17px;
  padding: 0 5px;
  font-size: 10px;
  gap: 2px;
}

.acc-card__body {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 0.9fr) minmax(0, 0.9fr);
  gap: 10px;
  padding: 10px 0;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}

.acc-card__body--metrics-1 {
  grid-template-columns: minmax(0, 1fr);
}

.acc-card__body--metrics-2 {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.acc-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.acc-metric__label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
}

.acc-metric__amount {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
  flex-wrap: wrap;
}

.acc-metric__number {
  color: var(--text);
  font-size: 21px;
  line-height: 28px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.acc-metric__number--reward {
  color: var(--success);
  font-size: 17px;
}

.acc-metric__number--empty {
  color: var(--muted);
}

.acc-metric__unit {
  overflow: hidden;
  color: var(--muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.acc-metric__stale {
  color: var(--warning);
  font-size: 10px;
}

.acc-metric__state {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 14px;
  line-height: 24px;
  font-weight: 600;
}

.acc-metric__link {
  align-self: flex-start;
  font-size: 11px;
}

.acc-metric__note {
  color: var(--muted);
  font-size: 10px;
  line-height: 15px;
}

.acc-card__aux {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px 12px;
  margin: 0;
}

.acc-card__aux dt {
  color: var(--muted);
  font-size: 10px;
  line-height: 15px;
}

.acc-card__aux dd {
  margin: 0;
  overflow: hidden;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 18px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.acc-card__feedback {
  padding: 7px 9px;
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  font-size: 12px;
  line-height: 18px;
  overflow-wrap: anywhere;
}

.acc-card__actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.acc-card__actions .btn {
  flex: 0 0 auto;
}

.link-button {
  display: inline;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent);
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}

.text--success {
  color: var(--success);
}

.text--warning {
  color: var(--warning);
}

.text--danger {
  color: var(--danger);
}

.text--info,
.text--accent {
  color: var(--accent);
}

.text--muted {
  color: var(--muted);
}

@media (max-width: 1100px) {
  .acc-card__aux {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .acc-card__body {
    grid-template-columns: minmax(0, 1fr);
  }

  .acc-card__aux {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .acc-card__actions .btn {
    flex: 1 1 auto;
    min-height: 40px;
  }

}

@media (prefers-reduced-motion: reduce) {
  .acc-card {
    transition: none;
  }
}
</style>

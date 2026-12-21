<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import AccountMoreMenu from './AccountMoreMenu.vue'
import type { AccountVM } from '@/utils/accountVm'
import type { ActionKind, Feedback } from '@/composables/useAccountActions'

const props = withDefaults(
  defineProps<{
    accounts: AccountVM[]
    busy?: Record<string, ActionKind | undefined>
    feedback?: Record<string, Feedback | undefined>
    selectable?: boolean
    selectedIds?: string[]
    showProvider?: boolean
    highlightId?: string | null
    loading?: boolean
    /** F2 列显隐：不传 = 全部显示；传数组时只显示数组内列。 */
    columns?: string[]
  }>(),
  {
    busy: () => ({}),
    feedback: () => ({}),
    selectable: false,
    selectedIds: () => [],
    showProvider: false,
    highlightId: null,
    loading: false,
    columns: undefined,
  },
)

const emit = defineEmits<{
  select: [id: string, checked: boolean]
  selectAll: [checked: boolean]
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

const allSelected = computed(
  () => props.accounts.length > 0 && props.accounts.every((item) => props.selectedIds.includes(item.id)),
)

/** M21 §5：整列按平台能力显示/隐藏（同页可能混有不同平台，按任一账号能力显示）。 */
const showBalance = computed(() => props.accounts.some((item) => item.showBalance))
const showCheckin = computed(() => props.accounts.some((item) => item.showCheckin))
const visible = (name: string) => !props.columns || props.columns.includes(name)
const columnCount = computed(
  () =>
    5 +
    (visible('provider') && props.showProvider ? 1 : 0) +
    (visible('balance') && showBalance.value ? 1 : 0) +
    (visible('checkin') && showCheckin.value ? 1 : 0) +
    (props.selectable ? 1 : 0),
)

function isSelected(id: string): boolean {
  return props.selectedIds.includes(id)
}

function isBusy(id: string): boolean {
  return Boolean(props.busy[id])
}

function feedbackOf(id: string): Feedback | null {
  return props.feedback[id] ?? null
}

function checked(event: Event): boolean {
  return (event.target as HTMLInputElement).checked
}
</script>

<template>
  <div class="account-table-wrap" :aria-busy="loading">
    <table class="table table--compact account-table">
      <thead>
        <tr>
          <th v-if="selectable" class="account-table__check">
            <input
              type="checkbox"
              :checked="allSelected"
              :disabled="accounts.length === 0"
              aria-label="选择本页全部账号"
              @change="emit('selectAll', checked($event))"
            />
          </th>
          <th v-if="showProvider && visible('provider')" class="account-table__provider">供应商 / 区域</th>
          <th v-if="visible('account')">账号</th>
          <th v-if="visible('auth')">认证</th>
          <th v-if="showBalance && visible('balance')" class="account-table__balance">余额 / 单位</th>
          <th v-if="showCheckin && visible('checkin')">今日签到</th>
          <th v-if="visible('schedule')">自动签到</th>
          <th v-if="visible('sync')">最近同步</th>
          <th class="account-table__actions">操作</th>
        </tr>
      </thead>
      <tbody>
        <template v-for="account in accounts" :key="account.id">
          <tr
            :id="`account-row-${account.id}`"
            :class="{
              'account-table__row--attention': account.attention,
              'account-table__row--highlight': highlightId === account.id,
              'account-table__row--disabled': !account.enabled,
            }"
          >
            <td v-if="selectable" class="account-table__check" data-label="选择">
              <input
                type="checkbox"
                :checked="isSelected(account.id)"
                :aria-label="`选择 ${account.label}`"
                @change="emit('select', account.id, checked($event))"
              />
            </td>
            <td v-if="showProvider && visible('provider')" class="account-table__provider" data-label="供应商">
              <button class="cell-link" type="button" @click="emit('provider', account)">
                {{ account.platformName }}
              </button>
              <span class="cell-sub">{{ account.platformRegion }}</span>
            </td>
            <td v-if="visible('account')" class="account-table__account" data-label="账号">
              <button class="cell-account" type="button" :title="`打开 ${account.label}`" @click="emit('open', account)">
                {{ account.label }}
              </button>
              <span v-if="account.identity" class="cell-sub" :title="account.identity">
                {{ account.identity }}
              </span>
              <span v-if="account.statusText" class="badge badge--muted badge--tiny">{{ account.statusText }}</span>
            </td>
            <td v-if="visible('auth')" data-label="认证">
              <span class="badge badge--sm" :class="`badge--${account.authTone}`" :title="account.authHint ?? undefined">
                <AppIcon :name="account.authIcon" :size="12" />
                {{ account.authLabel }}
              </span>
              <span v-if="account.authMode" class="cell-sub">{{ account.authMode }}</span>
              <span v-if="account.authExpiry" class="cell-sub" :class="`text--${account.authExpiryTone}`">
                到期 {{ account.authExpiry }}
              </span>
            </td>
            <td v-if="showBalance && visible('balance')" class="account-table__balance" data-label="余额">
              <template v-if="account.balances.length > 0">
                <span v-for="line in account.balances" :key="line.key" class="cell-balance">
                  <strong>{{ line.amount }}</strong>
                  <span class="cell-sub">{{ line.unit || account.platformUnit || '单位未知' }}</span>
                </span>
                <span v-if="account.historical" class="badge badge--warning badge--tiny">历史数据</span>
              </template>
              <span v-else class="cell-muted">—</span>
            </td>
            <td v-if="showCheckin && visible('checkin')" data-label="今日签到">
              <span class="cell-state" :class="`text--${account.checkinTone}`">
                <AppIcon :name="account.checkinIcon" :size="13" />
                {{ account.checkinLabel }}
              </span>
              <button
                v-if="account.checkinJobId"
                class="cell-link cell-sub"
                type="button"
                @click="emit('openJob', account.checkinJobId)"
              >
                查看结果
              </button>
              <span v-else-if="account.checkinHint" class="cell-sub">{{ account.checkinHint }}</span>
            </td>
            <td v-if="visible('schedule')" data-label="自动签到">
              <span :class="account.scheduleLabel === '开启' ? 'text--success' : 'cell-muted'">
                {{ account.scheduleLabel }}
              </span>
            </td>
            <td v-if="visible('sync')" data-label="最近同步">
              <span class="cell-sub">{{ account.lastSyncAt ?? '—' }}</span>
            </td>
            <td class="account-table__actions" data-label="操作">
              <div class="row-actions">
                <button
                  v-if="account.showBalance"
                  class="btn btn--sm btn--ghost"
                  type="button"
                  :disabled="!account.canQueryBalance || isBusy(account.id)"
                  :title="account.balanceReason || '查询余额'"
                  @click="emit('queryBalance', account)"
                >
                  <AppIcon :name="busy[account.id] === 'balance' ? 'spinner' : 'refresh'" :size="13" />
                  {{ busy[account.id] === 'balance' ? '查询中' : '余额' }}
                </button>
                <button
                  v-if="account.showCheckin"
                  class="btn btn--sm btn--ghost"
                  type="button"
                  :disabled="!account.canCheckin || isBusy(account.id)"
                  :title="account.checkinReason || '签到'"
                  @click="emit('checkin', account)"
                >
                  <AppIcon :name="busy[account.id] === 'checkin' ? 'spinner' : 'check'" :size="13" />
                  {{ busy[account.id] === 'checkin' ? '提交中' : '签到' }}
                </button>
                <button
                  class="btn btn--sm btn--ghost"
                  type="button"
                  :disabled="!account.canAuthorize || isBusy(account.id)"
                  :title="account.authReason || account.authActionLabel"
                  @click="emit('login', account)"
                >
                  <AppIcon name="key" :size="13" />
                  {{ account.authActionLabel }}
                </button>
                <AccountMoreMenu
                  :account="account"
                  :busy="isBusy(account.id)"
                  compact
                  @login="emit('login', $event)"
                  @query-balance="emit('queryBalance', $event)"
                  @checkin="emit('checkin', $event)"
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
            </td>
          </tr>
          <tr v-if="feedbackOf(account.id)" class="account-table__feedback-row">
            <td :colspan="columnCount">
              <p class="account-table__feedback" :class="`text--${feedbackOf(account.id)?.tone}`" role="status">
                {{ feedbackOf(account.id)?.text }}
              </p>
            </td>
          </tr>
        </template>
        <tr v-if="accounts.length === 0">
          <td :colspan="columnCount" class="account-table__empty">
            <span class="cell-muted">{{ loading ? '加载中…' : '没有符合条件的账号' }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.account-table-wrap {
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.account-table {
  min-width: 980px;
  margin: 0;
}

.account-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--surface-raised);
  white-space: nowrap;
}

.account-table td {
  vertical-align: top;
}

.account-table__check {
  width: 38px;
  text-align: center;
}

.account-table__check input {
  width: 16px;
  height: 16px;
  accent-color: var(--action);
  cursor: pointer;
}

.account-table__provider {
  min-width: 130px;
}

.account-table__account {
  min-width: 190px;
}

.account-table__balance {
  min-width: 150px;
}

.account-table__actions {
  min-width: 250px;
}

.cell-account,
.cell-link {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-weight: 600;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

.cell-account:hover,
.cell-link:hover {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.cell-link {
  color: var(--accent);
  font-weight: 500;
}

.cell-sub {
  display: block;
  margin-top: 1px;
  overflow: hidden;
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cell-muted {
  color: var(--muted);
  font-size: 12px;
}

.cell-balance {
  display: flex;
  align-items: baseline;
  gap: 5px;
}

.cell-balance strong {
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}

.cell-state {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
}

.badge--tiny {
  height: 18px;
  padding: 0 5px;
  font-size: 10px;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-wrap: nowrap;
}

.row-actions .btn {
  height: 28px;
  padding: 0 6px;
  font-size: 11px;
}

.account-table__row--attention {
  box-shadow: inset 2px 0 0 var(--danger);
}

.account-table__row--disabled {
  background: var(--surface-subtle);
}

.account-table__row--highlight {
  background: var(--accent-soft);
}

/* F2 数据表范式：表头 12px 大写字距、行高 44px、hover 行底色。 */
.account-table thead th {
  height: 38px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
  line-height: 16px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.account-table tbody tr:not(.account-table__feedback-row) {
  height: 44px;
  transition: background-color 120ms ease-out;
}

.account-table tbody tr:not(.account-table__feedback-row):hover {
  background: var(--surface-hover);
}

.account-table td {
  padding-top: 6px;
  padding-bottom: 6px;
}


.account-table__feedback-row td {
  padding-top: 0;
  border-top: 0;
}

.account-table__feedback {
  margin: 0 0 6px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  font-size: 12px;
  line-height: 18px;
  overflow-wrap: anywhere;
}

.account-table__empty {
  padding: 24px;
  text-align: center;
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

/* M21g：窄屏不再横向滚动整张表，每行折叠成一张带字段名的卡片。 */
@media (max-width: 900px) {
  .account-table-wrap {
    overflow-x: visible;
    border: 0;
    background: transparent;
  }

  .account-table {
    display: block;
    min-width: 0;
  }

  .account-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .account-table tbody {
    display: block;
  }

  .account-table tbody tr:not(.account-table__feedback-row) {
    height: auto;
  }

  .account-table tr {
    display: block;
    margin-bottom: 10px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
  }

  .account-table td {
    display: grid;
    width: auto;
    min-width: 0;
    text-align: left;
    grid-template-columns: 82px minmax(0, 1fr);
    column-gap: 8px;
    row-gap: 2px;
    align-items: start;
    padding: 5px 0;
    border: 0;
    vertical-align: top;
  }

  .account-table td::before {
    content: attr(data-label);
    grid-column: 1;
    grid-row: 1;
    padding-top: 1px;
    color: var(--muted);
    font-size: 12px;
    line-height: 20px;
  }

  .account-table td > * {
    grid-column: 2;
    min-width: 0;
  }

  .account-table td .badge { justify-self: start; }

  .account-table__check {
    grid-template-columns: 82px auto;
  }

  .account-table__check input {
    justify-self: start;
  }

  .account-table__feedback-row td,
  .account-table__empty {
    display: block;
    padding: 0;
  }

  .account-table__feedback-row td::before {
    display: none;
  }

  .account-table__feedback-row {
    margin-top: -6px;
    border: 0;
    background: transparent;
  }

  .account-table__row--attention {
    box-shadow: inset 3px 0 0 var(--danger);
  }

  .row-actions {
    flex-wrap: wrap;
    gap: 4px;
  }
}
</style>

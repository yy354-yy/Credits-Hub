<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import type { GatewayKeyAccount } from '@/api/types'
import {
  accountStatusHint,
  groupGatewayAccounts,
  invalidSelectedAccountIds,
} from '@/utils/gatewayKeyAccounts'

const props = withDefaults(
  defineProps<{
    accounts: GatewayKeyAccount[]
    channels: string[]
    selectedIds: string[]
    loading?: boolean
    error?: string | null
  }>(),
  { loading: false, error: null },
)

const emit = defineEmits<{
  (event: 'update:selectedIds', value: string[]): void
  (event: 'retry'): void
}>()

const selectedSet = computed(() => new Set(props.selectedIds))
const invalidIds = computed(() => {
  if (props.loading || props.error) return []
  return invalidSelectedAccountIds(props.selectedIds, props.accounts)
})
const groups = computed(() => groupGatewayAccounts(props.accounts, props.channels))
const hasAccounts = computed(() => props.accounts.length > 0)

function toggleAccount(id: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  const next = new Set(props.selectedIds)
  if (checked) next.add(id)
  else next.delete(id)
  emit('update:selectedIds', [...next])
}

function selectAll() {
  emit('update:selectedIds', props.accounts.map((account) => account.id))
}

function clearAll() {
  emit('update:selectedIds', [])
}

function removeInvalid(id: string) {
  emit(
    'update:selectedIds',
    props.selectedIds.filter((value) => value !== id),
  )
}
</script>

<template>
  <div class="field account-picker">
    <div class="account-picker__head">
      <span class="field-label">允许消费的账号</span>
      <div class="account-picker__actions">
        <span class="small muted">
          {{ selectedIds.length === 0 ? '当前：全部账号' : `已选 ${selectedIds.length} 个账号` }}
        </span>
        <button
          class="btn btn--sm btn--ghost"
          type="button"
          :disabled="loading || !hasAccounts"
          @click="selectAll"
        >
          全选
        </button>
        <button
          class="btn btn--sm btn--ghost"
          type="button"
          :disabled="loading || selectedIds.length === 0"
          @click="clearAll"
        >
          清空
        </button>
      </div>
    </div>
    <span class="field-hint">
      不选任何账号（或点「清空」）表示「全部账号」；只勾选部分账号时，这把 Key 只能消费所选账号。
    </span>

    <div v-if="!channels.length" class="account-picker__empty small muted">
      先选择通道，再指定该通道下允许消费的账号。
    </div>
    <div v-else-if="loading" class="account-picker__empty small muted">
      <AppIcon name="spinner" :size="14" class="spin" />
      正在加载可选账号…
    </div>
    <div v-else-if="error" class="alert alert--warning account-picker__error" role="alert">
      <AppIcon name="alert-triangle" :size="16" />
      <div class="alert__body">可选账号加载失败：{{ error }}</div>
      <button class="btn btn--sm" type="button" @click="emit('retry')">重试</button>
    </div>
    <template v-else>
      <div v-if="invalidIds.length > 0" class="alert alert--warning account-picker__invalid" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <div class="alert__body">
          <div>以下已选账号已失效或不在所选渠道下，请移除后再保存：</div>
          <div class="account-picker__invalid-list">
            <button
              v-for="id in invalidIds"
              :key="id"
              class="btn btn--sm btn--ghost account-picker__invalid-chip mono"
              type="button"
              :title="`移除已选账号 ${id}`"
              @click="removeInvalid(id)"
            >
              {{ id }}
              <AppIcon name="x" :size="12" />
            </button>
          </div>
        </div>
      </div>

      <p v-if="!hasAccounts" class="field-hint account-picker__empty">
        所选渠道下暂无可选账号；保持「全部账号」即可不限制。
      </p>
      <div v-else class="account-groups">
        <fieldset v-for="group in groups" :key="group.channel" class="account-group">
          <legend class="account-group__title">{{ group.label }}</legend>
          <p v-if="group.platforms.length === 0" class="small muted account-group__empty">
            该渠道下暂无可选账号
          </p>
          <div v-for="platform in group.platforms" :key="platform.platformId" class="account-platform">
            <div class="account-platform__title small muted">
              {{ platform.platformId || '未知供应商' }}
            </div>
            <label v-for="account in platform.accounts" :key="account.id" class="account-pick">
              <input
                type="checkbox"
                :checked="selectedSet.has(account.id)"
                @change="toggleAccount(account.id, $event)"
              />
              <span class="account-pick__label">{{ account.label || account.id }}</span>
              <span v-if="account.shared" class="account-pick__flag">共享</span>
              <span
                v-if="accountStatusHint(account)"
                class="account-pick__flag account-pick__flag--warn"
              >
                {{ accountStatusHint(account) }}
              </span>
              <span class="account-pick__id mono small muted">{{ account.id }}</span>
            </label>
          </div>
        </fieldset>
      </div>
    </template>
  </div>
</template>

<style scoped>
.account-picker__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.account-picker__actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.account-picker__empty {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  padding: 10px 12px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
}

.account-picker__error,
.account-picker__invalid {
  align-items: flex-start;
  margin: 0;
}

.account-picker__invalid-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}

.account-picker__invalid-chip {
  height: auto;
  min-height: 26px;
  padding: 2px 8px;
  border: 1px dashed var(--border);
}

.account-groups {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 260px;
  overflow: auto;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
}

.account-group {
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}

.account-group__title {
  padding: 0;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}

.account-group__empty {
  margin: 0 0 4px;
}

.account-platform + .account-platform {
  margin-top: 6px;
}

.account-platform__title {
  margin-bottom: 4px;
  font-size: 11px;
  letter-spacing: 0.02em;
}

.account-pick {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
  font-size: 13px;
  min-width: 0;
}

.account-pick__label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-pick__flag {
  flex: none;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  font-size: 10.5px;
  color: var(--muted);
}

.account-pick__flag--warn {
  border-color: var(--warning, #d97706);
  color: var(--warning, #d97706);
}

.account-pick__id {
  margin-left: auto;
  flex: none;
  max-width: 45%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

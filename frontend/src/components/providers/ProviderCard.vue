<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { regionLabel, type ProviderCardVM } from '@/utils/statusMap'
import { formatRelative, unitLabel } from '@/utils/format'

const props = withDefaults(
  defineProps<{
    provider: ProviderCardVM
    statsReady?: boolean
  }>(),
  { statsReady: true },
)

const toneClass = computed(() => `badge--${props.provider.primaryState.tone}`)

const checkinText = computed(() => {
  if (props.provider.availability !== 'AVAILABLE') return '—'
  if (!props.provider.checkinSupported) return '仅查询'
  if (props.provider.accountCount === 0) return '尚无账号'
  if (!props.statsReady) return '—'
  return `${props.provider.signedToday} / ${props.provider.accountCount}`
})

const providerNotes: Record<string, string> = {
  trae_cn: '月登录 500 · 限时签到 50/天',
  workbuddy_intl: '国际站免费档 · 每日签到 25 积分',
  workbuddy_cn: '国内体验版 · 每月 500 积分',
  qoder_cn: '签到限 Pro 试用及个人订阅',
  qoder_intl: '体验版 · 基础模型限量免费',
  minimax_cn: '设备码授权 · 领取以实际活动为准',
  minimax_intl: '绑定待验证 · 免费签到未确认',
  openrouter: '免费模型 · 基础限额 50 次/天',
  codearts_doer: '体验版每日签到 50 · 至 2026-12-31',
  qwen_office: '新用户限时赠 300 · 有效期 3 个月',
  gemini: '部分 API 模型有免费用量',
  xfyun: '官网可申请免费额度',
  cline: '可在模型列表搜索 free',
  deepseek: 'API Key · 查询含赠金的余额',
}
const authText = computed(() => {
  if (providerNotes[props.provider.id]) return providerNotes[props.provider.id]
  if (props.provider.authModes.length > 0) return `授权 ${props.provider.authModes.join(' / ')}`
  if (props.provider.accountCount === 0) return '尚未绑定账号'
  return '授权方式 —'
})
</script>

<template>
  <RouterLink
    class="provider-card"
    :to="{ name: 'provider-detail', params: { providerId: provider.id } }"
    :aria-label="`${provider.name}，${provider.primaryState.label}，今日已签 ${checkinText}，查看详情`"
  >
    <div class="provider-card__head">
      <span class="provider-card__mark" aria-hidden="true">{{ provider.initial }}</span>
      <div class="provider-card__names">
        <h3 class="provider-card__name" :title="provider.name">{{ provider.name }}</h3>
        <p class="provider-card__sub">{{ regionLabel(provider.region) }}<span v-if="provider.unit"> · {{ unitLabel(provider.unit) }}</span></p>
      </div>
      <span class="badge" :class="toneClass">
        <AppIcon :name="provider.primaryState.icon" :size="12" />
        {{ provider.primaryState.label }}
      </span>
    </div>

    <dl class="provider-card__meta">
      <div>
        <dt>账号</dt>
        <dd>{{ provider.accountCount }}</dd>
      </div>
      <div>
        <dt>今日已签</dt>
        <dd>{{ checkinText }}</dd>
      </div>
      <div>
        <dt>最近同步</dt>
        <dd>{{ provider.lastSyncAt ? formatRelative(provider.lastSyncAt) : '—' }}</dd>
      </div>
    </dl>

    <span v-if="providerNotes[provider.id] || provider.authModes.length || !provider.accountCount" class="provider-card__auth" :title="authText">{{ authText }}</span>
    <div class="provider-card__foot">
      <div class="provider-card__badges">
        <span
          v-if="provider.availability === 'AVAILABLE' && !provider.checkinSupported"
          class="badge badge--muted"
        >
          <AppIcon name="eye" :size="12" />
          仅查询
        </span>
        <div class="provider-card__caps" aria-label="能力标签">
          <span v-if="provider.checkinSupported" class="cap">{{ provider.checkinClaimSupported ? '签到' : '签到查询' }}</span>
          <span v-if="provider.checkinClaimSupported" class="cap">领取</span>
          <span v-if="provider.balanceSupported" class="cap">余额</span>
          <span v-if="provider.forwardable" class="cap cap--forwardable">可转发</span>
          <span v-if="provider.manualOnly" class="cap cap--muted">仅人工</span>
          <span v-if="!provider.checkinSupported && !provider.balanceSupported && !provider.manualOnly" class="cap cap--muted">
            待接入
          </span>
        </div>
      </div>
      <span class="provider-card__go">查看平台 <AppIcon name="arrow-right" :size="13" /></span>
    </div>
  </RouterLink>
</template>

<style scoped>
.provider-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text);
  text-decoration: none;
  box-shadow: var(--shadow-card);
  transition:
    border-color var(--motion) var(--motion-ease),
    background-color var(--motion) var(--motion-ease),
    transform var(--motion) var(--motion-ease);
}

.provider-card:hover {
  border-color: var(--border-hover);
  background: var(--surface-raised);
  transform: translateY(-1px);
  text-decoration: none;
}

.provider-card:active {
  transform: translateY(0);
}

.provider-card__head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.provider-card__mark {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  flex: none;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  color: var(--accent);
  font-size: 14px;
  font-weight: 650;
  line-height: 1;
}

.provider-card__names {
  min-width: 0;
  flex: 1;
}

.provider-card__name {
  overflow: hidden;
  color: var(--text);
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.provider-card__sub {
  overflow: hidden;
  color: var(--muted);
  font-size: 12px;
  line-height: 18px;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.provider-card__badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 22px;
}

.provider-card__meta {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
  padding: 10px 0 0;
  border-top: 1px solid var(--border);
}

.provider-card__caps {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.provider-card__caps .cap {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 7px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-raised);
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 20px;
}

.provider-card__caps .cap--muted {
  color: var(--muted);
  background: transparent;
}

.provider-card__caps .cap--forwardable {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.provider-card__meta div {
  min-width: 0;
}

.provider-card__meta dt {
  color: var(--muted);
  font-size: 11px;
  line-height: 16px;
}

.provider-card__meta dd {
  margin: 1px 0 0;
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 20px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.provider-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  color: var(--muted);
  font-size: 12px;
}

.provider-card__auth {
  color: var(--muted);
  font-size: 12px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.provider-card__go {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  color: var(--accent);
}

@media (prefers-reduced-motion: reduce) {
  .provider-card {
    transition: none;
  }

  .provider-card:hover {
    transform: none;
  }
}
</style>

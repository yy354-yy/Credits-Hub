<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'
import StatusBadge from './StatusBadge.vue'
import EmptyState from './EmptyState.vue'
import { usePlatformsStore } from '@/stores/platforms'
import { formatDateTime, formatDuration } from '@/utils/format'
import { explainJobError, operationLabel, sourceLabel } from '@/utils/status'
import type { Job } from '@/api/types'

const props = withDefaults(
  defineProps<{
    jobs: Job[]
    loading?: boolean
    compact?: boolean
    emptyTitle?: string
    emptyText?: string
  }>(),
  {
    loading: false,
    compact: false,
    emptyTitle: '暂无执行记录',
    emptyText: '签到或查余额后会在这里显示，结果以任务终态为准。',
  },
)

const emit = defineEmits<{ select: [job: Job] }>()

const platforms = usePlatformsStore()

function platformName(platformId: string): string {
  return platforms.byId.get(platformId)?.display_name ?? platformId
}

const rows = computed(() => props.jobs)

function onKey(event: KeyboardEvent, job: Job) {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    emit('select', job)
  }
}
</script>

<template>
  <div class="run-list">
    <div v-if="loading" class="run-list__loading" role="status" aria-label="正在加载运行记录">
      <div v-for="row in 5" :key="row" class="skeleton skeleton--row"></div>
    </div>

    <EmptyState v-else-if="rows.length === 0" icon="runs" :title="emptyTitle" :text="emptyText" />

    <template v-else>
      <div class="run-list__head" aria-hidden="true">
        <span>时间</span>
        <span>账号 / 平台</span>
        <span>操作</span>
        <span>状态</span>
      </div>
      <ul class="run-list__rows">
        <li
          v-for="job in rows"
          :key="job.id"
          class="run-row"
          role="button"
          tabindex="0"
          :aria-label="`查看任务：${job.account_label} ${operationLabel(job.operation)}`"
          @click="emit('select', job)"
          @keydown="onKey($event, job)"
        >
          <span class="run-row__time small">{{ formatDateTime(job.created_at) }}</span>
          <span class="run-row__who">
            <span class="run-row__account" :title="job.account_label">{{ job.account_label }}</span>
            <span class="run-row__platform small muted" :title="platformName(job.platform_id)">{{ platformName(job.platform_id) }}</span>
          </span>
          <span class="run-row__op small">
            <span>{{ operationLabel(job.operation) }}</span>
            <span v-if="!compact" class="muted"> · {{ sourceLabel(job.source) }}</span>
          </span>
          <span class="run-row__state">
            <StatusBadge :value="job.state" size="sm" />
          </span>
          <span v-if="!compact" class="run-row__reason small muted">
            {{ explainJobError(job) ?? (job.result?.reward ? `奖励 ${job.result.reward.amount} ${job.result.reward.unit}` : '—') }}
          </span>
          <span v-if="!compact" class="run-row__meta small muted">
            {{ formatDuration(job.created_at, job.completed_at) }} · 尝试 {{ job.attempts }} 次
          </span>
          <AppIcon class="run-row__chevron" name="chevron-right" :size="14" />
        </li>
      </ul>
      <p class="run-list__hint small muted">
        <AppIcon name="chevron-right" :size="12" />
        点任意一行查看阶段时间线；详细字段在“详情”里展开
      </p>
    </template>
  </div>
</template>

<style scoped>
.run-list__loading {
  display: flex;
  flex-direction: column;
}

.run-list__head {
  display: grid;
  grid-template-columns: 150px minmax(0, 1.4fr) 110px 120px minmax(0, 1.6fr) 150px 16px;
  gap: 12px;
  padding: 0 12px 8px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  border-bottom: 1px solid var(--border);
}

.run-list__rows {
  display: flex;
  flex-direction: column;
}

.run-row {
  display: grid;
  grid-template-columns: 150px minmax(0, 1.4fr) 110px 120px minmax(0, 1.6fr) 150px 16px;
  gap: 12px;
  align-items: center;
  min-height: 44px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  transition: background-color 120ms ease;
}

.run-row:last-child {
  border-bottom: 0;
}

.run-row:hover,
.run-row:focus-visible {
  background: var(--surface-raised);
}

.run-row__who {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.run-row__account {
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.run-row__platform {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.run-row__op {
  white-space: nowrap;
}

.run-row__reason {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.run-row__meta {
  white-space: nowrap;
}

.run-row__chevron {
  color: var(--muted);
}

.run-list__hint {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 10px;
  font-size: 11px;
}

@media (max-width: 1100px) {
  .run-list__head {
    display: none;
  }

  .run-row {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'who state'
      'time op'
      'reason reason'
      'meta chevron';
    gap: 4px 10px;
    min-height: 0;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    margin-bottom: 8px;
  }

  .run-row__who {
    grid-area: who;
  }

  .run-row__state {
    grid-area: state;
    justify-self: end;
  }

  .run-row__time {
    grid-area: time;
  }

  .run-row__op {
    grid-area: op;
    justify-self: end;
  }

  .run-row__reason {
    grid-area: reason;
    white-space: normal;
  }

  .run-row__meta {
    grid-area: meta;
  }

  .run-row__chevron {
    grid-area: chevron;
    justify-self: end;
  }
}
</style>

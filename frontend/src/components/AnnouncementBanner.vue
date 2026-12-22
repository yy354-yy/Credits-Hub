<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { useAnnouncementsStore } from '@/stores/announcements'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/format'
import type { Announcement, AnnouncementLevel } from '@/api/types'

const DISMISS_KEY = 'hub.announcements.dismissed'

const store = useAnnouncementsStore()
const ui = useUiStore()
const dismissed = ref<string[]>(readDismissed())

function readDismissed(): string[] {
  try {
    const raw = localStorage.getItem(DISMISS_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.map(String) : []
  } catch {
    return []
  }
}

function dismiss(id: string) {
  if (!dismissed.value.includes(id)) {
    dismissed.value = [...dismissed.value, id]
    try {
      localStorage.setItem(DISMISS_KEY, JSON.stringify(dismissed.value))
    } catch {
      // 存不下也不影响本次关闭
    }
  }
}

const visible = computed(() => store.active.filter((item) => !dismissed.value.includes(String(item.id))))

const LEVEL_META: Record<AnnouncementLevel, { label: string; tone: string; icon: string }> = {
  info: { label: '公告', tone: 'info', icon: 'info' },
  warning: { label: '重要', tone: 'warning', icon: 'alert-triangle' },
  critical: { label: '紧急', tone: 'danger', icon: 'alert-triangle' },
}

function meta(level: AnnouncementLevel) {
  return LEVEL_META[level] ?? LEVEL_META.info
}

function metaText(item: Announcement): string {
  const parts: string[] = []
  if (item.published_at) parts.push(`发布于 ${formatDateTime(item.published_at)}`)
  if (item.expires_at) parts.push(`有效至 ${formatDateTime(item.expires_at)}`)
  return parts.join(' · ')
}

onMounted(() => {
  void store.loadActive(true)
})

watch(
  () => ui.refreshTick,
  () => void store.loadActive(true),
)
</script>

<template>
  <div v-if="visible.length" class="announcement-banners" aria-label="系统公告">
    <article
      v-for="item in visible"
      :key="item.id"
      class="announcement-banner"
      :class="`announcement-banner--${meta(item.level).tone}`"
      role="status"
    >
      <span class="announcement-banner__icon" aria-hidden="true">
        <AppIcon :name="meta(item.level).icon" :size="16" />
      </span>
      <div class="announcement-banner__body">
        <div class="announcement-banner__head">
          <span class="badge" :class="`badge--${meta(item.level).tone}`">{{ meta(item.level).label }}</span>
          <strong class="announcement-banner__title">{{ item.title }}</strong>
          <span v-if="item.pinned" class="badge badge--accent">置顶</span>
        </div>
        <p class="announcement-banner__text">{{ item.body }}</p>
        <p v-if="metaText(item)" class="announcement-banner__meta small muted">{{ metaText(item) }}</p>
      </div>
      <button
        class="btn btn--icon btn--ghost announcement-banner__close"
        type="button"
        :aria-label="`关闭公告：${item.title}`"
        title="关闭公告"
        @click="dismiss(String(item.id))"
      >
        <AppIcon name="x" :size="15" />
      </button>
    </article>
  </div>
</template>

<style scoped>
.announcement-banners {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 14px;
}

.announcement-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-left-width: 3px;
  border-radius: var(--radius-md);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.announcement-banner--info {
  border-left-color: var(--info);
}

.announcement-banner--warning {
  border-left-color: var(--warning);
  background: color-mix(in srgb, var(--warning) 7%, var(--surface));
}

.announcement-banner--danger {
  border-left-color: var(--danger);
  background: color-mix(in srgb, var(--danger) 7%, var(--surface));
}

.announcement-banner__icon {
  display: inline-flex;
  margin-top: 2px;
  color: var(--muted);
}

.announcement-banner--info .announcement-banner__icon {
  color: var(--accent);
}

.announcement-banner--warning .announcement-banner__icon {
  color: var(--warning);
}

.announcement-banner--danger .announcement-banner__icon {
  color: var(--danger);
}

.announcement-banner__body {
  flex: 1 1 auto;
  min-width: 0;
}

.announcement-banner__head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.announcement-banner__title {
  color: var(--text);
  font-size: 13.5px;
  font-weight: 650;
  line-height: 20px;
}

.announcement-banner__text {
  margin: 4px 0 0;
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 21px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.announcement-banner__meta {
  margin: 4px 0 0;
}

.announcement-banner__close {
  flex: none;
  margin: -2px -4px 0 0;
}
</style>

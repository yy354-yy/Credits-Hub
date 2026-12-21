<script setup lang="ts">
/**
 * F2 总览主图表：纯 SVG 柱状图 + 网格 + 悬停读数，无图表库。
 * 数据由页面聚合后传入；组件只负责比例尺、坐标与交互。
 */
import { computed, ref } from 'vue'
import { formatAmount } from '@/utils/format'

const props = withDefaults(
  defineProps<{
    points: { date: string; value: number }[]
    unit?: string
    height?: number
    /** 数值单位后缀，例如积分；只用于读数。 */
    valueSuffix?: string
  }>(),
  { unit: '', height: 260, valueSuffix: '' },
)

const WIDTH = 720
const PAD = { top: 16, right: 14, bottom: 26, left: 46 }

const hover = ref<number | null>(null)
const activeIndex = computed(() => hover.value ?? props.points.length - 1)

const chart = computed(() => {
  const points = props.points
  if (points.length === 0) return null
  const values = points.map((point) => point.value)
  const rawMax = Math.max(...values, 0)
  const rawMin = Math.min(...values, 0)
  const span = rawMax - rawMin || Math.abs(rawMax) || 1
  const max = rawMax + span * 0.12
  const min = rawMin < 0 ? rawMin - span * 0.12 : 0
  const innerW = WIDTH - PAD.left - PAD.right
  const innerH = props.height - PAD.top - PAD.bottom
  const step = innerW / points.length
  const x = (index: number) => PAD.left + step * (index + 0.5)
  const y = (value: number) => PAD.top + innerH - ((value - min) / (max - min || 1)) * innerH
  const coords = points.map((point, index) => ({ x: x(index), y: y(point.value) }))
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({
    y: PAD.top + innerH * ratio,
    value: max - (max - min) * ratio,
  }))
  const active = coords[activeIndex.value] ?? coords[coords.length - 1]
  const activePoint = points[activeIndex.value] ?? points[points.length - 1]
  const labelEvery = Math.max(1, Math.ceil(points.length / 7))
  const xLabels = points
    .map((point, index) => ({ index, date: point.date }))
    .filter((item) => (points.length - 1 - item.index) % labelEvery === 0)
  const tooltipLeft = Math.min(Math.max((active.x / WIDTH) * 100, 12), 88)
  return { coords, baseline: y(0), barWidth: Math.min(32, step * .58), peak: Math.max(...values), ticks, active, activePoint, min, max, xLabels, innerH, tooltipLeft }
})

function onMove(event: MouseEvent) {
  const target = event.currentTarget as SVGElement
  const rect = target.getBoundingClientRect()
  if (rect.width === 0 || props.points.length === 0) return
  const ratio = (event.clientX - rect.left) / rect.width
  const index = Math.floor((ratio * WIDTH - PAD.left) / (WIDTH - PAD.left - PAD.right) * props.points.length)
  hover.value = Math.min(Math.max(index, 0), props.points.length - 1)
}

function shortDate(date: string): string {
  return date.length >= 10 ? date.slice(5) : date
}
</script>

<template>
  <div class="trend">
    <svg
      class="trend__svg"
      :viewBox="`0 0 ${WIDTH} ${height}`"
      role="img"
      :aria-label="`额度趋势，共 ${points.length} 天，最高 ${formatAmount(String(chart?.peak ?? 0))} ${valueSuffix}`"
      @mousemove="onMove"
      @mouseleave="hover = null"
    >
      <g v-if="chart" class="trend__grid">
        <g v-for="tick in chart.ticks" :key="tick.y">
          <line :x1="PAD.left" :x2="WIDTH - PAD.right" :y1="tick.y" :y2="tick.y" />
          <text :x="PAD.left - 8" :y="tick.y + 3.5" text-anchor="end">{{ formatAmount(String(Math.round(tick.value))) }}</text>
        </g>
      </g>

      <template v-if="chart">
        <rect
          v-for="(point, index) in chart.coords"
          :key="index"
          :x="point.x - chart.barWidth / 2"
          :y="Math.min(point.y, chart.baseline)"
          :width="chart.barWidth"
          :height="Math.abs(point.y - chart.baseline)"
          :rx="chart.barWidth / 2"
          fill="var(--primary)"
          :opacity="index === activeIndex ? 1 : 0.28"
        />
        <g class="trend__x-labels">
          <text
            v-for="item in chart.xLabels"
            :key="item.index"
            :x="chart.coords[item.index].x"
            :y="height - 8"
            text-anchor="middle"
          >
            {{ shortDate(item.date) }}
          </text>
        </g>
      </template>
    </svg>

    <div
      v-if="chart && hover !== null"
      class="trend__tip"
      :style="{ left: `${chart.tooltipLeft}%` }"
      role="status"
      aria-live="polite"
    >
      <span class="trend__tip-date">{{ chart.activePoint.date }}</span>
      <span class="trend__tip-value">
        <strong>{{ formatAmount(String(chart.activePoint.value)) }}</strong>
        <span v-if="unit" class="unit">{{ unit }}</span>
      </span>
    </div>
  </div>
</template>

<style scoped>
.trend {
  position: relative;
  width: 100%;
  min-width: 0;
}

.trend__svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.trend__grid line {
  stroke: var(--border);
  stroke-width: 1;
  stroke-dasharray: 3 4;
}

.trend__grid text,
.trend__x-labels text {
  fill: var(--muted);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
}

.trend__tip {
  position: absolute;
  top: 2px;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 6px 9px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  box-shadow: var(--shadow-card);
  pointer-events: none;
  white-space: nowrap;
}

.trend__tip-date {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 14px;
}

.trend__tip-value {
  display: flex;
  align-items: baseline;
  gap: 4px;
  font-size: 13px;
  line-height: 18px;
}

.trend__tip-value strong {
  font-variant-numeric: tabular-nums;
}

.trend__tip-value .unit {
  font-size: 10.5px;
}
</style>

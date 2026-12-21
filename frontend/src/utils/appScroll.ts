import { shallowRef } from 'vue'

/** AppShell 的唯一滚动容器；页面需要恢复滚动位置时通过它读写。 */
export const appScrollEl = shallowRef<HTMLElement | null>(null)

export function scrollAppTo(top: number): void {
  const el = appScrollEl.value
  if (el) el.scrollTop = Math.max(0, top)
}

export function appScrollTop(): number {
  return appScrollEl.value?.scrollTop ?? 0
}

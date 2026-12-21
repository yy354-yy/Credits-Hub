/**
 * 弹层键盘可达（M21g）：抽屉/弹窗打开时把 Tab 焦点留在内部，关闭后由调用方归还触发按钮。
 * 只依赖标准 DOM，不引入运行时依赖。
 */
export const FOCUSABLE_SELECTOR = [
  'a[href]',
  'area[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'iframe',
  '[contenteditable="true"]',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

function isVisible(element: HTMLElement): boolean {
  if (element.getAttribute('aria-hidden') === 'true') return false
  if (element.hasAttribute('inert')) return false
  if (element.hidden) return false
  const style = typeof getComputedStyle === 'function' ? getComputedStyle(element) : null
  if (style && (style.display === 'none' || style.visibility === 'hidden')) return false
  return true
}

export function focusableElements(container: HTMLElement | null): HTMLElement[] {
  if (!container) return []
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(isVisible)
}

/**
 * 处理 Tab / Shift+Tab：在首尾之间循环。返回 true 表示已接管这次按键。
 * 没有可聚焦元素时不拦截，交给浏览器保持对话框容器焦点。
 */
export function trapTabKey(
  event: KeyboardEvent,
  container: HTMLElement | null,
  activeElement?: HTMLElement | null,
): boolean {
  if (event.key !== 'Tab' || event.altKey || event.ctrlKey || event.metaKey) return false
  const list = focusableElements(container)
  if (list.length === 0) return false
  const active =
    activeElement !== undefined
      ? activeElement
      : typeof document !== 'undefined'
        ? (document.activeElement as HTMLElement | null)
        : null
  const first = list[0]
  const last = list[list.length - 1]
  if (event.shiftKey && (active === first || active === container)) {
    event.preventDefault()
    last.focus()
    return true
  }
  if (!event.shiftKey && active === last) {
    event.preventDefault()
    first.focus()
    return true
  }
  return false
}

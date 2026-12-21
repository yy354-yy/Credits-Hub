import { describe, expect, it } from 'vitest'
import { focusableElements, trapTabKey } from '../src/utils/focusTrap'

interface FakeEl {
  label: string
  hidden: boolean
  focused: boolean
  focus: () => void
  getAttribute: (name: string) => string | null
  hasAttribute: () => boolean
}

function element(label: string, hidden = false): FakeEl {
  return {
    label,
    hidden,
    focused: false,
    focus() {
      this.focused = true
    },
    getAttribute() {
      return null
    },
    hasAttribute() {
      return false
    },
  }
}

function containerOf(items: FakeEl[]): HTMLElement {
  return { querySelectorAll: () => items } as unknown as HTMLElement
}

function tabEvent(shiftKey = false, key = 'Tab'): KeyboardEvent & { prevented: boolean } {
  const event = {
    key,
    shiftKey,
    altKey: false,
    ctrlKey: false,
    metaKey: false,
    prevented: false,
    preventDefault() {
      event.prevented = true
    },
  }
  return event as unknown as KeyboardEvent & { prevented: boolean }
}

describe('弹层焦点陷阱', () => {
  it('Tab 在最后一个元素上回到第一个', () => {
    const first = element('first')
    const last = element('last')
    const event = tabEvent()
    const handled = trapTabKey(event, containerOf([first, last]), last as unknown as HTMLElement)
    expect(handled).toBe(true)
    expect((event as unknown as { prevented: boolean }).prevented).toBe(true)
    expect(first.focused).toBe(true)
    expect(last.focused).toBe(false)
  })

  it('Shift+Tab 在第一个元素上跳到最后，容器本身也能进入循环', () => {
    const first = element('first')
    const last = element('last')
    const container = containerOf([first, last])
    expect(trapTabKey(tabEvent(true), container, first as unknown as HTMLElement)).toBe(true)
    expect(last.focused).toBe(true)

    const again = element('last-2')
    const first2 = element('first-2')
    const secondContainer = containerOf([first2, again])
    expect(trapTabKey(tabEvent(true), secondContainer, secondContainer)).toBe(true)
    expect(again.focused).toBe(true)
  })

  it('中间元素不拦截，Ctrl+Tab 与无焦点元素时交还浏览器', () => {
    const first = element('first')
    const middle = element('middle')
    const last = element('last')
    expect(trapTabKey(tabEvent(), containerOf([first, middle, last]), middle as unknown as HTMLElement)).toBe(false)
    expect(trapTabKey(tabEvent(false, 'Tab'), containerOf([]), first as unknown as HTMLElement)).toBe(false)
    const ctrl = tabEvent()
    ;(ctrl as unknown as { ctrlKey: boolean }).ctrlKey = true
    expect(trapTabKey(ctrl, containerOf([first, last]), last as unknown as HTMLElement)).toBe(false)
  })

  it('隐藏元素不进入 Tab 顺序', () => {
    const visible = element('visible')
    const hidden = element('hidden', true)
    expect(focusableElements(containerOf([visible, hidden]))).toEqual([visible])
  })
})

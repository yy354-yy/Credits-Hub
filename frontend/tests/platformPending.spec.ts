import { createPinia, setActivePinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import { usePlatformsStore } from '@/stores/platforms'
import { canLoginPlatform } from '@/utils/loginMethods'
import { providerAvailability } from '@/utils/statusMap'

vi.mock('@/api/endpoints', () => ({
  getPlatforms: async () => ({ items: ['minimax_cn', 'minimax_intl'].map(platform_id => ({
    platform_id, live_enabled: true, login_methods: ['DEVICE_CODE'], capabilities: ['CHECKIN_STATUS'],
  })) }),
}))

it('国际版待接入时不提供登录，国内版仍可用', async () => {
  setActivePinia(createPinia())
  const store = usePlatformsStore()
  await store.load()
  expect(providerAvailability(store.find('minimax_intl')!)).toBe('NOT_IMPLEMENTED')
  expect(canLoginPlatform(store.find('minimax_intl'))).toBe(false)
  expect(canLoginPlatform(store.find('minimax_cn'))).toBe(true)
})

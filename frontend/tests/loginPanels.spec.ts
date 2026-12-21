import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import DeviceCodeBox from '../src/components/accounts/DeviceCodeBox.vue'
import ImportInput from '../src/components/accounts/ImportInput.vue'
import PatInput from '../src/components/accounts/PatInput.vue'
import SmsCodeInput from '../src/components/accounts/SmsCodeInput.vue'

async function render(component: unknown, props: Record<string, unknown>): Promise<string> {
  return renderToString(createSSRApp(component as never, props))
}

describe('DEVICE_CODE 设备码面板', () => {
  it('大号展示设备码，提供复制、MiniMax 授权页与自动完成说明', async () => {
    const html = await render(DeviceCodeBox, {
      userCode: 'ABCD-1234',
      authUrl: 'https://www.minimax.io/device',
      platformName: 'MiniMax',
      expiresLabel: '剩余 04:32',
    })
    expect(html).toContain('ABCD-1234')
    expect(html).toContain('device-code__value')
    expect(html).toContain('复制设备码')
    expect(html).toContain('https://www.minimax.io/device')
    expect(html).toContain('打开 MiniMax 授权页')
    expect(html).toContain('在打开的页面确认授权后，这里会自动完成，不需要回来粘贴任何东西。')
    expect(html).toContain('target="_blank"')
    expect(html).toContain('rel="noopener noreferrer"')
    expect(html).toContain('剩余 04:32')
  })

  it('非 https 授权地址不渲染链接；过期后显示重新获取授权码', async () => {
    const html = await render(DeviceCodeBox, {
      userCode: 'WXYZ-9876',
      authUrl: 'http://insecure.example.com/device',
      showRefresh: true,
      busy: false,
    })
    expect(html).toContain('重新获取授权码')
    expect(html).toContain('没有返回可用的 https 授权地址')
    expect(html).not.toContain('href')
  })

  it('等待授权时给出取消按钮，不显示重新获取', async () => {
    const html = await render(DeviceCodeBox, {
      userCode: 'CANC-0001',
      authUrl: 'https://www.minimax.io/device',
      platformName: 'MiniMax',
      canCancel: true,
    })
    expect(html).toContain('取消登录')
    expect(html).not.toContain('重新获取授权码')
  })
})

describe('PAT 输入面板', () => {
  it('默认密码框、关闭自动填充，并提示不会留存令牌', async () => {
    const html = await render(PatInput, { modelValue: '' })
    expect(html).toContain('type="password"')
    expect(html).toContain('autocomplete="off"')
    expect(html).toContain('Qoder 访问令牌')
    expect(html).toContain('不进浏览器存储')
    expect(html).toContain('校验失败时输入会保留')
  })

  it('禁用时输入框与显隐按钮都不可操作', async () => {
    const html = await render(PatInput, { modelValue: 'pat-token', disabled: true })
    expect(html.match(/disabled/g)?.length ?? 0).toBeGreaterThanOrEqual(2)
  })
})

describe('IMPORT 导入面板', () => {
  it('文本域原样绑定，提供文件选择且明确前端不解析', async () => {
    const raw = '{"access_token":"a","refresh_token":"b"}'
    const html = await render(ImportInput, {
      modelValue: raw,
      fileName: 'minimax.json',
      label: 'MiniMax 登录态 JSON',
    })
    expect(html).toContain('MiniMax 登录态 JSON')
    expect(html).toContain('access_token')
    expect(html).toContain('type="file"')
    expect(html).toContain('.json')
    expect(html).toContain('前端不解析、不改写')
    expect(html).toContain('minimax.json')
  })

  it('默认文案对任何凭据都成立，不写死 MiniMax', async () => {
    const html = await render(ImportInput, { modelValue: '' })
    expect(html).toContain('登录态 / 凭据')
    expect(html).toContain('粘贴登录态 JSON 或凭据文本')
    expect(html).not.toContain('MiniMax')
  })

  it('按平台换标签、占位与说明（讯飞 API 口令 / 商汤 AK-SK）', async () => {
    const xf = await render(ImportInput, {
      modelValue: '',
      label: '讯飞星火 API 口令',
      placeholder: '粘贴星火控制台的 API 口令（APIPassword）',
      hint: '口令只提交给后端校验，前端不留存；导入后会用 /v1/models 真校验一次。',
    })
    expect(xf).toContain('讯飞星火 API 口令')
    expect(xf).toContain('API 口令（APIPassword）')
    expect(xf).toContain('/v1/models')

    const sn = await render(ImportInput, {
      modelValue: '',
      label: '商汤 AK/SK 或 API Key',
      placeholder: '粘贴 {"ak":"…","sk":"…"}、{"api_key":"…"} 或 AK:SK',
    })
    expect(sn).toContain('商汤 AK/SK 或 API Key')
    expect(sn).toContain('AK:SK')
  })

  it('空文件选择提示粘贴或上传任选一种', async () => {
    const html = await render(ImportInput, { modelValue: '' })
    expect(html).toContain('粘贴或上传任选一种')
    expect(html).toContain('import-auth-json')
  })
})

describe('SMS 短信验证码面板（芝麻）', () => {
  it('手机号 + 验证码两个输入框，按钮文案随状态变化', async () => {
    const html = await render(SmsCodeInput, {
      phone: '13800001111',
      code: '',
      sent: false,
      cooldown: 0,
    })
    expect(html).toContain('手机号')
    expect(html).toContain('短信验证码')
    expect(html).toContain('发送验证码')
    expect(html).toContain('13800001111')
    expect(html).toContain('type="tel"')
    expect(html).toContain('autocomplete="one-time-code"')
  })

  it('已发送后显示脱敏提示，冷却期不给重复发送', async () => {
    const html = await render(SmsCodeInput, {
      phone: '13800001111',
      code: '1234',
      sent: true,
      sentTo: '138****1111',
      cooldown: 42,
    })
    expect(html).toContain('138****1111')
    expect(html).toContain('42 秒后可重发')
    expect(html).toContain('disabled')
    expect(html).not.toContain('重新发送验证码')
  })
})

it('TRAE 客户端模式只显示文件选择', async () => {
  const html = await render(ImportInput, { modelValue: '', fileOnly: true })
  expect(html).not.toContain('<textarea')
  expect(html).toContain('type="file"')
  expect(html).toContain('storage.json')
  expect(html).not.toContain('粘贴或上传任选一种')
})

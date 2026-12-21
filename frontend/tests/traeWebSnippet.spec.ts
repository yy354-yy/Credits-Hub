import { describe, expect, it } from 'vitest'
import { TRAE_WEB_TOKEN_SNIPPET } from '../src/utils/traeWebSnippet'

describe('TRAE 网页控制台取令牌代码块', () => {
  it('指向 api.trae.cn 的 GetUserToken 并输出 {token, user_id}', () => {
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('https://api.trae.cn/cloudide/api/v3/common/GetUserToken')
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('credentials: "include"')
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('r.Result.Token')
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('r.Result.UserID')
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('copy(s);')
  })

  it('渲染成多行缩进、可直接粘贴运行的代码', () => {
    expect(TRAE_WEB_TOKEN_SNIPPET.startsWith('fetch(')).toBe(true)
    expect(TRAE_WEB_TOKEN_SNIPPET.endsWith('});')).toBe(true)
    expect(TRAE_WEB_TOKEN_SNIPPET.split('\n').length).toBeGreaterThan(10)
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('\n  method: "POST",')
    expect(TRAE_WEB_TOKEN_SNIPPET).toContain('\n    console.log(s);\n    copy(s);')
  })
})

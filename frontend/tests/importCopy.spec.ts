import { describe, expect, it } from 'vitest'
import { IMPORT_COPY_DEFAULT, importCopyFor } from '../src/utils/importCopy'

describe('IMPORT 按平台的导入文案', () => {
  it('未知平台回退到通用文案，不写死任何渠道名', () => {
    expect(importCopyFor(null)).toEqual(IMPORT_COPY_DEFAULT)
    expect(importCopyFor(undefined)).toEqual(IMPORT_COPY_DEFAULT)
    expect(importCopyFor('loomy')).toEqual(IMPORT_COPY_DEFAULT)
    expect(IMPORT_COPY_DEFAULT.label).toBe('登录态 / 凭据')
  })

  it('讯飞星火要 APIPassword，说明里给出控制台位置与拼接口令的办法', () => {
    const copy = importCopyFor('xfyun')
    expect(copy.label).toBe('讯飞星火 APIPassword')
    expect(copy.placeholder).toContain('APIPassword')
    expect(copy.placeholder).toContain('api_secret')
    expect(copy.hint).toContain('HTTP 服务接口认证信息')
    expect(copy.hint).toContain('APIKey:APISecret')
  })

  it('商汤收 AK/SK 或 API Key，说明里点出 HS256 JWT', () => {
    const copy = importCopyFor('sensenova')
    expect(copy.label).toBe('商汤 AK/SK 或 API Key')
    expect(copy.placeholder).toContain('"ak"')
    expect(copy.placeholder).toContain('AK:SK')
    expect(copy.hint).toContain('HS256')
  })

  it('Qoder 国内与国际版都是粘 PAT，文案区分渠道', () => {
    expect(importCopyFor('qoder_cn').label).toBe('Qoder 访问令牌（PAT）')
    expect(importCopyFor('qoder_intl').label).toBe('Qoder 国际版访问令牌（PAT）')
    expect(importCopyFor('qoder_intl').placeholder).toContain('{"pat"')
    expect(importCopyFor('qoder_intl').hint).toContain('userinfo')
  })

  it('TRAE 网页说明与文件导入分开，MiniMax 两个版本收登录态 JSON', () => {
    const trae = importCopyFor('trae_cn')
    expect(trae.label).toBe('Token')
    expect(trae.placeholder).toBe('')
    expect(trae.hint).toContain('验证并绑定')
    expect(trae.hint).toContain('控制台')
    expect(trae.placeholder).not.toContain('storage.json')
    expect(importCopyFor('minimax_cn').label).toBe('MiniMax 登录态 JSON')
    expect(importCopyFor('minimax_intl').label).toBe('MiniMax 登录态 JSON')
    expect(importCopyFor('minimax_intl').placeholder).toContain('access_token')
  })
})

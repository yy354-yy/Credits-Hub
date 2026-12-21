/**
 * IMPORT 各家导入的东西不是一回事：MiniMax 是登录态 JSON、TRAE 是网页 Cookie/JWT 或桌面 storage.json、
 * 讯飞是 API 口令、商汤是 AK/SK、Qoder 是 PAT。文案跟平台走，别让人对着错提示粘贴。
 * 这里只决定文案，不解析凭据（前端始终整段原样提交）。
 */
export interface ImportCopy {
  label: string
  placeholder: string
  hint: string
}

export const IMPORT_COPY_DEFAULT: ImportCopy = {
  label: '登录态 / 凭据',
  placeholder: '粘贴登录态 JSON 或凭据文本',
  hint: '前端不解析、不改写，整段原样提交给后端；后端校验失败时会给出人话原因，输入会保留。',
}

export function importCopyFor(platformId: string | null | undefined): ImportCopy {
  const id = platformId ?? ''
  if (id === 'xfyun') {
    return {
      label: '讯飞星火 APIPassword',
      placeholder: '粘贴 APIPassword（整串），或 {"api_key":"…","api_secret":"…"}',
      hint: '控制台 → 星火认知大模型 → 对应版本页 →「HTTP 服务接口认证信息」里的 APIPassword 整串；只看到 APIKey / APISecret 的话，用英文冒号拼成 APIKey:APISecret 再粘。只提交给后端校验，前端不留存。',
    }
  }
  if (id === 'sensenova') {
    return {
      label: '商汤 AK/SK 或 API Key',
      placeholder: '粘贴 {"ak":"…","sk":"…"}、{"api_key":"…"} 或 AK:SK',
      hint: 'AK/SK 会用官方 HS256 JWT 签名调用 /v1/llm/models 校验；前端不留存。',
    }
  }
  if (id === 'trae_cn') {
    return {
      label: 'Token',
      placeholder: '',
      hint: '网页登录后不会自动绑定。复制下方代码到浏览器控制台运行，把输出的结果整段粘贴到下方，再点「验证并绑定」。没有登录资料可选择客户端文件登录。',
    }
  }
  if (id === 'qoder_intl') {
    return {
      label: 'Qoder 国际版访问令牌（PAT）',
      placeholder: '粘贴 PAT，或 {"pat":"…"}',
      hint: 'PAT 会用官方 userinfo 接口真校验一次；前端不留存。',
    }
  }
  if (id === 'qoder_cn') {
    return {
      label: 'Qoder 访问令牌（PAT）',
      placeholder: '粘贴 PAT，或 {"pat":"…"}',
      hint: 'PAT 会用官方 userinfo 接口真校验一次；前端不留存。',
    }
  }
  if (id.startsWith('minimax')) {
    return {
      label: 'MiniMax 登录态 JSON',
      placeholder: '粘贴登录态 JSON，例如 {"access_token":"…","refresh_token":"…"}',
      hint: IMPORT_COPY_DEFAULT.hint,
    }
  }
  return IMPORT_COPY_DEFAULT
}

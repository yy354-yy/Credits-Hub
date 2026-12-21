/**
 * TRAE CN 网页版登录引导：在已登录 https://www.trae.cn/agent 的浏览器控制台里执行，
 * 脚本会用当前网页登录态调用 GetUserToken，并把 {token, user_id} 复制到剪贴板、
 * 同时打印到控制台。这里只放展示文本，不解析凭据。
 */
export const TRAE_WEB_TOKEN_SNIPPET = [
  'fetch("https://api.trae.cn/cloudide/api/v3/common/GetUserToken", {',
  '  method: "POST",',
  '  credentials: "include",',
  '  headers: {',
  '    "Content-Type": "application/json",',
  '  },',
  '  body: "{}",',
  '})',
  '  .then((r) => r.json())',
  '  .then((r) => {',
  '    const s = JSON.stringify({',
  '      token: r.Result.Token,',
  '      user_id: r.Result.UserID,',
  '    });',
  '    console.log(s);',
  '    copy(s);',
  '  });',
].join('\n')

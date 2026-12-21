function encode(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
}

export async function authorizeRouter(signal: AbortSignal): Promise<string> {
  if (!window.isSecureContext) throw Error('官网授权需要 HTTPS 或 localhost')
  const popup = window.open('about:blank', '_blank', 'popup,width=540,height=740')
  if (!popup) throw Error('请允许弹出授权窗口后重试')
  try {
    const verifier = encode(crypto.getRandomValues(new Uint8Array(32)))
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
    const params = new URLSearchParams({
      callback_url: new URL('/openrouter-callback.html', location.origin).href,
      code_challenge: encode(new Uint8Array(digest)),
      code_challenge_method: 'S256',
    })
    signal.throwIfAborted()
    return await new Promise<string>((resolve, reject) => {
      const cancel = () => finish()
      function finish(code?: string) {
        clearInterval(timer)
        signal.removeEventListener('abort', cancel)
        window.removeEventListener('message', receive)
        if (code) resolve(JSON.stringify({code, verifier}))
        else reject(Error('授权已取消或超时，请重试'))
      }
      function receive(event: MessageEvent) {
        if (event.origin === location.origin && event.source === popup && event.data?.type === 'openrouter:auth') {
          finish(event.data.code)
        }
      }
      const deadline = Date.now() + 300000
      const timer = window.setInterval(() => {
        if (popup.closed || Date.now() > deadline) cancel()
      }, 1000)
      signal.addEventListener('abort', cancel)
      window.addEventListener('message', receive)
      popup.location.replace('https://openrouter.ai/auth?' + params)
    })
  } finally {
    popup.close()
  }
}

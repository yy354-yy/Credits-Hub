const code = new URL(location.href).searchParams.get('code')
history.replaceState(null, '', location.pathname)
if (window.opener) {
  window.opener.postMessage({type: 'openrouter:auth', code}, location.origin)
  window.close()
}

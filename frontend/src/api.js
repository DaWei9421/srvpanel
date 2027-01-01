export async function api(path, opts = {}) {
  const { method = 'GET', body } = opts
  const init = { method, credentials: 'same-origin', headers: {} }
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  let resp
  try {
    resp = await fetch(path, init)
  } catch (e) {
    throw new Error('网络请求失败，请检查服务是否在线')
  }
  if (resp.status === 401 && path !== '/api/login') {
    window.dispatchEvent(new Event('sp-unauth'))
    throw new Error('未登录或会话已过期')
  }
  const ct = resp.headers.get('content-type') || ''
  const data = ct.includes('json') ? await resp.json() : await resp.text()
  if (!resp.ok) {
    const msg = data && data.detail ? data.detail : (typeof data === 'string' && data ? data : `请求失败 (${resp.status})`)
    throw new Error(msg)
  }
  return data
}

export const post = (path, body) => api(path, { method: 'POST', body })

export function fmtSize(n) {
  if (n === null || n === undefined) return '-'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(1)} MB`
  return `${(n / 1024 ** 3).toFixed(2)} GB`
}

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}

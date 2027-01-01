const requestHeaders = [
  'accept', 'content-type', 'cookie', 'origin', 'referer',
  'x-csrftoken', 'x-institution-id',
]

function failure(status, detail) {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'private, no-store' },
  })
}

// PDF/DOCX uploads are limited to 10 MiB in Django; leave room for multipart framing.
const maxBodyBytes = 12 * 1024 * 1024

async function fixedSizeBody(request) {
  if (Number(request.headers.get('Content-Length')) > maxBodyBytes) return null
  const reader = request.body.getReader()
  const chunks = []
  let total = 0
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      total += value.byteLength
      if (total > maxBodyBytes) {
        await reader.cancel()
        return null
      }
      chunks.push(value)
    }
  } finally {
    reader.releaseLock()
  }
  const body = new Uint8Array(total)
  let offset = 0
  for (const chunk of chunks) {
    body.set(chunk, offset)
    offset += chunk.byteLength
  }
  return body
}

export async function onRequest({ request, env }) {
  const incoming = new URL(request.url)
  let origin
  try {
    origin = new URL(env.MADAAR_BACKEND_ORIGIN)
  } catch {
    return failure(503, 'Madaar API is not configured.')
  }
  if (origin.protocol !== 'https:' || !/^madaar-[a-z0-9-]+\.onrender\.com$/.test(origin.hostname)
      || origin.port || origin.username || origin.password || origin.pathname !== '/' || origin.search || origin.hash
      || !/^\S{32,256}$/.test(env.MADAAR_PROXY_SECRET ?? '')) {
    return failure(503, 'Madaar API is not configured.')
  }

  const path = incoming.pathname
  if (!path.startsWith('/api/v1/') || /%(?:2f|5c|2e)/i.test(path) || path.includes('//')) {
    return failure(404, 'API route not found.')
  }

  // Use the bound origin, never a URL obtained from a path, query or request header.
  const target = new URL(origin)
  target.pathname = path
  target.search = incoming.search

  const headers = new Headers()
  const allowed = path === '/api/v1/quick-exam/portal/' && request.method === 'POST'
    ? [...requestHeaders, 'x-portal', 'x-time', 'x-signature']
    : requestHeaders
  for (const name of allowed) {
    const value = request.headers.get(name)
    if (value !== null) headers.set(name, value)
  }
  headers.set('X-Madaar-Proxy-Secret', env.MADAAR_PROXY_SECRET)
  const edgeIp = request.headers.get('CF-Connecting-IP')
  if (edgeIp) headers.set('X-Madaar-Client-IP', edgeIp)

  const init = { method: request.method, headers, redirect: 'manual', cache: 'no-store' }
  if (!['GET', 'HEAD'].includes(request.method) && request.body) {
    // A generic stream is sent chunked; Django/DRF needs a known CONTENT_LENGTH.
    try {
      const body = await fixedSizeBody(request)
      if (body === null) return failure(413, 'The upload is too large.')
      init.body = body
    } catch {
      return failure(400, 'Madaar could not read the request body.')
    }
  }
  let upstream
  try {
    upstream = await fetch(target, init)
  } catch {
    return failure(502, 'The Madaar API is temporarily unavailable. Check your session before retrying.')
  }

  const responseHeaders = new Headers(upstream.headers)
  responseHeaders.set('Cache-Control', 'private, no-store')
  // Rebuild cookie headers individually (combined cookies are not valid).
  const cookies = upstream.headers.getSetCookie?.() ?? upstream.headers.getAll?.('Set-Cookie') ?? []
  responseHeaders.delete('Set-Cookie')
  for (const cookie of cookies) responseHeaders.append('Set-Cookie', cookie)

  const location = responseHeaders.get('Location')
  if (location) {
    try {
      const next = new URL(location, target)
      if (next.origin !== origin.origin || !next.pathname.startsWith('/api/v1/') || next.pathname.includes('//')) throw new Error()
      responseHeaders.set('Location', next.pathname + next.search + next.hash)
    } catch {
      return failure(502, 'Madaar API returned an unexpected redirect.')
    }
  }

  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders })
}

import assert from 'node:assert/strict'
import test from 'node:test'
import { onRequest } from '../functions/api/v1/[[path]].js'

const env = {
  MADAAR_BACKEND_ORIGIN: 'https://madaar-ci-fixture.onrender.com',
  MADAAR_PROXY_SECRET: 'synthetic-test-secret-with-at-least-32-characters',
}
const base = 'https://madaar.pages.dev'

test('Pages proxy preserves CSRF, cookies, body and tenant context without trusting inbound forwarding headers', async (t) => {
  const spy = t.mock.method(globalThis, 'fetch', async (url, opts) => {
    assert.equal(url.href, 'https://madaar-ci-fixture.onrender.com/api/v1/auth/login/?next=https://example.test')
    assert.equal(opts.headers.get('origin'), base)
    assert.equal(opts.headers.get('x-institution-id'), '15')
    assert.equal(opts.headers.get('x-madaar-client-ip'), '192.0.2.1')
    assert.equal(opts.headers.get('x-madaar-proxy-secret'), env.MADAAR_PROXY_SECRET)
    assert.equal(opts.headers.get('x-forwarded-for'), null)
    assert.equal(opts.headers.get('x-forwarded-host'), null)
    assert.equal(opts.headers.get('authorization'), null)
    assert.equal(opts.headers.get('cookie'), 'csrftoken=synthetic')
    assert.equal(opts.headers.get('x-csrftoken'), 'token-from-bootstrap')
    assert.ok(opts.body instanceof Uint8Array)
    assert.equal(await new Response(opts.body).text(), '{}')
    assert.equal(opts.redirect, 'manual')
    const headers = new Headers({ 'Cache-Control': 'public, max-age=600' })
    headers.append('Set-Cookie', 'csrftoken=new; Path=/; Secure; SameSite=Lax')
    headers.append('Set-Cookie', 'sessionid=new; Path=/; Secure; HttpOnly; SameSite=Lax')
    return new Response('{}', { headers })
  })
  const response = await onRequest({
    env,
    request: new Request(base + '/api/v1/auth/login/?next=https://example.test', {
      method: 'POST', body: '{}',
      headers: {
        Origin: base, Cookie: 'csrftoken=synthetic', 'X-CSRFToken': 'token-from-bootstrap',
        'X-Institution-ID': '15', 'CF-Connecting-IP': '192.0.2.1', 'X-Forwarded-For': '198.51.100.10',
        'X-Forwarded-Host': 'example.test', 'X-Madaar-Proxy-Secret': 'ignore', Authorization: 'Basic ignored',
      },
    }),
  })
  assert.equal(response.status, 200)
  assert.equal(response.headers.get('Cache-Control'), 'private, no-store')
  assert.equal(response.headers.getSetCookie().length, 2)
  assert.equal(spy.mock.callCount(), 1)
})

test('Pages proxy fails closed for unconfigured or unexpected hosts and non-API routes', async (t) => {
  const spy = t.mock.method(globalThis, 'fetch', async () => { throw new Error('unexpected fetch') })
  for (const host of ['', 'http://madaar-ci-fixture.onrender.com', 'https://madaar-ci-fixture.onrender.com.example.com',
    'https://other-project.onrender.com', 'https://madaar-ci-fixture.onrender.com:8443',
    'https://madaar-ci-fixture.onrender.com/private', 'https://a@madaar-ci-fixture.onrender.com']) {
    const result = await onRequest({ env: { ...env, MADAAR_BACKEND_ORIGIN: host },
      request: new Request(base + '/api/v1/auth/me/') })
    assert.equal(result.status, 503, host)
  }
  for (const route of ['/admin/', '/api/v1/%2Fadmin/', '/api/v1/auth//me/']) {
    assert.equal((await onRequest({ env, request: new Request(base + route) })).status, 404)
  }
  assert.equal(spy.mock.callCount(), 0)
})

test('Pages proxy rewrites only safe API redirects and does not replay failed writes', async (t) => {
  const spy = t.mock.method(globalThis, 'fetch', async () => new Response(null, {
    status: 308, headers: { Location: 'https://madaar-ci-fixture.onrender.com/api/v1/auth/me/' },
  }))
  const request = new Request(base + '/api/v1/auth/me')
  assert.equal((await onRequest({ env, request })).headers.get('Location'), '/api/v1/auth/me/')
  spy.mock.mockImplementation(async () => new Response(null, { status: 307, headers: { Location: 'https://external.test/api/v1/auth/me/' } }))
  assert.equal((await onRequest({ env, request })).status, 502)
  spy.mock.mockImplementation(async () => { throw new Error('internal diagnostic') })
  const result = await onRequest({ env, request: new Request(base + '/api/v1/attempts/1/submit/', { method: 'POST', body: '{}' }) })
  assert.equal(result.status, 502)
  assert.doesNotMatch(await result.text(), /internal diagnostic/)
  assert.equal(spy.mock.callCount(), 3)
})

test('Pages proxy rejects oversized streaming uploads without forwarding anything', async (t) => {
  const spy = t.mock.method(globalThis, 'fetch', async () => { throw new Error('unexpected fetch') })
  const body = new ReadableStream({ start(controller) {
    controller.enqueue(new Uint8Array(12 * 1024 * 1024))
    controller.enqueue(new Uint8Array(1))
    controller.close()
  } })
  const request = new Request(base + '/api/v1/questions/import/', { method: 'POST', body, duplex: 'half' })
  const result = await onRequest({ env, request })
  assert.equal(result.status, 413)
  assert.equal(spy.mock.callCount(), 0)
})

test('forward signed portal headers only on server exchange POSTs', async (t) => {
  const signed = { 'x-portal': 'dic', 'x-time': '1790000000', 'x-signature': 'fixture' }
  const spy = t.mock.method(globalThis, 'fetch', async () => new Response('{}'))
  for (const [suffix, method, expected] of [['', 'POST', true], ['', 'GET', false], ['redeem/', 'POST', false]]) {
    await onRequest({ env, request: new Request(base + '/api/v1/quick-exam/portal/' + suffix,
      { method, headers: signed }) })
    const headers = spy.mock.calls.at(-1).arguments[1].headers
    for (const [name, value] of Object.entries(signed)) {
      assert.equal(headers.get(name), expected ? value : null)
    }
  }
})

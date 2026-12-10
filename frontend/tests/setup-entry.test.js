import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { setupEntry, createWorkspace, createdWorkspaceContext } from '../src/services/onboarding.js'
import { loadSessionUser } from '../src/services/session.js'
import { signInDestination } from '../src/utils/signInDestination.js'

const user = { id: 7, email: 'admin@example.test' }
test('setup distinguishes signed-out visitors, real errors and resolved workspace states', () => {
  assert.equal(setupEntry({ loading: true }), 'checking-account')
  assert.equal(setupEntry({ user: null, error: null }), 'signin')
  assert.equal(setupEntry({ user: null, error: { status: 401 } }), 'signin')
  assert.equal(setupEntry({ user, error: { status: 401 } }), 'signin')
  for (const error of [new TypeError('Offline'), { status: 500 }, { status: 503 }, { status: 403 }]) assert.equal(setupEntry({ user: null, error }), 'account-error')
  assert.equal(setupEntry({ user }, { loading: true }), 'checking-workspace')
  assert.equal(setupEntry({ user }, { error: new Error('Offline') }), 'workspace-error')
  assert.equal(setupEntry({ user }, { workspaces: [] }), 'create')
  assert.equal(setupEntry({ user }, { workspaces: [{ institution: { id: 9 } }] }), 'workspace')
  assert.equal(setupEntry({ user }, { isPlatformAdmin: true }), 'workspace')
  assert.equal(setupEntry({ user }, { workspaces: [{ institution: { id: 9 } }] }, true), 'create', 'a creation in flight keeps its own confirmation/retry flow')
})

test('existing safe sign-in return continues setup before new workspace confirmation', async () => {
  const from = { pathname: '/setup' }
  assert.equal(signInDestination(user, [], from), '/setup')
  assert.equal(setupEntry({ user }, { workspaces: [] }), 'create')
  const id = await createWorkspace(async () => ({ id: 9 }), { name: 'Example institution' })
  const selected = await createdWorkspaceContext(async () => ({ user, workspaces: [{ institution: { id, name: 'Example institution' }, role: 'institution_admin' }] }), user.id, id)
  assert.equal(selected.selected.institution.id, 9)
  assert.equal(setupEntry({ user }, selected), 'workspace')
  for (const pathname of ['https://evil.test', '//evil.test/setup', '/setup/../app', '/setup%2f', '/setup?next=evil', '/setup\\evil']) assert.notEqual(signInDestination(user, [], { pathname }), pathname)
})

test('real HTTP transport treats JSON and non-JSON 401 as anonymous, preserving genuine failures', async () => {
  const previous = globalThis.fetch
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
  try {
    const { apiFetch } = await server.ssrLoadModule('/src/services/api.js')
    for (const contentType of ['application/json', 'text/plain']) {
      globalThis.fetch = async (url, options) => {
        assert.match(url, /\/auth\/me\/$/)
        assert.equal(options.credentials, 'include')
        return new Response(contentType === 'application/json' ? '{"detail":"Not authenticated"}' : 'Not authenticated', { status: 401, headers: { 'content-type': contentType } })
      }
      assert.equal(await loadSessionUser(apiFetch), null)
    }
    for (const status of [403, 500, 503]) {
      globalThis.fetch = async () => new Response('{"detail":"Failure"}', { status, headers: { 'content-type': 'application/json' } })
      await assert.rejects(loadSessionUser(apiFetch), error => error.status === status)
    }
    globalThis.fetch = async () => { throw new TypeError('Network unavailable') }
    await assert.rejects(loadSessionUser(apiFetch), /Network unavailable/)
  } finally { globalThis.fetch = previous; await server.close() }
})

test('AuthProvider ignores stale refresh failures and clears error after a successful signed-out check', async () => {
  const fixture = { cells: [], cursor: 0, requests: [] }
  globalThis.__setupAuth = fixture
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
    name: 'setup-auth-hooks', enforce: 'pre',
    resolveId(source) { if (source.startsWith('setup-auth-')) return '\0' + source },
    load(id) {
      if (id === '\0setup-auth-hooks') return `export * from 'react';
        export function useState(initial) { const f=globalThis.__setupAuth,i=f.cursor++; if(!(i in f.cells))f.cells[i]=initial; return [f.cells[i], value=>f.cells[i]=typeof value==='function'?value(f.cells[i]):value] }
        export function useRef(initial) { const f=globalThis.__setupAuth,i=f.cursor++; if(!(i in f.cells))f.cells[i]={current:initial}; return f.cells[i] }
        export function useCallback(fn) { return fn } export function useMemo(fn) { return fn() } export function useEffect() {}`
      if (id === '\0setup-auth-api') return `export function apiFetch() { return new Promise((resolve,reject)=>globalThis.__setupAuth.requests.push({resolve,reject})) } export function clearSessionContext() {} export function setInstitutionContext(value) { globalThis.__setupAuth.context=value }`
    },
    transform(source, id) { if (id.endsWith('/AuthContext.jsx')) return source.replace("from 'react'", "from 'setup-auth-hooks'").replace("from '../services/api.js'", "from 'setup-auth-api'") },
  }] })
  try {
    const { AuthProvider } = await server.ssrLoadModule('/src/context/AuthContext.jsx')
    const draw = () => { fixture.cursor = 0; return AuthProvider({ children: null }).props.value }
    const first = draw().refreshUser()
    const second = draw().refreshUser()
    fixture.requests[1].reject({ status: 401 })
    await second
    fixture.requests[0].reject(new Error('Old network error'))
    await first
    assert.equal(draw().user, null)
    assert.equal(draw().error, null)
    assert.equal(draw().loading, false)
    assert.equal(fixture.context, null)
    const failed = draw().refreshUser()
    fixture.requests[2].reject(new Error('Current network failure'))
    await failed
    assert.match(draw().error.message, /Current network failure/)
    const retry = draw().refreshUser()
    fixture.requests[3].reject({ status: 401 })
    await retry
    assert.equal(draw().error, null)
    assert.equal(draw().user, null)
    const oldRefresh = draw().refreshUser()
    const signedIn = draw().signIn({ email: user.email, password: 'test-only' })
    fixture.requests[5].resolve({ user })
    await signedIn
    fixture.requests[4].reject({ status: 401 })
    await oldRefresh
    assert.equal(draw().user, user)
  } finally { delete globalThis.__setupAuth; await server.close() }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { startQuickAccess } from '../src/services/examAdapters.js'
import { initialTheme } from '../src/utils/theme.js'

test('hall code only goes in the protected start body and never changes native start', async () => {
  const calls = []
  const request = async (path, options) => { calls.push([path, options]); return { id: 17, status: 'in_progress' } }
  await startQuickAccess(request, '01234')
  await startQuickAccess(request)
  assert.deepEqual(calls, [
    ['quick-exam/start/', { method: 'POST', body: { hall_code: '01234' } }],
    ['quick-exam/start/', { method: 'POST', body: {} }],
  ])
})

test('DIC launch respects selected theme without changing native saved choice', () => {
  const values = new Map([['portalReturn', 'dic'], ['madaar.portalTheme', 'light']])
  const env = { localStorage: {getItem: () => 'dark'}, sessionStorage: { getItem: key => values.get(key) } }
  assert.equal(initialTheme({...env, location: {pathname: '/take-exam/portal', search: '?theme=light'}}), 'light')
  assert.equal(initialTheme({...env, location: {pathname: '/take-exam/instructions'}}), 'light')
  assert.equal(initialTheme({...env, location: {pathname: '/platform/signin'}}), 'dark')
})

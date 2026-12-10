import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'

const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { learningPath, learningList, learningRequest, eligibleContexts, learningPayload, learningError, learningActions } = await server.ssrLoadModule('/src/services/teachingLearning.js')
const { CoverageSummary, ObjectiveChoices, learningTabs, LearningFeedback, LearningContextStatus, LearningAccessNotice } = await server.ssrLoadModule('/src/pages/staff/LearningPage.jsx')
await server.close()

test('workflow links require entitlement while authorised roles retain an access explanation entry', () => {
  for (const role of ['teacher', 'institution_admin', 'platform_admin']) {
    const nav = navigationForWorkspace(role, 'full_workspace', { curriculum: { allowed: true } }).flatMap(group => group.items)
    assert.equal(nav.filter(row => row[0].startsWith('/app/learning/')).length, 4)
    const restricted = navigationForWorkspace(role, 'full_workspace', {}).flatMap(group => group.items)
    assert.equal(restricted.filter(row => row[0] === '/app/learning').length, 1)
    assert.equal(restricted.filter(row => row[0].startsWith('/app/learning/')).length, 0)
    assert.equal(navigationForWorkspace(role, 'managed_exam', { curriculum: { allowed: true } }).flatMap(group => group.items).filter(row => row[0].startsWith('/app/learning/')).length, 0)
  }
  assert.equal(navigationForWorkspace('examiner', 'full_workspace', { curriculum: { allowed: true } }).flatMap(group => group.items).filter(row => row[0].startsWith('/app/learning/')).length, 0)
  assert.deepEqual(learningTabs.map(row => row[0]), ['schemes', 'plans', 'deliveries', 'coverage'])
})

test('selection filters exact academic context without defaulting to an arbitrary class', () => {
  const rows = [{ id: 1, session: 2, period: null, group: 3, subject: 4 }, { id: 2, session: 2, period: 8, group: 9, subject: 4 }]
  assert.equal(eligibleContexts(rows, {}).length, 2)
  assert.deepEqual(eligibleContexts(rows, { group: '9', period: '8' }).map(row => row.id), [2])
  assert.deepEqual(eligibleContexts(rows, { period: 'session' }).map(row => row.id), [1])
  assert.equal(eligibleContexts(rows, { group: '999' }).length, 0)
})

test('coverage request preserves reporting filters and trusted institution selection', () => {
  const path = learningPath(7, 'coverage/2/?scheme=5&period=3&institution=999')
  const query = new URL(path, 'https://example.test/').searchParams
  assert.equal(query.get('institution'), '7')
  assert.equal(query.get('period'), '3')
  assert.equal(query.get('scheme'), '5')
  assert.equal((path.match(/\?/g) || []).length, 1)
})

test('list pagination validates tenant and allocation and handles empty records', async () => {
  let calls = 0
  const result = await learningList(7, 'plans', 4, async path => {
    assert.match(path, /institution=7/)
    assert.match(path, /allocation=4/)
    calls++
    return { results: calls === 1 ? [{ id: 1, institution: 7, allocation: 4 }] : [], next: calls === 1 ? '?page=2' : null }
  })
  assert.equal(result.length, 1)
  assert.equal(calls, 2)
  await assert.rejects(learningList(7, 'plans', 4, async () => ({ results: [{ institution: 8, allocation: 4 }] })), /context changed/)
  await assert.rejects(learningList(7, 'plans', 4, async () => ({ results: [{ institution: 7, allocation: 5 }] })), /context changed/)
  await assert.rejects(learningList(7, 'plans', 4, async () => ({})), /could not be confirmed/)
})

test('scheme payload retains stable IDs during reordered draft updates', () => {
  const body = learningPayload('schemes', { title: 'Scheme', items: [{ id: 2, title: 'Second', position: 99, objectives: [1] }, { id: 1, title: 'First', objectives: [2] }] }, { id: 7 }, { version: 3 })
  assert.deepEqual(body.items.map(row => row.id), [2, 1])
  assert.equal(body.version, 3)
  assert.equal('allocation' in body, false)
  assert.equal('position' in body.items[0], false)
})

test('plan edits carry concurrency version but never owner, status or allocation', () => {
  const body = learningPayload('plans', { title: 'Plan', intended_date: '2026-04-02', objectives: [3], teacher: '5', allocation: 999, status: 'ready', scheme_item: '8' }, { id: 2 }, { version: 4 })
  assert.equal(body.version, 4)
  assert.equal(body.scheme_item, 8)
  for (const key of ['teacher', 'allocation', 'status']) assert.equal(key in body, false)
})

test('delivery payload supports no plan, paired optional times and actual objectives', () => {
  const body = learningPayload('deliveries', { delivery_date: '2026-04-02', start_time: '', end_time: '', reason: 'Late entry', notes: 'Notes', objectives: [3], teacher: '5', plan: '' }, { id: 2 }, null)
  assert.equal(body.teacher, 5)
  assert.equal(body.allocation, 2)
  assert.equal(body.plan, null)
  assert.equal(body.start_time, null)
  assert.deepEqual(body.objectives, [3])
  const correction = learningPayload('deliveries', { ...body, teacher: 999 }, { id: 2 }, { id: 8 })
  assert.equal('teacher' in correction, false)
  assert.equal('allocation' in correction, false)
})

test('readiness, revision, corrections and voids submit explicit service actions', async () => {
  const calls = []
  for (const [path, body] of [['plans/1/ready/', { version: 2 }], ['plans/1/revise/', { version: 3, reason: 'Improve' }], ['deliveries/4/correct/', { reason: 'Correct' }], ['deliveries/5/void/', { reason: 'Duplicate' }]]) {
    await learningRequest(7, path, body, 'POST', async (url, options) => { calls.push({ url, options }); return { id: 1 } })
  }
  assert.equal(calls.length, 4)
  assert.ok(calls.every(call => call.options.method === 'POST' && call.url.includes('institution=7')))
  assert.equal(calls.at(-1).options.body.reason, 'Duplicate')
})

test('coverage labels actual teaching separately from planning and mastery', () => {
  const html = renderToStaticMarkup(React.createElement(CoverageSummary, { data: { taught: 1, total: 2, remaining: 1, percentage: 50, objectives: [{ id: 1, title: 'Roots', taught: true, planned: true }, { id: 2, title: 'Leaves', taught: false }], scheme_progress: { taught: 1, total: 1, percentage: 100 } } }))
  for (const phrase of ['50%', '100%', 'Scheme progress', 'Not yet recorded', 'Planned', 'does not measure learner mastery']) assert.ok(html.includes(phrase))
})

test('empty denominator avoids a misleading 100 percent completion claim', () => {
  const html = renderToStaticMarkup(React.createElement(CoverageSummary, { data: { taught: 0, total: 0, remaining: 0, percentage: null, objectives: [] } }))
  assert.match(html, /No objectives/)
  assert.doesNotMatch(html, /100%/)
})

test('objective choices use labelled checkbox controls and escape curriculum text', () => {
  const html = renderToStaticMarkup(React.createElement(ObjectiveChoices, { objectives: [{ id: 1, title: '<script>', code: 'A' }], selected: [1], onChange() {} }))
  assert.match(html, /<fieldset>/)
  assert.match(html, /<legend>Objectives/)
  assert.match(html, /type="checkbox" checked/)
  assert.match(html, /&lt;script&gt;/)
})

test('API validation and stale update errors retain useful details', () => {
  assert.match(learningError({ status: 409 }), /Reload/)
  assert.match(learningError({ data: { objectives: ['Choose allocated objectives.'] } }), /objectives: Choose allocated objectives/)
  assert.equal(learningError(new Error('Offline')), 'Offline')
})

test('historical and unauthorised records expose no mutation actions', () => {
  assert.deepEqual(learningActions('plans', { can_manage: false, status: 'draft' }), [])
  assert.deepEqual(learningActions('plans', { can_manage: true, status: 'draft' }), ['edit', 'ready'])
  assert.deepEqual(learningActions('plans', { can_manage: true, status: 'ready' }), ['revise'])
  assert.deepEqual(learningActions('plans', { can_manage: true, status: 'ready', has_next_revision: true }), [])
  assert.deepEqual(learningActions('schemes', { can_manage: true, status: 'ready' }), [])
  assert.deepEqual(learningActions('deliveries', { can_manage: true, effective: false }), [])
  assert.deepEqual(learningActions('deliveries', { can_manage: true, effective: true }), ['correct', 'void'])
})

test('loading, unavailable, empty and error states are explicit and accessible', () => {
  assert.match(renderToStaticMarkup(React.createElement(LearningContextStatus, { loading: true })), /role="status".*Loading learning context/)
  assert.match(renderToStaticMarkup(React.createElement(LearningContextStatus, {})), /context unavailable/)
  assert.match(renderToStaticMarkup(React.createElement(LearningContextStatus, { empty: true })), /No eligible published curriculum/)
  const error = renderToStaticMarkup(React.createElement(LearningFeedback, { error: 'Offline', retry() {} }))
  assert.match(error, /role="alert"/)
  assert.match(error, /Reload records/)
  assert.match(renderToStaticMarkup(React.createElement(LearningFeedback, { message: 'Saved.' })), /role="status"/)
})


test('access notice distinguishes entitlement, role and managed workspace restrictions', () => {
  const render = props => renderToStaticMarkup(React.createElement(LearningAccessNotice, props))
  assert.match(render({ role: 'teacher', decision: { reason: 'not_configured' } }), /has not been configured/)
  assert.match(render({ role: 'teacher', decision: { reason: 'subscription_inactive' } }), /subscription access is inactive/)
  assert.match(render({ role: 'teacher' }), /access is not confirmed/)
  assert.match(render({ role: 'examiner', decision: { allowed: true } }), /role does not permit/)
  assert.match(render({ role: 'teacher', mode: 'managed_exam' }), /managed examination/)
  assert.doesNotMatch(render({ role: 'teacher' }), /<form|<select/)
})

test('real application routes render learning pages rather than placeholders', async () => {
  const routeServer = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
    name: 'learning-route-fixtures', enforce: 'pre',
    resolveId(source) {
      if (source.endsWith('/context/AuthContext.jsx')) return '\0learning-auth'
      if (source.endsWith('/context/WorkspaceContext.jsx')) return '\0learning-workspace'
    },
    load(id) {
      if (id === '\0learning-auth') return 'export function useAuth() { return { user: { id: 1 }, loading: false } }'
      if (id === '\0learning-workspace') return 'export function useWorkspace() { return globalThis.__learningRouteFixture }'
    },
  }] })
  try {
    const { default: App } = await routeServer.ssrLoadModule('/src/App.jsx')
    const { LanguageModeProvider } = await routeServer.ssrLoadModule('/src/context/LanguageModeContext.jsx')
    const workspace = { institution: { id: 7, name: 'Test institution', workspace_mode: 'full_workspace', access: { capabilities: { institution_core: { allowed: true }, curriculum: { allowed: true } } } }, role: 'teacher' }
    globalThis.__learningRouteFixture = { currentWorkspace: workspace, currentRole: 'teacher', workspaces: [workspace], accessState: 'ready', loading: false }
    const render = path => renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: [path] }, React.createElement(LanguageModeProvider, null, React.createElement(App))))
    for (const path of ['/app/learning', ...learningTabs.map(row => '/app/learning/' + row[0])]) {
      const html = render(path)
      assert.match(html, /Loading learning context/)
      assert.doesNotMatch(html, /Content will appear here/)
      for (const [key] of learningTabs) assert.ok(html.includes('/app/learning/' + key))
    }
    workspace.institution.access.capabilities.curriculum = { allowed: false, reason: 'not_configured' }
    assert.match(render('/app/learning'), /has not been configured/)
    globalThis.__learningRouteFixture.currentRole = 'examiner'
    assert.match(render('/app/learning'), /role does not permit/)
  } finally { delete globalThis.__learningRouteFixture; await routeServer.close() }
})

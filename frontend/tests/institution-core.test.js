import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'

const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { CoreScreen, CoreForm, loadCoreScreen, corePayload, coreError, coreScreens } = await server.ssrLoadModule('/src/pages/staff/InstitutionCorePage.jsx')
await server.close()
const t = text => text
const screen = props => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(CoreScreen, { type: 'classes', editing: null, canManage: true, t, ...props })))
const form = props => renderToStaticMarkup(React.createElement(CoreForm, { type: 'classes', fields: {}, setFields() {}, t, ...props }))

test('screens expose loading, failure and helpful empty states without showing stale records', () => {
  assert.match(screen({ loading: true }), /role="status"/)
  assert.doesNotMatch(screen({ loading: true, data: { rows: [{ id: 1, name: 'Stale' }] } }), /Stale/)
  const error = screen({ error: new Error('Failed') })
  assert.match(error, /role="alert"/)
  assert.match(error, /Try again/)
  assert.match(screen({ data: { rows: [] } }), /Create class/)
  assert.doesNotMatch(screen({ data: { rows: [] }, canManage: false }), /Create class|href="\/app\/settings"/)
})

test('new screens are real protected workspace routes, while subjects and candidates remain intact', async () => {
  const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
  for (const path of ['academic', 'academic-periods', 'teacher-assignments', 'enrolments']) assert.ok(app.includes(`['${path}'`), path)
  assert.match(app, /if \(coreType\) return <InstitutionCorePage type={coreType}/)
  assert.match(app, /<Route path="students" element={<CandidateManagementPage \/>} \/>/)
  const candidateRoute = app.split('function CandidateManagementPage() {')[1]
    ?.split('function PreparationPage')[0] || ''
  assert.match(candidateRoute, /currentRole === 'teacher'.*Navigate to="\/app"/)
  assert.match(candidateRoute, /return <CandidatesPage \/>/)
  for (const type of Object.keys(coreScreens)) assert.ok(screen({ type, loading: true }).length > 100)
})

test('loaders enforce workspace identity on lists, profiles and lookup collections', async () => {
  const calls = []
  const data = await loadCoreScreen('assignments', 7, async path => {
    calls.push(path)
    assert.match(path, /institution=7/)
    return path.includes('options_data') ? { institution: 7, teachers: [] } : [{ institution: 7, id: 1 }]
  })
  assert.equal(calls.length, 5)
  assert.equal(data.rows.length, 1)
  await assert.rejects(loadCoreScreen('classes', 7, async () => [{ id: 1, institution: 8 }]), /Workspace context changed/)
  await assert.rejects(loadCoreScreen('settings', 7, async () => ({ institution: 8, id: 8 })), /Workspace context changed/)
  await assert.rejects(loadCoreScreen('enrolments', 7, async path => path.includes('options_data') ? { institution: 8 } : []), /Workspace context changed/)
})

test('forms collect scoped relations and preserve immutable historical relationships on edit', () => {
  const fields = { session: 3, period: '', group: 5, candidate: 10, start_date: '2026-09-01', end_date: '', status: 'active' }
  const refs = { sessions: [{ id: 3, name: '2026/2027' }], classes: [{ id: 5, name: 'Cohort A' }], periods: [{ id: 6, session: 3, name: 'First' }, { id: 7, session: 4, name: 'Wrong session' }] }
  const data = { references: refs, options: { candidates: [{ id: 10, candidate_id: 'L001', first_name: 'Learner', last_name: 'One' }] } }
  const html = form({ type: 'enrolments', fields, data })
  assert.match(html, /Learner One/)
  assert.match(html, /2026\/2027/)
  assert.doesNotMatch(html, /Wrong session/)
  const edited = form({ type: 'enrolments', fields, data, editing: true })
  assert.equal([...edited.matchAll(/<select\b/g)].length, 1, 'only the status remains editable')
  assert.match(edited, /Historical relationships stay fixed/)
  assert.doesNotMatch(edited, /Placement start date/)
})

test('form handlers preserve input and submit/cancel semantics; busy fields cannot double-submit', () => {
  let fields = { name: 'Before', code: 'A', group_type: '', is_active: true }
  let submits = 0
  let cancels = 0
  const tree = CoreForm({ type: 'classes', fields, setFields: value => { fields = value }, onSubmit: () => { submits++ }, onCancel: () => { cancels++ }, t, busy: true })
  const all = []
  function walk(node) { if (Array.isArray(node)) return node.forEach(walk); if (!React.isValidElement(node)) return; all.push(node); walk(node.props.children) }
  walk(tree)
  all.find(node => node.type === 'input' && node.props.value === 'Before').props.onChange({ target: { value: 'After' } })
  assert.equal(fields.name, 'After')
  assert.equal(all.find(node => node.type === 'fieldset').props.disabled, true)
  assert.ok(all.filter(node => node.type === 'button').every(node => node.props.disabled))
  tree.props.onSubmit()
  all.find(node => node.type === 'button' && node.props.type === 'button').props.onClick()
  assert.equal(submits, 1)
  assert.equal(cancels, 1)
})

test('payloads normalise optional periods and dates and do not carry email during membership edits', () => {
  assert.deepEqual(corePayload('enrolments', { session: '3', period: '', group: '5', end_date: '', status: 'completed' }), { session: 3, period: null, group: 5, end_date: null, status: 'completed' })
  assert.deepEqual(corePayload('staff', { email: 'old@example.test', role: 'teacher' }, true), { role: 'teacher' })
  assert.match(coreError({ data: { end_date: ['Required to close.'] } }), /Required to close/)
  assert.match(form({ error: 'Validation failed', fields: {} }), /role="alert">Validation failed/)
})

test('staff controls explain identity reuse and never offer administrator grants', () => {
  const html = form({ type: 'staff', fields: { role: 'teacher', is_active: true } })
  assert.match(html, /Existing account email/)
  assert.match(html, /do not grant administrator access/)
  assert.doesNotMatch(html, /value="institution_admin"|value="platform_admin"/)
  const protectedRow = screen({ type: 'staff', data: { rows: [{ id: 1, user_email: 'admin@example.test', role: 'institution_admin', is_active: true }] } })
  assert.doesNotMatch(protectedRow, />Edit<\/button>/)
})

test('local record search keeps nonmatching history out of the rendered collection', () => {
  const rows = [{ id: 1, candidate_name: 'Learner One', session_name: '2026', status: 'completed' }, { id: 2, candidate_name: 'Learner Two', session_name: '2027', status: 'active' }]
  const html = screen({ type: 'enrolments', data: { rows }, query: '2026' })
  assert.match(html, /Learner One/)
  assert.doesNotMatch(html, /Learner Two/)
  assert.match(screen({ type: 'enrolments', data: { rows }, query: 'absent' }), /No matching records/)
})

test('setup guidance links seven essentials and shows real completion state', () => {
  const html = screen({ type: 'settings', data: { rows: [], setup: { completed: 2, checks: { sessions: true, classes: true } }, profile: { name: 'School', timezone: 'Africa/Lagos' } } })
  assert.match(html, /2 \/ 7/)
  for (const path of ['academic', 'academic-periods', 'classes', 'subjects', 'staff', 'teacher-assignments', 'enrolments']) assert.ok(html.includes(`href="/app/${path}"`), path)
  assert.match(html, /Ready/)
  assert.match(html, /To do/)
})

test('Arabic forms, history states and structural mobile/dark/reduced-motion rules remain accessible', async () => {
  const arabic = (en, ar) => ar
  assert.match(form({ type: 'sessions', fields: {}, t: arabic }), /اسم الجلسة/)
  assert.match(screen({ type: 'enrolments', t: arabic, data: { rows: [{ id: 1, candidate_name: 'متعلم', status: 'completed', session_name: '2026', group_name: 'أ' }] } }), /مكتمل/)
  const css = await readFile(new URL('../src/pages/staff/institution-core.css', import.meta.url), 'utf8')
  postcss.parse(css)
  assert.match(css, /grid-template-columns: minmax\(0,1fr\)/)
  assert.match(css, /var\(--surface\)/)
  assert.match(css, /border-inline-start/)
  assert.match(css, /focus-visible/)
  assert.match(css, /prefers-reduced-motion/)
})

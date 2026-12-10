import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'
import { signInDestination } from '../src/utils/signInDestination.js'

const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
  name: 'workspace-shell-fixtures', enforce: 'pre',
  resolveId(id) { if (id.endsWith('/context/WorkspaceContext.jsx')) return '\0shell-workspace'; if (id.endsWith('/context/AuthContext.jsx')) return '\0shell-auth' },
  load(id) { if (id === '\0shell-workspace') return 'export function useWorkspace() { return globalThis.__shell }'; if (id === '\0shell-auth') return 'export function useAuth() { return {user:{id:1,email:"test@example.test"}} }' },
}] })
const { StaffNavigation, default: Shell } = await server.ssrLoadModule('/src/layouts/StaffLayout.jsx')
const { LanguageModeProvider } = await server.ssrLoadModule('/src/context/LanguageModeContext.jsx')
const { InstitutionSetup, readInstitutionContext } = await server.ssrLoadModule('/src/components/staff/InstitutionSetup.jsx')
const { WorkspaceDashboardView } = await server.ssrLoadModule('/src/pages/staff/WorkspaceDashboardPage.jsx')
const { CoreScreen, AcademicEmptyState } = await server.ssrLoadModule('/src/pages/staff/InstitutionCorePage.jsx')
const { readStudentHistory } = await server.ssrLoadModule('/src/components/staff/StudentAcademicContext.jsx')
await server.close()
function render(component, props = {}, path = '/app/academic') {
  return renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: [path] }, React.createElement(LanguageModeProvider, null, React.createElement(component, props))))
}
function fixture(role = 'institution_admin', mode = 'full_workspace', capabilities = { timetable: { allowed: true }, attendance: { allowed: true } }) {
  globalThis.__shell = { currentRole: role, currentWorkspace: { institution: { id: 7, name: 'Example institution', workspace_mode: mode, access: { capabilities } } }, workspaces: [], selectWorkspace() {}, clearSelection() {} }
}
test('grouped navigation covers implemented institutional domains and hides planned routes', () => {
  fixture()
  const html = render(StaffNavigation)
  assert.match(html, />Staff<\/span>/)
  assert.doesNotMatch(html, /Teachers &amp; Staff/)
  for (const title of ['People', 'Academics', 'Assessment', 'Insights', 'Administration', 'Students', 'Question Bank', 'Teacher Assignments', 'Enrolments']) assert.ok(html.includes(title), title)
  assert.match(html, /<details[^>]+open=""/)
  assert.match(html, /aria-current="page"[^>]*href="\/app\/academic"/)
  assert.match(html, /href="\/app\/timetable"/)
  assert.match(html, /href="\/app\/attendance"/)
  assert.doesNotMatch(html, /href="[^" ]*(?:finance|guardian|safe-journey)/)
  const restricted = navigationForWorkspace('institution_admin', 'full_workspace', {
    timetable: { allowed: true }, attendance: { allowed: false },
  }).flatMap(group => group.items.map(item => item[0]))
  assert.ok(restricted.includes('/app/timetable'))
  assert.ok(!restricted.includes('/app/attendance'))
  const groups = navigationForWorkspace('teacher', 'full_workspace')
  assert.ok(!groups.flatMap(g => g.items).some(item => ['/app/staff','/app/settings','/app/teacher-assignments'].includes(item[0])))
  fixture('institution_admin', 'managed_exam')
  const managed = render(StaffNavigation)
  assert.match(managed, /Candidates/)
  assert.match(managed, /Exams/)
  assert.doesNotMatch(managed, /href="\/app\/academic"|href="\/app\/questions"/)
})
test('shell has a compact single header with no fake search or notification state', () => {
  fixture()
  const html = render(Shell)
  assert.equal([...html.matchAll(/workspace-command-bar/g)].length, 1)
  assert.match(html, /Example institution/)
  assert.match(html, /Open navigation/)
  assert.doesNotMatch(html, /notification-dot|aria-label="Notifications"|type="search"/)
})
test('Arabic grouped navigation and account controls use the existing locale', () => {
  fixture()
  const previous = globalThis.localStorage
  globalThis.localStorage = { getItem: () => 'arabic' }
  try { const html = render(Shell); assert.match(html, /dir="rtl"/); for (const phrase of ['الطلاب','الشؤون الأكاديمية','بنك الأسئلة','فتح القائمة']) assert.ok(html.includes(phrase), phrase) }
  finally { if (previous === undefined) delete globalThis.localStorage; else globalThis.localStorage = previous }
})
test('setup progress recommends the first real incomplete step and becomes compact on completion', () => {
  const checks = { sessions: true, periods: true, classes: false }
  const html = render(InstitutionSetup, { data: { checks }, t: text => text })
  assert.match(html, /<progress max="7" value="2"/)
  assert.match(html, /Next: Classes \/ cohorts/)
  assert.match(html, /href="\/app\/classes"/)
  const completed = render(InstitutionSetup, { compact: true, data: { checks: Object.fromEntries(['sessions','periods','classes','subjects','staff','assignments','enrolments'].map(key => [key,true])) } })
  assert.match(completed, /Institution setup complete/)
  assert.doesNotMatch(completed, /<ol/)
})
test('dashboard academic context is tenant checked and does not request admin-only setup for teachers', async () => {
  const calls = []
  const data = await readInstitutionContext(7, 'teacher', async path => { calls.push(path); return [{ institution: 7, id: 1 }] })
  assert.equal(calls.length, 2)
  assert.equal(data.setup, null)
  await assert.rejects(readInstitutionContext(7, 'institution_admin', async path => path.includes('setup') ? { institution: 8 } : []), /Workspace context changed/)
})
test('dashboard uses configured calendar and setup while pulse remains explicitly planned', () => {
  fixture()
  const html = render(WorkspaceDashboardView, { currentWorkspace: globalThis.__shell.currentWorkspace, currentRole: 'institution_admin', t: text => text, languageMode: 'english', summary: { loading: true }, assessments: { loading: true }, results: { loading: true }, institutionContext: { data: { sessions: [{ name: '2026/2027', is_current: true }], periods: [{ name: 'First term', is_current: true }], setup: { checks: { sessions: true } } } } })
  for (const value of ['2026/2027','First term','Continue setup','Academic Pulse','planned','Add staff member','Create class']) assert.ok(html.includes(value), value)
  assert.doesNotMatch(html, /74\.6|94\.2|17 learners|4\.2%/)
})
test('class context derives current-session counts from real placements and assignments', () => {
  const html = render(CoreScreen, { type: 'classes', editing: null, canManage: true, t: text => text, data: { rows: [{ id: 9, name: 'Class A' }], academicContext: { setup: { current_session: 3 }, enrolments: [{ session: 3, group: 9, candidate: 2, status: 'active' }, { session: 4, group: 9, candidate: 4, status: 'active' }], assignments: [{ session: 3, group: 9, subject: 8, is_active: true }] } } })
  assert.match(html, /Students enrolled<\/dt><dd>1/)
  assert.match(html, /Teaching assignments<\/dt><dd>1/)
  assert.doesNotMatch(html, /class="ic-nav"/)
})
test('student academic context validates both institution and learner identity', async () => {
  const rows = [{ institution: 7, candidate: 12, group_name: 'Class A' }]
  assert.equal(await readStudentHistory(7, 12, async path => { assert.match(path, /institution=7&candidate=12/); return rows }), rows)
  for (const returned of [[{ institution: 8, candidate: 12 }], [{ institution: 7, candidate: 13 }]]) await assert.rejects(readStudentHistory(7, 12, async () => returned), /Workspace context changed/)
})
test('new academic destinations preserve safe role-aware authentication returns', () => {
  const workspaces = [{ role: 'institution_admin', institution: { id: 7 } }]
  for (const pathname of ['/app/academic','/app/academic-periods','/app/teacher-assignments','/app/enrolments']) {
    assert.equal(signInDestination({ id: 1 }, workspaces, { pathname }), pathname)
    assert.notEqual(signInDestination({ id: 1 }, [{ role: 'teacher' }], { pathname }), pathname)
  }
})
test('shell styles provide tablet drawer, stacking, semantic surfaces and reduced motion', async () => {
  const css = await readFile(new URL('../src/styles/institution-workspace.css', import.meta.url), 'utf8')
  postcss.parse(css)
  for (const rule of ['max-width: 1023px','max-width: 700px','focus-visible','prefers-reduced-motion','border-inline-start','var(--surface)']) assert.ok(css.includes(rule), rule)
  assert.doesNotMatch(css, /@import|url\(https:/)
})

test('academic empty states explain setup with real related routes and permission-aware actions', () => {
  for (const type of ['sessions', 'periods', 'classes', 'assignments', 'enrolments']) {
    const html = render(AcademicEmptyState, { type, canManage: true })
    assert.match(html, /academic-empty-copy/)
    assert.match(html, /<small>[^<]+<\/small>/)
    assert.match(html, /<button/)
    if (type !== 'sessions') assert.match(html, /href="\/app\//)
    const readonly = render(AcademicEmptyState, { type, canManage: false })
    assert.doesNotMatch(readonly, /<button|href=/)
    assert.match(readonly, /institution administrator/)
    const arabic = render(AcademicEmptyState, { type, canManage: true, t: (english, translated) => translated })
    assert.match(arabic, /[\u0600-\u06ff]/)
  }
})

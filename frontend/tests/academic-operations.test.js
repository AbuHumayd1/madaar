import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'

const server = await createServer({
  configLoader: 'runner',
  server: { middlewareMode: true, hmr: false },
  appType: 'custom',
  optimizeDeps: { noDiscovery: true, include: [] },
  plugins: [{
    name: 'academic-operations-context-fixtures',
    enforce: 'pre',
    resolveId(id) {
      if (id.endsWith('/context/WorkspaceContext.jsx')) return '\0operations-workspace-context'
      if (id.endsWith('/context/LanguageModeContext.jsx')) return '\0operations-language-context'
    },
    load(id) {
      if (id === '\0operations-workspace-context') return 'export function useWorkspace() { return globalThis.__academicOperationsWorkspace }'
      if (id === '\0operations-language-context') return 'export function useLanguageMode() { return { label: (en, ar) => globalThis.__academicOperationsArabic ? ar : en } }'
    },
  }],
})

const operations = await server.ssrLoadModule('/src/services/academicOperations.js')
const { canAccessStaffCapability, canAccessWorkspaceCapability } = await server.ssrLoadModule('/src/utils/staffCapabilities.js')
const { navigationForWorkspace } = await server.ssrLoadModule('/src/utils/workspaceNavigation.js')
const { default: TimetablePage } = await server.ssrLoadModule('/src/pages/staff/TimetablePage.jsx')
const { default: AttendancePage } = await server.ssrLoadModule('/src/pages/staff/AttendancePage.jsx')
const { default: OperationsOverviewPage } = await server.ssrLoadModule('/src/pages/staff/OperationsOverviewPage.jsx')
await server.close()

test('administrator attendance overview keeps institution scope and validates its response', async () => {
  const calls = []
  const request = async path => {
    calls.push(path)
    return { institution: 6, session: 9, attendance_date: '2026-10-12', summary: {}, groups: [] }
  }
  const data = await operations.loadAttendanceOverview(6, {
    session: '9', date: '2026-10-12', group: '', teacher: '4', subject: '7',
  }, request)
  assert.deepEqual(data.groups, [])
  assert.match(calls[0], /institution=6/)
  assert.match(calls[0], /teacher=4/)
  assert.match(calls[0], /subject=7/)
  await assert.rejects(operations.loadAttendanceOverview(6, {}, async () => ({
    institution: 99, groups: [],
  })), /Workspace context changed/)
  await assert.rejects(operations.loadAttendanceOverview(6, {}, async () => ({
    institution: 6, groups: null,
  })), /could not be confirmed/)
})

test('timetable loaders keep request and response data within the selected institution', async () => {
  const calls = []
  const request = async path => {
    calls.push(path)
    if (path.includes('options/')) return {
      institution: 7, today: '2026-10-12', session: 8, period: 9,
      sessions: [{ id: 8, name: 'Current session' }], periods: [{ id: 9, name: 'Term 1' }],
      groups: [], assignments: [],
    }
    if (path.includes('timetables/')) return { results: [{ id: 10, institution: 7, session: 8, period: 9 }], next: null }
    return { results: [{ id: 11, institution: 7, timetable: 10 }], next: null }
  }
  const data = await operations.loadTimetableData(7, null, request)
  assert.equal(data.timetables[0].id, 10)
  assert.equal(data.slots[0].timetable, 10)
  assert.ok(calls.every(path => path.includes('institution=7')))
  assert.ok(calls.slice(1).every(path => path.includes('session=8')))

  await assert.rejects(operations.loadTimetableData(7, null, async path => {
    if (path.includes('options/')) return {
      institution: 7, session: 8, periods: [], sessions: [], groups: [], assignments: [],
    }
    return { results: [{ id: 1, institution: 99 }], next: null }
  }), /Workspace context changed/)
})

test('timetable edits retain selected institution scope', async () => {
  const calls = []
  await operations.updateTimetable(7, 10, { name: 'Updated timetable', is_active: false }, async (path, options) => {
    calls.push({ path, options })
    return { id: 10, institution: 7, name: 'Updated timetable', is_active: false }
  })
  assert.deepEqual(calls, [{
    path: 'academic-operations/timetables/10/?institution=7',
    options: { method: 'PATCH', body: { name: 'Updated timetable', is_active: false } },
  }])
  await operations.updateTimetableSlot(7, 11, { day_of_week: 2, start_time: '10:00', end_time: '11:00' }, async (path, options) => {
    calls.push({ path, options })
  })
  assert.deepEqual(calls[1], {
    path: 'academic-operations/slots/11/?institution=7',
    options: { method: 'PATCH', body: { day_of_week: 2, start_time: '10:00', end_time: '11:00' } },
  })
})

test('attendance operations validate tenant responses and submit only caller-selected statuses', async () => {
  const calls = []
  const request = async (path, options = {}) => {
    calls.push({ path, options })
    if (options.method === 'POST') return { institution: 4, learners: [], summary: {} }
    return { institution: 4, learners: [{ candidate: 2, status: null }] }
  }
  await operations.loadAttendanceRegister(4, { group: 3, session: 5, date: '2026-10-12' }, request)
  await operations.saveAttendanceRegister(4, {
    group: '3', session: '5', period: '', attendance_date: '2026-10-12',
    records: [{ candidate: 2, status: 'present', note: '' }],
  }, request)
  assert.match(calls[0].path, /group=3/)
  assert.match(calls[0].path, /date=2026-10-12/)
  assert.deepEqual(calls[1].options.body, {
    group: 3, session: 5, period: null, attendance_date: '2026-10-12',
    records: [{ candidate: 2, status: 'present', note: '' }],
  })
  await assert.rejects(operations.loadAttendanceRegister(4, {}, async () => ({ institution: 8, learners: [] })), /Workspace context changed/)
})

test('routes and navigation expose operational pages only to supported roles and modes', async () => {
  for (const role of ['platform_admin', 'institution_admin', 'teacher']) {
    assert.equal(canAccessStaffCapability(role, 'timetable'), true)
    assert.equal(canAccessStaffCapability(role, 'attendance'), true)
    assert.equal(canAccessStaffCapability(role, 'operations'), true)
  }
  assert.equal(canAccessStaffCapability('examiner', 'timetable'), false)
  assert.equal(canAccessStaffCapability('examiner', 'attendance'), false)
  assert.equal(canAccessWorkspaceCapability('institution_admin', 'attendance', 'managed_exam'), false)
  const teacherPaths = navigationForWorkspace('teacher', 'institution_workspace').flatMap(group => group.items.map(item => item[0]))
  assert.ok(!teacherPaths.includes('/app/operations'))
  assert.ok(teacherPaths.includes('/app'))
  assert.ok(teacherPaths.includes('/app/timetable'))
  assert.ok(teacherPaths.includes('/app/attendance'))
  assert.ok(!teacherPaths.includes('/app/students'))
  assert.ok(!teacherPaths.includes('/app/staff'))
  assert.ok(!teacherPaths.includes('/app/settings'))
  const teacherGroups = navigationForWorkspace('teacher', 'institution_workspace')
  assert.ok(teacherGroups.find(group => group.id === 'teacher').items.some(item => item[0] === '/app/attendance'))
  assert.deepEqual(teacherGroups.find(group => group.id === 'teacher').items[0].slice(1, 3), ['My Teaching Day', 'يوم التدريس'])
  const restrictedPaths = navigationForWorkspace('teacher', 'institution_workspace', {
    timetable: { allowed: true }, attendance: { allowed: false },
  }).flatMap(group => group.items.map(item => item[0]))
  assert.ok(restrictedPaths.includes('/app/timetable'))
  assert.ok(!restrictedPaths.includes('/app/attendance'))
  const managedPaths = navigationForWorkspace('institution_admin', 'managed_exam').flatMap(group => group.items.map(item => item[0]))
  assert.ok(!managedPaths.includes('/app/timetable'))
  assert.ok(!managedPaths.includes('/app/attendance'))

  const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /<OperationsOverviewPage \/>/)
  assert.match(app, /if \(currentRole === 'teacher'\) return <OperationsOverviewPage \/>/)
  assert.match(app, /<TimetablePage \/>/)
  assert.match(app, /<AttendancePage \/>/)
  assert.match(app, /\['operations', 'Daily Operations', 'operations'\]/)
  assert.match(app, /<WorkspaceDashboardPage \/>/)
})

test('operational screens use theme tokens, visible focus, RTL-safe layout and mobile overflow containment', async () => {
  const css = await readFile(new URL('../src/pages/staff/academic-operations.css', import.meta.url), 'utf8')
  assert.match(css, /var\(--surface\)/)
  assert.match(css, /var\(--input-bg\)/)
  assert.match(css, /focus-visible/)
  assert.match(css, /overflow-x:\s*auto/)
  assert.match(css, /max-width:\s*640px/)
  assert.match(css, /border-inline-start/)
})

test('teacher mobile layout hooks do not change administrator screens or selectors', () => {
  const render = Page => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(Page)))
  globalThis.__academicOperationsWorkspace = { currentRole: 'teacher', currentWorkspace: { institution: { id: 7 } } }
  globalThis.__academicOperationsArabic = false
  for (const Page of [AttendancePage, TimetablePage]) {
    const html = render(Page)
    assert.match(html, /teacher-mobile-operations/)
    assert.match(html, /Academic session/)
    assert.match(html, /Academic period/)
    assert.doesNotMatch(html, /<form/)
  }
  const attendance = render(AttendancePage)
  assert.match(attendance, /Class \/ cohort/)
  assert.match(attendance, /type="date"/)
  globalThis.__academicOperationsWorkspace.currentRole = 'institution_admin'
  for (const Page of [AttendancePage, TimetablePage]) assert.doesNotMatch(render(Page), /teacher-mobile-operations/)
})

test('teacher mobile filters override shell flex layout with shrinkable grid tracks', async () => {
  const css = await readFile(new URL('../src/pages/staff/academic-operations.css', import.meta.url), 'utf8')
  assert.match(css, /\.institutional-shell \.teacher-mobile-operations > \.academic-operations__heading\s*\{\s*display: grid/)
  assert.match(css, /grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/)
  assert.match(css, /@media \(max-width: 480px\)/)
  assert.match(css, /input\[type="date"\]/)
  assert.match(css, /min-inline-size: 0/)
  assert.match(css, /max-inline-size: 100%/)
})

test('operational pages render accessible loading states and localized headings', () => {
  globalThis.__academicOperationsWorkspace = {
    currentRole: 'institution_admin',
    currentWorkspace: { institution: { id: 7, name: 'Test school' } },
  }
  globalThis.__academicOperationsArabic = false
  const render = Page => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(Page)))
  assert.match(render(TimetablePage), /<h1>Timetable<\/h1>/)
  assert.match(render(TimetablePage), /Timetables and cancelled lessons are retained/)
  assert.match(render(AttendancePage), /<h1>Attendance<\/h1>/)
  assert.match(render(AttendancePage), /Attendance is historical data and is not deletable/)
  assert.match(render(OperationsOverviewPage), /<h1>Daily operations<\/h1>/)
  assert.match(render(AttendancePage), /role="status"/)

  globalThis.__academicOperationsArabic = true
  assert.match(render(TimetablePage), /<h1>الجدول الدراسي<\/h1>/)
  assert.match(render(AttendancePage), /<h1>الحضور<\/h1>/)
  delete globalThis.__academicOperationsWorkspace
  delete globalThis.__academicOperationsArabic
})

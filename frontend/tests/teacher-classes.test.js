import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { attendanceClass } from '../src/utils/attendanceSelection.js'
import { navigationForWorkspace, workspaceNavigation } from '../src/utils/workspaceNavigation.js'

const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { loadTeacherClasses } = await server.ssrLoadModule('/src/services/teacherClasses.js')
const { TeacherClassesView } = await server.ssrLoadModule('/src/pages/staff/TeacherClassesPage.jsx')
await server.close()

test('teacher navigation is dedicated while administrator groups and role switching remain intact', () => {
  const snapshot = JSON.stringify(workspaceNavigation)
  const teacher = navigationForWorkspace('teacher', 'full_workspace').flatMap(group => group.items)
  assert.deepEqual(teacher.map(row => row[1]), ['My Teaching Day', 'My Classes', 'My Timetable', 'Attendance', 'Assessments', 'Assessment Insights', 'Teaching & Learning', 'Account & Settings'])
  assert.equal(teacher.at(-1)[0], '/account/password')
  const admin = navigationForWorkspace('institution_admin', 'full_workspace').flatMap(group => group.items)
  assert.ok(admin.some(row => row[0] === '/app/staff'))
  assert.ok(admin.some(row => row[0] === '/app/settings'))
  assert.ok(!teacher.some(row => row[0] === '/app/settings'))
  assert.equal(JSON.stringify(workspaceNavigation), snapshot)
  const denied = navigationForWorkspace('teacher', 'full_workspace', {}).flatMap(group => group.items)
  assert.ok(!denied.some(row => row[0] === '/app/attendance'))
})

test('attendance selection requires choice for multiple classes and rejects invalid previous/context IDs', () => {
  const groups = [{ id: 2 }, { id: 3 }]
  assert.equal(attendanceClass(groups, ''), '')
  assert.equal(attendanceClass([{ id: 2 }], ''), '2')
  assert.equal(attendanceClass(groups, '', '3'), '3')
  assert.equal(attendanceClass(groups, '', '99'), '')
  assert.equal(attendanceClass(groups, '99'), '')
  assert.equal(attendanceClass([{ id: 4 }, { id: 5 }], '2'), '')
  assert.equal(attendanceClass(groups, '2', '3'), '2')
  assert.equal(attendanceClass([{ id: 2 }], '', '', true), '')
})

const fixtures = {
  classes: [{ id: 1, institution: 7, name: 'Class A', code: 'A', is_active: true }, { id: 2, institution: 7, name: 'Unassigned', is_active: true }],
  sessions: [{ id: 8, institution: 7, name: '2026', status: 'active' }],
  assignments: [{ id: 5, institution: 7, group: 1, session: 8, subject: 2, subject_name: 'Science', period: null, is_active: true }],
  enrolments: [{ id: 3, institution: 7, group: 1, session: 8, candidate: 9, period: 2, status: 'active' }, { id: 4, institution: 7, group: 1, session: 8, candidate: 9, period: 3, status: 'active' }],
}
const request = async path => { assert.match(path, /institution=7/); return fixtures[path.split('/')[1]] }
test('class loader joins authorised scope and deduplicates learners without school-wide counts', async () => {
  const rows = await loadTeacherClasses(7, request)
  assert.equal(rows.length, 1)
  assert.equal(rows[0].group.name, 'Class A')
  assert.equal(rows[0].learnerCount, 1)
  await assert.rejects(loadTeacherClasses(7, async () => [{ id: 1, institution: 99 }]), /context could not be confirmed/)
})
test('class page has real links and honest loading, error and empty states', async () => {
  const rows = await loadTeacherClasses(7, request)
  const render = props => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(TeacherClassesView, props)))
  const html = render({ rows, capabilities: { attendance: { allowed: true }, timetable: { allowed: true } } })
  assert.match(html, /Science/)
  assert.match(html, /href="\/app\/attendance\?session=8&amp;group=1"/)
  assert.match(html, /href="\/app\/timetable"/)
  assert.doesNotMatch(html, /Unassigned|Create class|Register student|curriculum|coursework/)
  assert.match(render({ loading: true, rows }), /role="status"/)
  assert.doesNotMatch(render({ loading: true, rows }), /Class A/)
  assert.match(render({ error: new Error(), rows }), /role="alert"/)
  assert.match(render({ rows: [] }), /No active classes/)
})

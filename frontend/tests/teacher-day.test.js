import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'

const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { TeacherDay } = await server.ssrLoadModule('/src/pages/staff/TeacherDay.jsx')
await server.close()
const capabilities = { attendance: { allowed: true }, timetable: { allowed: true } }
const data = {
  today: '2026-11-04', timezone: 'Africa/Lagos', academic_session: { name: '2026/2027' }, academic_period: { name: 'Term 1' },
  active_classes: 2, active_students: 17, active_staff: 999,
  lessons: [{ id: 2, subject: 'Science', group: 'Class B', start_time: '11:00:00', end_time: '12:00:00', room: 'Room 2' },
    { id: 1, subject: 'Arabic', group: 'Class A', start_time: '09:00:00', end_time: '10:00:00', room: '' }],
  attendance: { totals: { recorded: 8, enrolled: 17 }, groups: [{ group: 1, group_name: 'Class A', recorded: 8, enrolled: 17, unrecorded: 9, absent: 1, attendance_rate: 87.5 }] },
  upcoming_assessments: [{ id: 7, title: 'Science quiz', group: 'Class B', subject: 'Science', start_at: '2026-11-05T09:00:00Z' }],
}
const render = props => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(TeacherDay, { data, capabilities, ...props })))

test('teacher home leads with chronological lessons and real teaching context', () => {
  const html = render()
  assert.match(html, /My teaching day/)
  assert.match(html, /dateTime="2026-11-04"/i)
  assert.match(html, /2026\/2027.*Term 1/)
  assert.ok(html.indexOf('Arabic') < html.indexOf('Science'))
  assert.ok(html.indexOf('Today’s lessons') < html.indexOf('Quick actions'))
  assert.ok(html.indexOf('Quick actions') < html.indexOf('Needs attention'))
  assert.ok(html.indexOf('Needs attention') < html.indexOf('At a glance'))
  assert.match(html, /Room 2/)
  assert.doesNotMatch(html, /Active staff|999|INSTITUTION OVERVIEW/)
})

test('actions use only existing authorised destinations and assessment detail', () => {
  const html = render()
  for (const path of ['/app/attendance', '/app/timetable', '/app/exams', '/app/exams/7']) assert.ok(html.includes(`href="${path}"`))
  assert.match(html, /Take attendance/)
  assert.doesNotMatch(html, /href="\/app\/(staff|settings|students|curriculum|coursework|lessons|submissions)/)
  const denied = render({ capabilities: { attendance: { allowed: false }, timetable: { allowed: false } } })
  assert.doesNotMatch(denied, /href="\/app\/(attendance|timetable)"/)
})

test('empty data does not fabricate lessons, queues or zero learners', () => {
  const html = render({ data: { ...data, lessons: [], upcoming_assessments: [], attendance: null, active_students: null } })
  assert.match(html, /No scheduled lessons today/)
  assert.match(html, /No upcoming assessments are scheduled/)
  assert.match(html, /Attendance is unavailable/)
  assert.doesNotMatch(html, /marking queue|pending assignments|Plan lesson|Create coursework/)
})

test('loading and error states hide stale task data and offer retry', () => {
  const loading = render({ loading: true })
  assert.match(loading, /role="status"/)
  assert.doesNotMatch(loading, /Science quiz|Class A|href="\/app\/attendance"/)
  const error = render({ error: 'Unable to load today.' })
  assert.match(error, /role="alert"/)
  assert.match(error, /Try again/)
  assert.doesNotMatch(error, /Science quiz|Class A/)
})

test('attendance completion and zero-enrolment states remain explicit', () => {
  assert.match(render(), /Incomplete/)
  const html = render({ data: { ...data, attendance: { totals: { recorded: 0, enrolled: 0 }, groups: [{ group: 1, group_name: 'Empty class', recorded: 0, enrolled: 0, absent: 0, unrecorded: 0 }] } } })
  assert.match(html, /No enrolled learners/)
  assert.doesNotMatch(html, />Complete</)
})

test('responsive and focus styles are isolated to teacher page', async () => {
  const css = await readFile(new URL('../src/pages/staff/teacher-day.css', import.meta.url), 'utf8')
  assert.match(css, /@media \(max-width: 900px\)/)
  assert.match(css, /@media \(max-width: 600px\)/)
  assert.match(css, /:focus-visible/)
  assert.match(css, /\.teacher-day__empty \{ padding-block: \.5rem/)
  assert.match(css, /\.teacher-day__actions > p \{ display: none/)
  assert.match(css, /border-inline-start/)
  assert.doesNotMatch(css, /\.staff-content|\.academic-operations|\.student-/)
  const page = await readFile(new URL('../src/pages/staff/OperationsOverviewPage.jsx', import.meta.url), 'utf8')
  assert.match(page, /if \(isTeacher\) return <TeacherDay/)
  assert.match(page, /loadOperationsDashboard\(institutionId, undefined, controller.signal\)/)
})

test('teacher assessment mobile refinements are role scoped and preserve touch controls', async () => {
  const page = await readFile(new URL('../src/pages/staff/ExamsPage.jsx', import.meta.url), 'utf8')
  const css = await readFile(new URL('../src/pages/staff/teacher-assessments.css', import.meta.url), 'utf8')
  assert.match(page, /currentRole === 'teacher' \? ' teacher-assessments' : ''/)
  assert.match(css, /@media \(max-width: 800px\)/)
  assert.match(css, /\.teacher-assessments > \.workspace-toolbar/)
  assert.match(css, /grid-template-columns: minmax\(0,1fr\) auto/)
  assert.match(css, /min-height: 44px/)
  assert.match(css, /font-size: 1rem/)
  assert.doesNotMatch(css, /overflow-x: hidden|\.student-|\.quick-exam/)
})

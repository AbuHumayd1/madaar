import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'
const source = name => readFile(new URL('../src/' + name, import.meta.url), 'utf8')

test('workspace appearance is loaded with valid CSS and scoped outside exam-taking', async () => {
  const css = await source('styles/workspace-polish.css')
  postcss.parse(css)
  const entry = await source('main.jsx')
  assert.ok(entry.includes("import './styles/workspace-polish.css'"))
  for (const key of ['.institutional-shell','.platform-board','.student-layout:not(.student-layout--exam)', '[data-theme="dark"]','focus-visible','aria-invalid="true"','input:not([type="checkbox"])','border-block-end: 2px solid var(--work-field-line)']) assert.ok(css.includes(key), key)
  assert.doesNotMatch(css, /@import|url\(https?:/)
})

test('actual setup navigation actions have visible treatment without changing destinations', async () => {
  for (const [name, fragments] of [
    ['pages/staff/ExamFormPage.jsx', ['work-action-link work-back-link', 'section=questions','section=candidates']],
    ['pages/staff/SubjectsPage.jsx', ['className="work-action-link" to="/app/subjects"', 'Create a subject']],
    ['pages/staff/ExamDetailPage.jsx', ['className="work-action-link work-back-link" to="/app/exams"']],
    ['pages/staff/ExamAccess.jsx', ['className="work-action-link" to="?section=candidates"']],
    ['pages/platform/PlatformPages.jsx', ['className="work-action-link work-back-link" to="/platform/clients"']],
    ['pages/student/StudentDashboardPage.jsx', ['className="work-action-link" to="/student/exams']]
  ]) {
    const text = await source(name)
    for (const fragment of fragments) assert.ok(text.includes(fragment), name + ': ' + fragment)
  }
})

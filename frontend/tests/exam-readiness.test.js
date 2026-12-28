import {test} from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {navigationForWorkspace} from '../src/utils/workspaceNavigation.js'
const has=(role,mode,caps)=>navigationForWorkspace(role,mode,caps).some(g=>g.items.some(i=>i[0]==='/app/exam-readiness'))
const granted={external_exam_readiness:{allowed:true}}
test('readiness navigation requires explicit entitlement and staff role',()=>{
  assert.equal(has('institution_admin','full',granted),true)
  assert.equal(has('examiner','full',granted),true)
  assert.equal(has('teacher','full',granted),false)
  assert.equal(has('institution_admin','managed_exam',granted),false)
  assert.equal(has('institution_admin','full',{}),false)
})
test('readiness uses the established exam entry route and no direct launch bypass',()=>{
  const source=fs.readFileSync(new URL('../src/pages/readiness/ExamReadinessPage.jsx',import.meta.url),'utf8')
  assert.ok(source.includes('/student/exams?exam='))
  assert.ok(source.includes('candidate/me/exams/'))
  assert.ok(!source.includes('startAttempt('))
})
test('student readiness availability is checked only outside active exams',()=>{
  const layout=fs.readFileSync(new URL('../src/layouts/StudentLayout.jsx',import.meta.url),'utf8')
  assert.ok(layout.includes('useReadinessAccess(!examMode)'))
  assert.ok(layout.includes('readiness={readiness}'))
})

test('advanced resources are mounted inside the entitled readiness pages',()=>{
  const page=fs.readFileSync(new URL('../src/pages/readiness/ExamReadinessPage.jsx',import.meta.url),'utf8')
  const source=fs.readFileSync(new URL('../src/pages/readiness/ReadinessExtensions.jsx',import.meta.url),'utf8')
  assert.ok(page.includes('<ReadinessExtensions staff={true}'))
  assert.ok(page.includes('<ReadinessExtensions staff={false}'))
  assert.ok(source.includes("cache:'no-store'"))
  assert.ok(source.includes('controller.abort()'))
  assert.ok(source.includes('/student/exams?exam='))
  assert.ok(!source.includes('startAttempt('))
})
test('syllabus editor requires source confirmation and mocks retain ordered independent papers',()=>{
  const source=fs.readFileSync(new URL('../src/pages/readiness/ReadinessExtensions.jsx',import.meta.url),'utf8')
  assert.ok(source.includes('confirmed_source:confirmed'))
  assert.ok(source.includes('profile_ids:chosen.map(p=>p.id)'))
  assert.ok(source.includes('row.complete&&'))
  assert.ok(source.includes('rel="noopener noreferrer"'))
})

test('NBAIS is selectable for staff and learners without claiming official formats',()=>{
  const page=fs.readFileSync(new URL('../src/pages/readiness/ExamReadinessPage.jsx',import.meta.url),'utf8')
  const extensions=fs.readFileSync(new URL('../src/pages/readiness/ReadinessExtensions.jsx',import.meta.url),'utf8')
  assert.ok(page.includes("'nbais'"))
  assert.ok(extensions.includes("'nbais'"))
  assert.ok(extensions.includes('written and oral recitation assessments are not graded here'))
})

test('NBAIS historical paper list is separate from official current syllabus mappings',()=>{
  const source=fs.readFileSync(new URL('../src/pages/readiness/ReadinessExtensions.jsx',import.meta.url),'utf8')
  assert.ok(source.includes('nbais_historical'))
  assert.ok(source.includes('Past schedule only. Confirm current subjects, paper types and durations'))
  assert.ok(source.includes('Open 2024 timetable'))
})

test('NBAIS provisional editor keeps historical paper names separate from local topics',()=>{
  const source=fs.readFileSync(new URL('../src/pages/readiness/ReadinessExtensions.jsx',import.meta.url),'utf8')
  assert.ok(source.includes('Use 2024 provisional reference'))
  assert.ok(source.includes('Use existing local topics'))
  assert.ok(source.includes("reviewed&&!provisional?'reviewed_complete':'local'"))
})

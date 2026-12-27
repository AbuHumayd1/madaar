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

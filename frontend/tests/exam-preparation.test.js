import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

const server = await createServer({server:{middlewareMode:true,hmr:false},appType:'custom',optimizeDeps:{noDiscovery:true,include:[]}})
const {canApproveAndSchedule,ExamSections}=await server.ssrLoadModule('/src/pages/staff/ExamDetailPage.jsx')
const {DeliveryChoice,ExamFields}=await server.ssrLoadModule('/src/pages/staff/ExamFormPage.jsx')
const {suggestExamCode}=await server.ssrLoadModule('/src/pages/staff/ExamAccess.jsx')
await server.close()
const t=value=>value
const render=(Component,props)=>renderToStaticMarkup(React.createElement(MemoryRouter,null,React.createElement(Component,{t,...props})))
const draft={status:'draft',question_count:10,start_at:'2099-01-01T09:00:00Z',end_at:'2099-01-01T10:00:00Z',candidate_access:'access_code',delivery_mode:'quick_exam',quick_access_configured:true,has_attempt_history:false}

test('explicit shortcut is restricted to authorised, prepared, unstarted exams',()=>{
  assert.equal(canApproveAndSchedule(true,draft),true)
  assert.equal(canApproveAndSchedule(true,{...draft,status:'review'}),true)
  assert.equal(canApproveAndSchedule(false,draft),false)
  for(const changes of [{has_attempt_history:true},{quick_access_configured:false},{question_count:0},{end_at:null},{status:'scheduled'},{status:'approved'},{candidate_access:'assigned_group',group:null}]) assert.equal(canApproveAndSchedule(true,{...draft,...changes}),false)
})
test('guided preparation presents questions, candidates, access then review; no unauthorized access',()=>{
  const markup=render(ExamSections,{guided:true,administrator:true,section:'questions'})
  const routes=['questions','candidates','access','overview'].map(section=>markup.indexOf('section='+section))
  assert.ok(routes.every((value,index)=>index===0||value>routes[index-1]))
  assert.match(markup,/Review &amp; schedule/)
  assert.doesNotMatch(render(ExamSections,{guided:true,administrator:false,section:'questions'}),/section=access/)
})
test('single create screen preserves a conscious immutable delivery choice',()=>{
  const markup=render(DeliveryChoice,{delivery:'quick_exam',onChoose(){}})
  assert.equal((markup.match(/type="radio"/g)||[]).length,2)
  assert.match(markup,/Delivery method is fixed when the exam is created/)
  assert.match(markup,/checked=""/)
})
test('advanced settings are collapsed but preserve every existing control',()=>{
  const markup=render(ExamFields,{compact:true,values:{title:'Example',subject:9},options:{subjects:[{id:9,name:'Islamic Studies'}],groups:[],choices:{}},onChange(){}})
  assert.match(markup,/name="title"/)
  assert.match(markup,/<details class="exam-wide exam-advanced">/)
  for(const name of ['description','attempt_limit','pass_mark','security_level'])assert.match(markup,new RegExp('name="'+name+'"'))
  assert.match(markup,/id="result-availability"/)
})
test('generated optional exam code uses permitted ASCII format',()=>{const code=suggestExamCode();if(globalThis.crypto?.getRandomValues)assert.match(code,/^EXAM-[0-9A-F]{8}$/);else assert.equal(code,'')})

import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

const server=await createServer({configLoader:'runner',server:{middlewareMode:true,hmr:false},appType:'custom',optimizeDeps:{noDiscovery:true,include:[]}})
const { suggestSubjectCode, canCreateExamSubject, createExamSubject }=await server.ssrLoadModule('/src/pages/staff/ExamSubjectDialog.jsx')
const { ExamFields }=await server.ssrLoadModule('/src/pages/staff/ExamFormPage.jsx')
await server.close()
test('a single subject name suggests a bounded unique code, including Arabic and collisions',()=>{
  assert.equal(suggestSubjectCode('Islamic Studies'),'ISLAMIC-STUDIES')
  assert.equal(suggestSubjectCode('Islamic Studies',[{code:'islamic-studies'},{code:'ISLAMIC-STUDIES-2'}]),'ISLAMIC-STUDIES-3')
  assert.equal(suggestSubjectCode('العلوم الإسلامية'),'العلوم-الإسلامية')
  assert.ok(suggestSubjectCode('A'.repeat(160)).length<=64)
})
test('subject creation respects institution and platform roles, plan and managed-client restrictions',()=>{
  const full={workspace_mode:'full_workspace'}
  const managed={workspace_mode:'managed_exam'}
  for(const role of ['teacher','examiner','candidate',undefined])assert.equal(canCreateExamSubject(role,full),false)
  assert.equal(canCreateExamSubject('institution_admin',full),true)
  assert.equal(canCreateExamSubject('platform_admin',managed),true)
  assert.equal(canCreateExamSubject('institution_admin',managed),false)
  assert.equal(canCreateExamSubject('institution_admin',{...full,access:{capabilities:{institution_core:{allowed:false}}}}),false)
})
test('create uses the existing authorized endpoint and verifies returned subject and tenant',async()=>{
  const calls=[]
  const subject={id:2,institution:7,name:'General Knowledge',code:'GENERAL-KNOWLEDGE',is_active:true}
  const req={institutionId:7,name:' General Knowledge ',code:'GENERAL-KNOWLEDGE'}
  assert.deepEqual(await createExamSubject({...req,request:async(...args)=>{calls.push(args);return subject}}),subject)
  assert.equal(calls[0][0],'subjects/?institution=7')
  assert.deepEqual(calls[0][1].body,{institution:7,name:'General Knowledge',code:'GENERAL-KNOWLEDGE'})
  assert.equal(calls[0][1].method,'POST')
  for(const bad of [{...subject,institution:8},{...subject,id:0},{...subject,is_active:false}])await assert.rejects(createExamSubject({...req,request:async()=>bad}),/could not be confirmed/)
  await assert.rejects(createExamSubject({...req,name:'   ',request:async()=>{throw new Error('must not request')}}),/Invalid subject/)
})
test('duplicate failure, connection failure and aborted response never silently create a second subject',async()=>{
  let calls=0
  const duplicate=Object.assign(new Error('Duplicate'),{status:400,data:{name:['Already exists.']}})
  const args={institutionId:7,name:'Science',code:'SCI'}
  await assert.rejects(createExamSubject({...args,request:async()=>{calls++;throw duplicate}}),e=>e===duplicate)
  assert.equal(calls,1)
  const preaborted=new AbortController();preaborted.abort()
  await assert.rejects(createExamSubject({...args,signal:preaborted.signal,request:async()=>{throw new Error('must not request')}}),e=>e.name==='AbortError')
  const c=new AbortController()
  await assert.rejects(createExamSubject({...args,signal:c.signal,request:async()=>{c.abort();return {id:2,institution:7,name:'Science',code:'SCI',is_active:true}}}),e=>e.name==='AbortError')
})
test('existing subjects can be selected and locked subjects never offer creation',()=>{
  const props={values:{subject:2},options:{subjects:[{id:2,name:'Science',code:'SCI'}],choices:{},groups:[]},t:v=>v,onChange(){},onCreateSubject(){}}
  const render=x=>renderToStaticMarkup(React.createElement(MemoryRouter,null,React.createElement(ExamFields,x)))
  const html=render(props)
  assert.match(html,/Science \(SCI\)/)
  assert.match(html,/Create a subject/)
  assert.doesNotMatch(render({...props,subjectLocked:true}),/Create a subject/)
})

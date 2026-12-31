import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { createServer } from 'vite'

async function controller(run) {
  const fixture = { cells: [], calls: [], options: { subjects: [], groups: [], choices: {} } }
  globalThis.__examDelivery = fixture
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
    name: 'exam-delivery-controller', enforce: 'pre',
    resolveId(id) { if (id.startsWith('delivery-fixture-')) return '\0' + id },
    load(id) {
      if (id === '\0delivery-fixture-hooks') return `export * from 'react';
        export function useState(initial) { const f=globalThis.__examDelivery,i=f.cursor++;if(!(i in f.cells))f.cells[i]=initial;return[f.cells[i],next=>f.cells[i]=typeof next==='function'?next(f.cells[i]):next] }
        export function useRef(initial) { const f=globalThis.__examDelivery,i=f.cursor++;if(!(i in f.cells))f.cells[i]={current:initial};return f.cells[i] }
        export function useEffect() {}`
      if (id === '\0delivery-fixture-router') return `export { Link } from 'react-router-dom';export function useLocation(){return {hash:''}};export function useNavigate(){return (...args)=>globalThis.__examDelivery.navigation=args}`
      if (id === '\0delivery-fixture-read') return `export * from '/src/pages/staff/exam-ui.jsx';export function useExamCopy(){return {t:v=>v,direction:'ltr'}};export function useOwnerRead(){const f=globalThis.__examDelivery;return {data:{options:f.options,exam:f.exam}}}`
      if (id === '\0delivery-fixture-service') return `export * from '/src/services/assessments.js';export async function examRequest(institution,path,options){const f=globalThis.__examDelivery;f.calls.push({institution,path,options});if(f.failure)throw f.failure;return {id:22}}`
    },
    transform(source, id) {
      if (id.endsWith('/src/pages/staff/ExamFormPage.jsx')) return source.replace("from 'react'", "from 'delivery-fixture-hooks'").replace("from 'react-router-dom'", "from 'delivery-fixture-router'").replace("from './exam-ui.jsx'", "from 'delivery-fixture-read'").replace("from '../../services/assessments.js'", "from 'delivery-fixture-service'")
    },
  }] })
  try {
    const { Form } = await server.ssrLoadModule('/src/pages/staff/ExamFormPage.jsx')
    function walk(node) { return node && typeof node === 'object' ? [node, ...React.Children.toArray(node.props?.children).flatMap(walk)] : [] }
    const draw = (id, canCreateSubject = false) => { fixture.cursor = 0; return walk(Form({ institutionId: 7, id, canCreateSubject })) }
    await run(fixture, draw)
  } finally { delete globalThis.__examDelivery; await server.close() }
}

function openAdvanced(nodes) {
  assert.ok(nodes.some(n => n.type?.name === 'PaperWizard'))
  nodes.find(n => n.type === 'button' && n.props.children === 'Use advanced setup').props.onClick()
}

for (const delivery of ['quick_exam', 'account_login']) {
  test(`Create starts with delivery and persists ${delivery} in the create request`, async () => controller(async (f, draw) => {
    let nodes = draw()
    const choice = nodes.find(n => n.type?.name === 'DeliveryChoice')
    assert.ok(choice)
    assert.ok(nodes.some(n => n.type?.name === 'ExamFields')); assert.ok(nodes.some(n => n.type === 'form'))
    await nodes.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
    assert.equal(f.calls.length, 0)
    choice.props.onChoose(delivery)
    if (delivery === 'quick_exam') openAdvanced(draw())
    nodes = draw()
    assert.equal(nodes.find(n => n.type?.name === 'DeliveryChoice').props.delivery, delivery)
    const fields = nodes.find(n => n.type?.name === 'ExamFields')
    fields.props.onChange('title', 'Isolated delivery fixture')
    fields.props.onChange('subject', '4')
    nodes = draw()
    await nodes.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
    assert.equal(f.calls.length, 1)
    assert.equal(f.calls[0].options.method, 'POST')
    assert.equal(f.calls[0].options.body.delivery_mode, delivery)
    assert.ok(!('candidate_access' in f.calls[0].options.body))
    assert.deepEqual(f.navigation, ['/app/exams/22?section=questions', { replace: true }])
  }))
}

test('failed creation retains the delivery decision for retry', async () => controller(async (f, draw) => {
  draw().find(n => n.type?.name === 'DeliveryChoice').props.onChoose('quick_exam')
  openAdvanced(draw())
  f.failure = { status: 400, data: { title: ['Required'] } }
  await draw().find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  const nodes = draw()
  assert.ok(nodes.some(n => n.props?.role === 'alert'))
  assert.equal(nodes.find(n => n.type?.name === 'DeliveryChoice').props.delivery, 'quick_exam')
  f.failure = null
  await nodes.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  assert.ok(f.calls.every(c => c.options.body.delivery_mode === 'quick_exam'))
}))

test('editing a saved exam does not ask for or write another delivery choice', async () => controller(async (f, draw) => {
  f.exam = { id: 22, status: 'draft', delivery_mode: 'quick_exam', candidate_access: 'access_code', subject: 4 }
  const nodes = draw(22)
  assert.ok(!nodes.some(n => n.type?.name === 'DeliveryChoice'))
  await nodes.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  assert.equal(f.calls[0].options.method, 'PATCH')
  assert.ok(!('delivery_mode' in f.calls[0].options.body))
  assert.ok(!('candidate_access' in f.calls[0].options.body))
}))

test('inline subject creation, cancellation and refresh preserve the whole unsaved Quick Exam', async () => controller(async (f, draw) => {
  let nodes = draw(undefined, true)
  nodes.find(n => n.type?.name === 'DeliveryChoice').props.onChoose('quick_exam')
  openAdvanced(draw())
  const changes = { title: 'DIC 26', start_at: '2026-12-31T10:30', end_at: '2027-01-01T00:00', duration_minutes: 60, description: 'Example description', randomize_questions: true, result_visibility: 'after_submission', result_release_mode: 'immediate' }
  for (const [key,value] of Object.entries(changes)) draw(undefined,true).find(n => n.type?.name === 'ExamFields').props.onChange(key,value)
  const open = () => draw(undefined,true).find(n => n.type?.name === 'ExamFields').props.onCreateSubject()
  const modal = () => draw(undefined,true).find(n => n.type?.name === 'ExamSubjectDialog')
  open()
  assert.ok(modal())
  await draw(undefined,true).find(n => n.type === 'form').props.onSubmit({preventDefault(){}})
  assert.equal(f.calls.length, 0)
  assert.equal(f.navigation, undefined)
  modal().props.onClose()
  assert.ok(!modal())
  open()
  modal().props.onRefreshed([{id:13,name:'Existing subject',code:'EX'}])
  assert.ok(!modal())
  assert.equal(draw(undefined,true).find(n => n.type?.name === 'ExamFields').props.options.subjects[0].id,13)
  open()
  modal().props.onCreated({id:14,name:'General Knowledge',code:'GK',institution:7,is_active:true})
  nodes = draw(undefined,true)
  assert.ok(!modal())
  const fields = nodes.find(n => n.type?.name === 'ExamFields').props
  assert.equal(fields.values.subject, '14')
  for (const [key,value] of Object.entries(changes)) assert.equal(fields.values[key],value,key)
  assert.equal(nodes.find(n=>n.type?.name==='DeliveryChoice').props.delivery,'quick_exam')
  assert.deepEqual(fields.options.subjects.map(s=>s.id),[13,14])
  assert.equal(f.navigation,undefined)
  await nodes.find(n=>n.type==='form').props.onSubmit({preventDefault(){}})
  assert.equal(f.calls.length,1)
  assert.equal(f.calls[0].options.body.subject,14)
  assert.equal(f.calls[0].options.body.delivery_mode,'quick_exam')
  assert.equal(f.calls[0].options.body.title,'DIC 26')
  assert.equal(f.calls[0].options.body.randomize_questions,true)
}))

test('a combined exam needs neither a subject nor a manually entered name', async () => controller(async (f, draw) => {
  draw().find(n=>n.type?.name==='DeliveryChoice').props.onChoose('quick_exam')
  openAdvanced(draw())
  await draw().find(n=>n.type==='form').props.onSubmit({preventDefault(){}})
  assert.equal(f.calls.length,1)
  assert.equal(f.calls[0].options.body.is_combined,true)
  assert.ok(!('subject' in f.calls[0].options.body))
  assert.ok(!('title' in f.calls[0].options.body))
}))

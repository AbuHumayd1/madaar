import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer as createViteServer } from 'vite'
// These tests render server-side only; skip the client dependency pre-bundle.
const createServer = options => createViteServer({ ...options, plugins: [...(options.plugins || []), {
  name: 'ssr-only-test-server',
  configResolved(config) { config.optimizeDeps.include = []; config.optimizeDeps.noDiscovery = true },
}] })
import { canAccessWorkspaceCapability } from '../src/utils/staffCapabilities.js'
import { examCopy } from '../src/pages/staff/exam-copy.js'

const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { SubjectEmptyState, listWorkspaceSubjects } = await server.ssrLoadModule('/src/pages/staff/SubjectsPage.jsx')
const { LanguageModeProvider } = await server.ssrLoadModule('/src/context/LanguageModeContext.jsx')
const { ExamFields } = await server.ssrLoadModule('/src/pages/staff/ExamFormPage.jsx')
const { WordImportFields } = await server.ssrLoadModule('/src/pages/staff/ImportWorkflow.jsx')
const { SubjectSelector, createImportSubject } = await server.ssrLoadModule('/src/pages/staff/QuestionsPage.jsx')
await server.close()

test('exam and Word selectors distinguish legacy duplicate names by code and ID', () => {
  const subjects=[{id:8,name:'Seeroh',code:'SR-001'},{id:9,name:'Seeroh',code:'SER-101'}]
  for(const element of [
    React.createElement(ExamFields,{values:{subject:9},options:{subjects,groups:[],choices:{}},t:s=>s,onChange(){}}),
    React.createElement(WordImportFields,{subjects,t:s=>s,busy:false,mode:'embedded',onModeChange(){}}),
    React.createElement(SubjectSelector,{subjects,preview:{subject_id:9},t:s=>s,busy:false,onChange(){}}),
  ]) {
    const html=renderToStaticMarkup(React.createElement(MemoryRouter,null,element))
    assert.match(html,/Seeroh \(SR-001\)/);assert.match(html,/Seeroh \(SER-101\)/)
    assert.match(html,/value="8"/);assert.match(html,/value="9"/)
  }
})

test('inline duplicate subject rejection never silently selects or patches an import', async () => {
  const calls=[]
  const failure=Object.assign(new Error('Duplicate subject'),{status:400,data:{name:['Seeroh already exists (SER-101). Use the existing subject or edit it.']}})
  await assert.rejects(createImportSubject({preview:{revision:1,metadata:{}},institutionId:4,
    fields:{name:'Seeroh',code:'NEW'},fetch:async(path)=>{calls.push(path);throw failure}}),error=>error===failure)
  assert.deepEqual(calls,['subjects/'])
})
const render = element => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(LanguageModeProvider, null, element)))

test('empty subject state provides a direct bootstrap route', () => {
  const html = renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(SubjectEmptyState)))
  assert.match(html, /No subjects have been created for this institution yet/)
  assert.match(html, /href="\/app\/subjects"/)
})
test('independent empty state uses caller-provided Arabic localization', () => {
  const html = renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(SubjectEmptyState, { t: text => examCopy[text] || text })))
  assert.match(html, /لم تُنشأ أي مواد لهذه المؤسسة بعد/)
  assert.match(html, /إنشاء مادة/)
  assert.match(html, /href="\/app\/subjects"/)
})
test('Create Exam opens inline subject creation instead of leaving the draft', () => {
  const props = { values: {}, options: { subjects: [], groups: [], choices: {} }, t: text => text, onChange: () => {} }
  const html = render(React.createElement(ExamFields, { ...props, onCreateSubject() {} }))
  assert.match(html, /No subjects have been created/)
  assert.match(html, /<button[^>]*type="button"[^>]*aria-haspopup="dialog"[^>]*>Create a subject<\/button>/)
  assert.match(html, /name="subject"[^>]*required/)
  assert.doesNotMatch(html, /href="\/app\/subjects"/)
  const denied = render(React.createElement(ExamFields, props))
  assert.match(denied, /Ask your institution administrator/)
  assert.doesNotMatch(denied, /Create a subject|href="\/app\/subjects"/)
})
test('subject listing includes every page with explicit workspace context', async () => {
  const paths = []
  const rows = await listWorkspaceSubjects(7, undefined, async path => {
    paths.push(path)
    return paths.length === 1 ? { results: [{ id: 1, institution: 7 }], next: '/next' } : { results: [{ id: 2, institution: 7 }], next: null }
  })
  assert.deepEqual(rows.map(row => row.id), [1, 2])
  assert.deepEqual(paths, ['subjects/?institution=7&page=1', 'subjects/?institution=7&page=2'])
})
test('subject listing rejects a mismatched tenant response', async () => {
  await assert.rejects(listWorkspaceSubjects(7, undefined, async () => ({ results: [{ id: 1, institution: 8 }] })), /Workspace context changed/)
})
test('platform subject preparation preserves managed-client owner restrictions', () => {
  assert.equal(canAccessWorkspaceCapability('platform_admin', 'subjects', 'managed_exam'), true)
  assert.equal(canAccessWorkspaceCapability('institution_admin', 'subjects', 'managed_exam'), false)
  assert.equal(canAccessWorkspaceCapability('institution_admin', 'subjects', 'institution_workspace'), true)
})

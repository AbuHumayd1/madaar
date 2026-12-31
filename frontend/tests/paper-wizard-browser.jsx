// Disposable test fixture: no network requests or production records.
import React from 'react'
import { createRoot } from 'react-dom/client'
import PaperWizard from '../src/pages/staff/PaperWizard.jsx'

const camp = false
window.paperCalls = []
let attempts = 0
async function send(body) {
  window.paperCalls.push(structuredClone(body))
  if (body.action === 'preview') {
    if (atob(body.content) === 'bad') throw new Error('Unreadable paper')
    return { questions: [{ text: body.format === 'docx' ? 'First question' : 'Second question', number: 1,
      options: ['Wrong', 'Correct'], answers: body.format === 'docx' ? [0] : [], notes: [] }], warnings: [] }
  }
  if (++attempts === 1) throw new Error('Connection lost')
  return { exam: 42, title: body.title, count: body.questions.length, code: 'TEST-CODE', tickets: [] }
}
createRoot(document.getElementById('root')).render(<PaperWizard send={send} groups={camp ? [{id: 9, year: 2026, name: 'Upper'}, {id: 10, year: 2026, name: 'Lower'}] : undefined}/>)

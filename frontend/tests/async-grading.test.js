import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { GRADING_MAX_POLLS, GRADING_POLL_INTERVAL_MS, isGradingPending, startGradingPolling } from '../src/utils/gradingPolling.js'
import { quickExamTranslate } from '../src/utils/quickExamLocale.js'

function timers() {
  const pending = new Map()
  let next = 0
  return {
    pending,
    schedule(fn, delay) { assert.equal(delay, GRADING_POLL_INTERVAL_MS); pending.set(++next, fn); return next },
    cancel(id) { pending.delete(id) },
    async tick() { const [id, fn] = pending.entries().next().value; pending.delete(id); await fn() },
  }
}

test('grading polling recognizes durable states and stops on completed result', async () => {
  for (const state of ['pending', 'processing', 'retry_pending']) assert.equal(isGradingPending(state), true)
  for (const state of ['complete', null, undefined]) assert.equal(isGradingPending(state), false)
  const clock = timers()
  let calls = 0
  startGradingPolling(async () => ({ grading_status: ++calls === 2 ? 'complete' : 'pending' }), clock)
  await clock.tick()
  await clock.tick()
  assert.equal(calls, 2)
  assert.equal(clock.pending.size, 0)
})

test('polling is bounded even across network failures and cannot resubmit answers', async () => {
  const clock = timers()
  let calls = 0
  startGradingPolling(async () => { calls += 1; throw new Error('temporary status failure') }, clock)
  for (let index = 0; index < GRADING_MAX_POLLS; index += 1) await clock.tick()
  assert.equal(calls, 24)
  assert.equal(clock.pending.size, 0)
})

test('polling stops when access is lost or the completion page is disposed', async () => {
  const clock = timers()
  startGradingPolling(async () => { throw Object.assign(new Error('access lost'), { status: 401 }) }, clock)
  await clock.tick()
  assert.equal(clock.pending.size, 0)
  let calls = 0
  const stop = startGradingPolling(async () => { calls += 1; return { grading_status: 'pending' } }, clock)
  stop()
  assert.equal(clock.pending.size, 0)
  assert.equal(calls, 0)
})

test('completion confirms acceptance in English and Arabic while hiding pending scores', async () => {
  const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
  try {
    const { QuickCompletionView } = await server.ssrLoadModule('/src/pages/public/QuickExamPages.jsx')
    const score = { marks_obtained: '2', total_marks: '3' }
    for (const gradingStatus of ['pending', 'processing', 'retry_pending']) {
      const html = renderToStaticMarkup(React.createElement(QuickCompletionView, { status: 'submitted', gradingStatus, score }))
      assert.match(html, /submitted successfully.*result is being processed/)
      assert.doesNotMatch(html, /Your score/)
    }
    const expired = renderToStaticMarkup(React.createElement(QuickCompletionView, { status: 'expired', gradingStatus: 'pending' }))
    assert.match(expired, /saved answers have been received/)
    assert.doesNotMatch(expired, /have been marked/)
    const arabic = renderToStaticMarkup(React.createElement(QuickCompletionView, {
      status: 'submitted', gradingStatus: 'pending', t: text => quickExamTranslate('ar', text),
    }))
    assert.match(arabic, /نتيجتك قيد المعالجة/)
    const completed = renderToStaticMarkup(React.createElement(QuickCompletionView, { status: 'submitted', gradingStatus: 'complete', score }))
    assert.match(completed, /Your score/)
    assert.doesNotMatch(completed, /result is being processed/)
  } finally { await server.close() }
})

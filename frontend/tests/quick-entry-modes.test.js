import test from 'node:test'
import assert from 'node:assert/strict'
import { verifyQuickAccess } from '../src/services/examAdapters.js'

test('PIN-free entry sends only exam code and candidate ID, after CSRF bootstrap', async () => {
  const calls = []
  const request = async (...args) => { calls.push(args); return { verified: true } }
  await verifyQuickAccess(request, { exam_code: ' EXAM-123 ', candidate_id: ' C-1 ' })
  assert.deepEqual(calls, [
    ['auth/csrf/'],
    ['quick-exam/verify/', { method: 'POST', body: { exam_code: 'EXAM-123', candidate_id: 'C-1' } }],
  ])
})

test('secure entry preserves the exact supplied PIN', async () => {
  const calls = []
  const request = async (...args) => { calls.push(args); return { verified: true } }
  await verifyQuickAccess(request, { exam_code: 'EXAM-123', candidate_id: 'C-1', pin: 'ABCD1234' })
  assert.deepEqual(calls[1][1].body, { exam_code: 'EXAM-123', candidate_id: 'C-1', pin: 'ABCD1234' })
})

test('failed verification cannot create frontend access', async () => {
  await assert.rejects(verifyQuickAccess(async () => ({ verified: false }), { exam_code: 'EXAM-123', candidate_id: 'C-1' }), /Unexpected verification response/)
})

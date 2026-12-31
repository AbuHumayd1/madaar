import test from 'node:test'
import assert from 'node:assert/strict'
import { DIC_EXAM_ENTRY_URL, dicExamId, dicExamPath, validDicCredentials, requestDicExamTicket } from '../src/services/dicExamEntry.js'

const credentials = { exam: 37, camperId: 'DIC-2026-ABCD123456', hallCode: '01234' }

test('exam-only input accepts only bounded IDs and five ASCII digits', () => {
  assert.equal(dicExamPath(37), '/take-exam/dic?exam=37')
  for (const bad of ['', '0', '-2', '1e3', '01', '9007199254740993', '37&hall_code=12345']) {
    assert.equal(dicExamId(bad), null)
  }
  assert.equal(validDicCredentials(credentials.camperId, credentials.hallCode), true)
  assert.equal(validDicCredentials('DIC-2026-ABCD123456', '1234'), false)
  assert.equal(validDicCredentials('DIC-2026-ABCD123456', '１２３４５'), false)
})

test('Dawana ticket exchange posts the original code without sending portal cookies or URL secrets', async () => {
  let call
  const fetcher = async (url, options) => { call = { url, options }; return { ok: true, json: async () => ({ ticket: 't'.repeat(43) }) } }
  const signal = new AbortController().signal
  assert.equal(await requestDicExamTicket(fetcher, credentials, signal), 't'.repeat(43))
  assert.equal(call.url, DIC_EXAM_ENTRY_URL)
  assert.equal(call.options.credentials, 'omit')
  assert.equal(call.options.redirect, 'error')
  assert.equal(call.options.cache, 'no-store')
  assert.equal(call.options.referrerPolicy, 'no-referrer')
  assert.equal(call.options.signal, signal)
  assert.deepEqual(JSON.parse(call.options.body), { exam: 37, camper_id: credentials.camperId, hall_code: '01234' })
})

test('invalid inputs, ticket responses and throttling fail without granting access', async () => {
  let fetched = false
  await assert.rejects(requestDicExamTicket(async () => { fetched = true }, { ...credentials, hallCode: 'bad' }), { status: 400 })
  assert.equal(fetched, false)
  await assert.rejects(requestDicExamTicket(async () => ({ ok: false, status: 429 }), credentials), { status: 429 })
  await assert.rejects(requestDicExamTicket(async () => ({ ok: true, json: async () => ({ url: 'https://other.example' }) }), credentials))
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { flagWords, kindWords, statusWords, categoryWords, insightSentence } from '../src/pages/staff/insights/wording.js'
import { canAccessWorkspaceCapability } from '../src/utils/staffCapabilities.js'

const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom',
  optimizeDeps: { noDiscovery: true, include: [] },
  plugins: [{ name: 'ssr-only-test-server', configResolved(config) { config.optimizeDeps.include = []; config.optimizeDeps.noDiscovery = true } }] })
const { insightPath, insightRequest, insightError } = await server.ssrLoadModule('/src/services/insights.js')
await server.close()

test('insight requests carry the selected workspace and reject another workspace', async () => {
  assert.equal(insightPath('cohorts/', 4), 'intelligence/cohorts/?institution=4')
  assert.deepEqual(await insightRequest(4, 'cohorts/', {}, {}, async () => ({ institution: 4 })), { institution: 4 })
  await assert.rejects(insightRequest(4, 'cohorts/', {}, {}, async () => ({ institution: 5 })), /Workspace context changed/)
})

test('every insight and label has English and Arabic wording', () => {
  for (const group of [flagWords, kindWords, statusWords, categoryWords]) {
    for (const [english, arabic] of Object.values(group)) { assert.ok(english); assert.match(arabic, /[\u0600-\u06ff]/) }
  }
  for (const code of ['unmarked', 'review_questions', 'hard_questions', 'weak_topic', 'low_pass_rate', 'small_sample']) {
    const item = { code, count: 3, questions: [1, 2], name: 'Fractions', score: 40 }
    assert.ok(insightSentence(item, english => english))
    assert.match(insightSentence(item, (_, arabic) => arabic), /[\u0600-\u06ff]/)
  }
})

test('students have no insights capability and server messages are surfaced', () => {
  assert.equal(canAccessWorkspaceCapability('student', 'insights'), false)
  assert.equal(canAccessWorkspaceCapability('teacher', 'insights'), true)
  assert.equal(insightError({ data: { marks: ['Enter a mark from 0 to 1.'] } }), 'Enter a mark from 0 to 1.')
})

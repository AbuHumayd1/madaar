import test from 'node:test'
import assert from 'node:assert/strict'
import { createQuestionCache } from '../src/utils/questionCache.js'

test('prefetch and navigation share one request and cached navigation is synchronous', async () => {
  let calls = 0
  let release
  const cache = createQuestionCache(id => { calls++; return new Promise(resolve => { release = resolve }) })
  const prefetch = cache.get(2)
  assert.equal(cache.get(2), prefetch)
  await Promise.resolve()
  assert.equal(calls, 1)
  const payload = { id: 2, selected_options: [] }
  release(payload)
  await prefetch
  assert.equal(cache.peek(2), payload)
  assert.equal(await cache.get(2), payload)
  assert.equal(calls, 1)
})

test('failed prefetch can retry and separate attempts never share questions', async () => {
  let calls = 0
  const first = createQuestionCache(async id => { if (++calls === 1) throw Error('offline'); return { id } })
  await assert.rejects(first.get(1), /offline/)
  assert.equal(first.peek(1), undefined)
  assert.deepEqual(await first.get(1), { id: 1 })
  const second = createQuestionCache(async id => ({ id, different: true }))
  assert.equal(second.peek(1), undefined)
  assert.deepEqual(await second.get(1), { id: 1, different: true })
})

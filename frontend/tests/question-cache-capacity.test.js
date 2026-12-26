import test from 'node:test'
import assert from 'node:assert/strict'
import { performance } from 'node:perf_hooks'
import { createQuestionCache } from '../src/utils/questionCache.js'

// In-process synthetic clients only. No HTTP, production data or server capacity claims.
for (const count of [100, 250, 500, 1000, 2500, 5000]) {
  test(`synthetic cohort of ${count}: adjacent prefetch, deduplication and isolation`, async t => {
    const clients = Array.from({ length: count }, (_, candidate) => {
      let calls = 0
      const cache = createQuestionCache(async id => {
        calls++
        return { id, candidate, selected_options: [] }
      })
      return { cache, calls: () => calls }
    })
    const samples = []
    for (let id = 1; id <= 100; id++) {
      await Promise.all(clients.map(async ({ cache }, candidate) => {
        const prefetch = cache.get(id)
        assert.equal(cache.get(id), prefetch)
        await prefetch
        const start = performance.now()
        const question = cache.peek(id)
        samples.push(performance.now() - start)
        assert.equal(question.id, id)
        assert.equal(question.candidate, candidate)
        if (id > 1) assert.equal(cache.peek(id - 1).candidate, candidate)
      }))
    }
    assert.equal(clients.reduce((sum, client) => sum + client.calls(), 0), count * 100)
    samples.sort((a, b) => a - b)
    t.diagnostic(JSON.stringify({ cohort: count, cachedLookups: samples.length,
      p95CacheLookupMs: samples[Math.ceil(samples.length * 0.95) - 1],
      networkRequests: 0, scope: 'in-process cache only' }))
  })
}

test('clearing an attempt prevents late responses from refilling its cache', async () => {
  let resolve
  const cache = createQuestionCache(id => new Promise(done => { resolve = done }))
  const old = cache.get(1)
  await Promise.resolve()
  cache.clear()
  resolve({ id: 1 })
  await assert.rejects(old, /invalidated/)
  assert.equal(cache.peek(1), undefined)
})

test('a mismatched response cannot be cached under another question ID', async () => {
  const cache = createQuestionCache(async () => ({ id: 2 }))
  await assert.rejects(cache.get(1), /Unexpected question/)
  assert.equal(cache.peek(1), undefined)
})

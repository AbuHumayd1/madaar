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

import test from 'node:test'
import assert from 'node:assert/strict'
import { parseOutline } from '../src/pages/readiness/outlineImport.js'

test('outline import allocates codes and preserves labels, including Arabic',()=>{
  assert.deepEqual(parseOutline('Number systems\n\nAlgebra\nT09\tالنحو'),[
    {code:'T001',label:'Number systems',local_topic:''},
    {code:'T002',label:'Algebra',local_topic:''},
    {code:'T09',label:'النحو',local_topic:''}
  ])
})
test('outline import rejects duplicate codes, blank and oversized lists',()=>{
  assert.throws(()=>parseOutline('a\tOne\nA\tTwo'))
  assert.throws(()=>parseOutline('  '))
  assert.throws(()=>parseOutline(Array.from({length:501},(_,i)=>String(i)).join('\n')))
  assert.throws(()=>parseOutline('x'.repeat(161)))
})

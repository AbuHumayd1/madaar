import test from 'node:test'
import assert from 'node:assert/strict'
import { createWaitingRoom, formatCountdown } from '../src/utils/quickWaitingRoom.js'

function harness({ seconds, answers = [] }) {
  let time = 0
  let next = null
  const calls = []
  const ticks = []
  const room = createWaitingRoom({
    seconds, now: () => time, random: () => 0.5, onTick: value => ticks.push(value),
    schedule: run => { next = run; return 1 }, cancel: () => { next = null },
    sync: async () => { calls.push(time); return answers.shift() ?? true },
  })
  const advance = async ms => {
    for (let passed = 0; passed < ms; passed += 1000) { time += 1000; next?.(); await Promise.resolve(); await Promise.resolve() }
  }
  return { room, calls, ticks, advance }
}

test('asks the server only after the opening time plus jitter', async () => {
  const { calls, ticks, advance } = harness({ seconds: 10 })
  await advance(12000)
  assert.equal(calls.length, 0)
  await advance(1000)
  assert.deepEqual(calls, [13000])
  assert.equal(ticks[0], 10)
  assert.equal(ticks.at(-1), 0)
})

test('rechecks a long wait about every five minutes and retries a failure', async () => {
  const { calls, advance } = harness({ seconds: 3600, answers: [false] })
  await advance(315000)
  assert.deepEqual(calls, [315000])
  await advance(8000)
  assert.deepEqual(calls, [315000, 323000])
})

test('a disposed waiting room never asks again', async () => {
  const { room, calls, advance } = harness({ seconds: 2 })
  room.dispose()
  await advance(20000)
  await room.check()
  assert.equal(calls.length, 0)
})

test('formats countdowns', () => {
  assert.equal(formatCountdown(5), '00:00:05')
  assert.equal(formatCountdown(3909), '01:05:09')
  assert.equal(formatCountdown(90061), '1d 01:01:01')
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'

const path = '/app/assessment-intelligence'
const has = (role, mode, capabilities) => navigationForWorkspace(role, mode, capabilities).some(group => group.items.some(item => item[0] === path))

test('assessment intelligence is independently entitlement and role guarded', () => {
  const assessment = {advanced_assessment: {allowed:true}}
  const integrity = {advanced_integrity: {allowed:true}}
  assert.equal(has('institution_admin', 'full', assessment), true)
  assert.equal(has('examiner', 'full', integrity), true)
  assert.equal(has('institution_admin', 'full', {}), false)
  assert.equal(has('teacher', 'full', assessment), false)
  assert.equal(has('institution_admin', 'managed_exam', assessment), false)
})

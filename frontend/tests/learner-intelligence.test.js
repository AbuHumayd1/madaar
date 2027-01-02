import test from 'node:test'
import assert from 'node:assert/strict'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'
import { signInDestination } from '../src/utils/signInDestination.js'

test('learner intelligence navigation grants only administrators in full workspace',()=>{
  const granted={learner_intelligence:{allowed:true}}
  const has=(role,mode,caps)=>navigationForWorkspace(role,mode,caps).some(group=>group.items.some(item=>item[0]==='/app/learner-intelligence'))
  assert.equal(has('institution_admin','full_workspace',granted),true)
  assert.equal(has('platform_admin','full_workspace',granted),true)
  assert.equal(has('teacher','full_workspace',granted),false)
  assert.equal(has('examiner','full_workspace',granted),false)
  assert.equal(has('institution_admin','managed_exam',granted),false)
  assert.equal(has('institution_admin','full_workspace',{}),false)
})
test('learner route is a safe sign-in return only with candidate access',()=>{
  assert.equal(signInDestination({id:1},[],{pathname:'/student/learning'},true),'/student/learning')
  assert.equal(signInDestination({id:1},[],{pathname:'/student/learning'},false),null)
})

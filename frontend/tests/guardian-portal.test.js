import test from 'node:test'
import assert from 'node:assert/strict'
import { signInDestination } from '../src/utils/signInDestination.js'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'

test('guardian account has independent destination without granting staff or candidate access',()=>{
  const user={id:1,is_guardian:true}
  assert.equal(signInDestination(user,[],null),'/guardian')
  assert.equal(signInDestination(user,[],{pathname:'/guardian/join'}),'/guardian/join')
  assert.equal(signInDestination(user,[],{pathname:'/setup'}),'/setup')
  assert.equal(signInDestination({id:2},[],null),null)
})
test('guardian navigation requires permitted role and capability',()=>{
  const contains=(role,mode,caps)=>navigationForWorkspace(role,mode,caps).some(g=>g.items.some(i=>i[0]==='/app/guardians'))
  const granted={parent_portal:{allowed:true}}
  assert.equal(contains('institution_admin','full_workspace',granted),true)
  assert.equal(contains('teacher','full_workspace',granted),true)
  assert.equal(contains('examiner','full_workspace',granted),false)
  assert.equal(contains('institution_admin','managed_exam',granted),false)
  assert.equal(contains('institution_admin','full_workspace',{}),false)
})

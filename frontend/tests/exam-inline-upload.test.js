import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const server = await createServer({server:{middlewareMode:true,hmr:false},appType:'custom',optimizeDeps:{noDiscovery:true,include:[]}})
const { importedQuestionIds, approveAndAttachImported } = await server.ssrLoadModule('/src/pages/staff/ExamQuestionUpload.jsx')
await server.close()
const receipt = {imported_count:2,created_question_ids:[91,72]}
const args = {receipt,institutionId:5,examId:8}
const approval = {requested:2,approved:2,already_approved:0,failed:0}
test('explicit approval and attachment uses only the imported receipt and exact exam/workspace', async () => {
  const calls=[]
  const result=await approveAndAttachImported({...args,fetcher:async (path,opts)=>{
    calls.push([path,opts.body])
    return calls.length===1?approval:{added_count:2,question_count:3,total_marks:'3.00'}
  }})
  assert.deepEqual(calls,[
    ['questions/bulk-approve/?institution=5',{question_ids:[91,72]}],
    ['assessments/8/questions/add/?institution=5',{questions:[91,72]}],
  ])
  assert.equal(result.added_count,2)
})
test('a malformed receipt cannot approve or attach anything', async () => {
  for (const bad of [{imported_count:2,created_question_ids:[91,91]}, {imported_count:3,created_question_ids:[91,72]}, {imported_count:1,created_question_ids:[0]}, null]) {
    assert.throws(()=>importedQuestionIds(bad))
    await assert.rejects(approveAndAttachImported({...args,receipt:bad,fetcher:()=>assert.fail('No requests') }))
  }
})
test('denied, partial or unverifiable approval never reaches attachment', async () => {
  let calls=0
  await assert.rejects(approveAndAttachImported({...args,fetcher:async()=>{calls++;throw new Error('Denied')}}))
  assert.equal(calls,1)
  await assert.rejects(approveAndAttachImported({...args,fetcher:async()=>{calls++;return {...approval,approved:1}}}))
  assert.equal(calls,2)
})
test('retry after lost attachment response is duplicate safe',async()=>{
  let calls=0
  const fetcher=async()=>{calls++;if(calls===1)return approval;if(calls===2)throw new Error('Disconnected');if(calls===3)return {...approval,approved:0,already_approved:2};return {added_count:0,question_count:2}}
  await assert.rejects(approveAndAttachImported({...args,fetcher}))
  assert.equal((await approveAndAttachImported({...args,fetcher})).added_count,0)
  assert.equal(calls,4)
})
test('aborted context cannot advance to attachment', async()=>{
  const controller=new AbortController()
  let calls=0
  await assert.rejects(approveAndAttachImported({...args,signal:controller.signal,fetcher:async()=>{calls++;controller.abort();return approval}}),{name:'AbortError'})
  assert.equal(calls,1)
})

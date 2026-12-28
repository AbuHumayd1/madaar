import { useEffect, useRef, useState } from 'react'
import Modal from '../../components/common/Modal.jsx'
import Button from '../../components/common/Button.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { staffApiFetch } from '../../services/api.js'
import { examRequest, examError } from '../../services/assessments.js'
import { canManageQuickAccess } from '../../utils/staffCapabilities.js'
import { ImportReview, confirmImportToBank, importError, processWordImport, useCopy } from './QuestionsPage.jsx'
import { WordImportForm, manageImportAction } from './ImportWorkflow.jsx'
import { downloadAnswerTemplate, saveAnswerMatch, uploadAnswerKey } from './AnswerKeyPanel.jsx'
import { classifyImportBlock } from './ImportBlocks.jsx'

export function importedQuestionIds(receipt) {
  const ids = receipt?.created_question_ids
  if (!Array.isArray(ids) || !ids.length || ids.length > 1000 ||
      ids.length !== receipt.imported_count || new Set(ids).size !== ids.length ||
      ids.some(id => !Number.isSafeInteger(id) || id < 1)) throw new Error('Invalid import receipt')
  return ids
}

// Use the existing atomic, authorized bank approval and duplicate-safe exam
// attachment endpoints. Approval is explicit, never an implicit upload action.
export async function approveAndAttachImported({receipt, institutionId, examId, signal, fetcher = staffApiFetch}) {
  const ids = importedQuestionIds(receipt)
  const active = () => { if (signal?.aborted) throw new DOMException('Request aborted', 'AbortError') }
  active()
  const approval = await fetcher(`questions/bulk-approve/?institution=${institutionId}`, {
    method: 'POST', body: {question_ids: ids}, signal,
  })
  active()
  if (approval.requested !== ids.length || approval.failed !== 0 ||
      !Number.isInteger(approval.approved) || !Number.isInteger(approval.already_approved) ||
      approval.approved < 0 || approval.already_approved < 0 ||
      approval.approved + approval.already_approved !== ids.length) throw new Error('Approval could not be verified')
  const result = await examRequest(institutionId, `${examId}/questions/add/`, {
    method: 'POST', body: {questions: ids}, signal,
  }, {}, fetcher)
  active()
  if (!Number.isInteger(result.added_count) || result.added_count < 0 ||
      result.added_count > ids.length || !Number.isInteger(result.question_count) ||
      result.question_count < ids.length) throw new Error('Attachment could not be verified')
  return result
}

export default function ExamQuestionUpload({institutionId, exam, onClose, onAttached}) {
  const { currentRole } = useWorkspace()
  const { t, label, direction } = useCopy()
  const [subject, setSubject] = useState(null)
  const [recent, setRecent] = useState([])
  const [preview, setPreview] = useState(null)
  const [receipt, setReceipt] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const active = useRef(null)
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true); setError('')
    staffApiFetch(`questions/import/docx/preview/?institution=${institutionId}`, {signal:controller.signal})
      .then(data => {
        if (controller.signal.aborted) return
        setSubject(data.subjects.find(s => String(s.id) === String(exam.subject)) || null)
        setRecent((data.recent_imports || []).filter(item => String(item.subject_id) === String(exam.subject)))
      }).catch(e => { if (!controller.signal.aborted) setError(importError(e,t)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => { controller.abort(); active.current?.abort() }
  }, [institutionId, exam.id, exam.subject, reload])

  async function run(action, propagate = false) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller; setBusy(true); setError('')
    try { return await action(controller.signal) }
    catch (e) { if (!controller.signal.aborted) {setError(importError(e,t));if (propagate) throw e} return null }
    finally { if (active.current === controller) { active.current = null; if (!controller.signal.aborted) setBusy(false) } }
  }
  const path = p => `${p}?institution=${institutionId}`
  const sessionPath = () => `questions/import/docx/${preview.import_session_id}/`
  const ownedPreview = value => {
    if (String(value.subject_id) !== String(exam.subject)) throw new Error('Import subject changed')
    setPreview(value)
  }
  function upload(event) {
    event.preventDefault()
    const formData = new FormData(event.currentTarget)
    return run(async signal => {
      try { const data = await processWordImport({formData,subjects:[subject],institutionId,signal}); if (!signal.aborted) ownedPreview(data) }
      catch (e) { if (e.preview && !signal.aborted) ownedPreview(e.preview); throw e }
    })
  }
  function resume(id) {
    return run(async signal => {
      const data = await staffApiFetch(path(`questions/import/docx/${id}/`), {signal})
      if (!signal.aborted) ownedPreview(data)
    })
  }
  function confirm() {
    return run(async signal => {
      const complete = data => { importedQuestionIds(data); if (!signal.aborted) {setReceipt(data);setPreview(null)} }
      try { await confirmImportToBank({preview,institutionId,signal,onComplete:complete}) }
      catch(e) {
        if (signal.aborted) throw e
        // A lost confirmation response must not create a second bank batch.
        const data = await staffApiFetch(path(sessionPath()), {signal})
        if (data.status !== 'completed') throw e
        complete(data)
      }
    })
  }
  const apply = (action, propagate = false) => run(async signal => {
    const result = await action(signal)
    if (result && !signal.aborted) ownedPreview(result)
    return result
  }, propagate)
  const scopedFetch = (p, options) => staffApiFetch(path(p), options)
  return <Modal open title={label('Upload questions','رفع الأسئلة')} closeLabel={t('Close dialog')} canClose={!busy} onClose={onClose} dir={direction} className="exam-question-upload"><div className="question-bank">
    <p><bdi>{exam.title}</bdi></p>
    {error && <p role="alert">{error}</p>}
    {loading ? <p role="status">{t('Loading…')}</p> : receipt ? <>
      <p role="status">{label(`${receipt.imported_count} questions saved to Question Bank.`,`${receipt.imported_count} سؤالًا حُفظ في بنك الأسئلة.`)}</p>
      {canManageQuickAccess(currentRole) ? <>
        <p>{label('Approve these imported questions and add them to this exam.','اعتمد هذه الأسئلة المستوردة وأضفها إلى هذا الاختبار.')}</p>
        <Button loading={busy} onClick={()=>run(async signal=>{
          try { await approveAndAttachImported({receipt,institutionId,examId:exam.id,signal}); if (!signal.aborted) {onAttached();onClose()} }
          catch (e) { if (!signal.aborted) setError(examError(e)) }
        })}>{label('Approve & add to exam','اعتماد وإضافة للاختبار')}</Button>
      </> : <p>{label('An administrator must approve these questions before they can be added.','يجب أن يعتمد المسؤول هذه الأسئلة قبل إضافتها.')}</p>}
      <Button variant="outline" disabled={busy} onClick={onClose}>{label('Done','تم')}</Button>
    </> : preview ? <ImportReview key={preview.import_session_id} preview={preview} t={t} busy={busy} subjects={[subject]} fixedSubject
      onChange={changes => apply(signal => staffApiFetch(path(sessionPath()), {method:'PATCH', body:{revision:preview.revision,...changes,...(changes.metadata ? {metadata:{...changes.metadata,subject:exam.subject}} : {})},signal}))}
      onConfirm={confirm} onCancel={onClose}
      onKeyUpload={(file, options)=>apply(signal=>uploadAnswerKey(preview,file,{...options,signal,fetcher:scopedFetch}),true)}
      onKeySave={(entry, changes)=>apply(signal=>saveAnswerMatch(preview,entry,changes,{signal,fetcher:scopedFetch}),true)}
      onKeyRemove={()=>apply(signal=>manageImportAction(preview,'remove_key',{signal,t,fetcher:scopedFetch}),true)}
      onTemplate={()=>run(signal=>downloadAnswerTemplate(preview,{signal,fetcher:scopedFetch}),true)}
      onClassify={(block,classification)=>apply(signal=>classifyImportBlock(preview,block,classification,{signal,fetcher:scopedFetch}),true)}
      /> : subject ? <>
      <WordImportForm preferredSubject={subject.id} fixedSubject initialMode="embedded_key" subjects={[subject]} t={t} busy={busy} onSubmit={upload} onCancel={onClose}/>
      {!!recent.length && <details className="import-list"><summary>{t('Resume previous import')} ({recent.length})</summary>{recent.map(item=><p key={item.import_session_id}><bdi>{item.filename}</bdi> · {item.questions_detected} {t('Questions')} <Button variant="outline" disabled={busy} onClick={()=>resume(item.import_session_id)}>{t('Continue import')}</Button></p>)}</details>}
    </> : <Button variant="outline" onClick={()=>setReload(v=>v+1)}>{t('Retry')}</Button>}
  </div></Modal>
}

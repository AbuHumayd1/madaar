import { useEffect, useRef, useState } from 'react'
import Button from '../../components/common/Button.jsx'
import Modal from '../../components/common/Modal.jsx'
import { staffApiFetch } from '../../services/api.js'
import { examRequest } from '../../services/assessments.js'

// Subject codes are still required by the API; create a readable suggestion
// from the name and avoid codes in the current authorized subject list.
export function suggestSubjectCode(name, subjects = []) {
  const used = new Set(subjects.map(subject => String(subject.code ?? '').toUpperCase()))
  const prefix = (name.normalize('NFKC').toUpperCase().match(/[\p{L}\p{N}]+/gu) || []).join('-').slice(0, 56) || 'SUBJECT'
  let code = prefix
  let suffix = 2
  while (used.has(code)) code = prefix + '-' + suffix++
  return code
}

export function canCreateExamSubject(role, institution) {
  if (!institution || !['platform_admin', 'institution_admin'].includes(role)) return false
  if (institution.workspace_mode === 'managed_exam' && role !== 'platform_admin') return false
  if (!['managed_exam','full_workspace'].includes(institution.workspace_mode)) return false
  return !institution.access || institution.access.capabilities?.institution_core?.allowed === true || institution.access.managed_service === true
}

export async function createExamSubject({ institutionId, name, code, signal, request = staffApiFetch }) {
  if (signal?.aborted) throw new DOMException('Request aborted', 'AbortError')
  const cleanName = name.trim()
  const cleanCode = code.trim()
  if (!cleanName || cleanName.length > 160 || !cleanCode || cleanCode.length > 64) throw new Error('Invalid subject fields.')
  const subject = await request(`subjects/?institution=${institutionId}`, { method: 'POST', body: { institution: institutionId, name: cleanName, code: cleanCode }, signal })
  if (signal?.aborted) throw new DOMException('Request aborted', 'AbortError')
  if (!Number.isInteger(subject?.id) || subject.id < 1 || String(subject.institution) !== String(institutionId) ||
      typeof subject.name !== 'string' || !subject.name.trim() || typeof subject.code !== 'string' || !subject.code.trim() || subject.is_active !== true) {
    throw new Error('Subject response could not be confirmed.')
  }
  return subject
}

export default function ExamSubjectDialog({ institutionId, subjects, t, direction, onClose, onCreated, onRefreshed }) {
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const flight = useRef(false)
  const controller = useRef(null)
  useEffect(() => {
    const scope = new AbortController()
    controller.current = scope
    return () => scope.abort()
  }, [])
  const suggested = suggestSubjectCode(name, subjects)
  const close = () => { if (!flight.current) onClose() }

  async function run(action) {
    if (flight.current || !controller.current || controller.current.signal.aborted) return
    flight.current = true
    const signal = controller.current.signal
    setBusy(true); setError('')
    try { await action(signal) }
    catch (failure) {
      if (!signal.aborted && failure.name !== 'AbortError') {
        const messages = failure.status === 400 && failure.data && typeof failure.data === 'object'
          ? Object.values(failure.data).flat().filter(value => typeof value === 'string').join(' ') : ''
        setError(messages || t('Subject could not be saved or refreshed. Refresh the list before retrying.'))
      }
    } finally {
      flight.current = false
      if (!signal.aborted) setBusy(false)
    }
  }
  function submit(event) {
    event.preventDefault()
    if (!name.trim()) { setError(t('Enter a subject name.')); return }
    return run(async signal => {
      const subject = await createExamSubject({ institutionId, name, code: code.trim() || suggested, signal })
      onCreated(subject)
    })
  }
  function refresh() {
    return run(async signal => {
      const options = await examRequest(institutionId, 'form-options/', { signal })
      if (signal.aborted) return
      if (!Array.isArray(options?.subjects) || options.subjects.some(row => !Number.isInteger(row?.id) || row.id < 1 || typeof row.name !== 'string' || typeof row.code !== 'string')) {
        throw new Error('Subject options could not be confirmed.')
      }
      onRefreshed(options.subjects)
    })
  }
  return <Modal open title={t('Create a subject')} dir={direction} onClose={close} canClose={!busy} closeLabel={t('Close dialog')}>
    <form className="subject-form exam-inline-subject-form" onSubmit={submit}>
      <label className="form-field">{t('Subject name')}<input className="form-control" name="subject_name" autoFocus required maxLength={160} dir="auto" disabled={busy} value={name} onChange={event => setName(event.target.value)} /></label>
      <details className="exam-inline-subject-code"><summary>{t('Subject code (optional)')}</summary><label className="form-field">{t('Subject code')}<input className="form-control" name="subject_code" maxLength={64} dir="auto" disabled={busy} placeholder={suggested} value={code} onChange={event => setCode(event.target.value)} /></label></details>
      {error && <div role="alert" className="exam-error">{error}</div>}
      <div className="subject-form-actions">
        {error && <Button variant="secondary" disabled={busy} onClick={refresh}>{t('Refresh subjects')}</Button>}
        <Button variant="outline" disabled={busy} onClick={close}>{t('Cancel')}</Button>
        <Button type="submit" loading={busy}>{t('Create subject')}</Button>
      </div>
    </form>
  </Modal>
}

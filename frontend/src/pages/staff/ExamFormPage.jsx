import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { getExam, examRequest, examError, examFields, localDateValue } from '../../services/assessments.js'
import Button from '../../components/common/Button.jsx'
import PaperWizard from './PaperWizard.jsx'
import ExamSubjectDialog, { canCreateExamSubject } from './ExamSubjectDialog.jsx'
import { useExamCopy, useOwnerRead, ReadState } from './exam-ui.jsx'
import { resultAvailability, resultAvailabilityChoices, resultAvailabilityExplanation } from '../../services/resultAvailability.js'

const defaults = { title: '', description: '', assessment_type: 'test', subject: '', group: '', duration_minutes: 60, pass_mark: '0.00', start_at: '', end_at: '', attempt_limit: 1, resume_allowed: true, review_allowed: false, randomize_questions: false, randomize_options: false, security_level: 'standard', candidate_access: 'assigned_group', result_visibility: 'hidden', show_score_immediately: false, result_release_mode: 'approval_required' }
const labels = { title: 'Title', description: 'Description', assessment_type: 'Assessment type', subject: 'Subject', group: 'Group / Cohort', duration_minutes: 'Duration (minutes)', pass_mark: 'Pass mark', start_at: 'Start (local time)', end_at: 'End (local time)', attempt_limit: 'Attempt limit', resume_allowed: 'Resume allowed', review_allowed: 'Review allowed', randomize_questions: 'Randomize questions', randomize_options: 'Randomize options', security_level: 'Security level', candidate_access: 'Candidate access', result_visibility: 'Result visibility', result_release_mode: 'Release policy' }
export function ExamFields({ values, options, t, onChange, disabled, subjectLocked, compact = false, onCreateSubject, isNew = false }) {
  const field = key => {
    if (['result_release_mode', 'group', 'candidate_access'].includes(key)) return null
    if (key === 'result_visibility') return <div className="exam-wide" key={key} id="result-availability"><label>{t('Result availability')}<select className="form-control" name="result_availability" value={resultAvailability(values)} aria-describedby="result-availability-help" onChange={event => {
      const choice = resultAvailabilityChoices.find(row => row.value === event.target.value)
      onChange('result_visibility', choice.result_visibility); onChange('result_release_mode', choice.result_release_mode)
    }}>{resultAvailabilityChoices.map(choice => <option key={choice.value} value={choice.value}>{t(choice.label)}</option>)}</select></label>{compact ? <small id="result-availability-help">{t(resultAvailabilityExplanation(values))}</small> : <p id="result-availability-help">{t('When should candidates see their results?')} {t(resultAvailabilityExplanation(values))}</p>}</div>
    if (key === 'show_score_immediately') return <div className="exam-wide" key={key}><label className="exam-checkbox"><input name={key} type="checkbox" checked={Boolean(values[key])} onChange={event => onChange(key, event.target.checked)} aria-describedby="immediate-score-help" />{t('Show score immediately after submission')}</label><p id="immediate-score-help">{t('Candidates see only their score after submitting. Grades, pass/fail status, answers and full results remain hidden until results are released.')}</p></div>
    const name = key === 'title' ? (isNew ? 'Exam name (optional)' : 'Exam name') : labels[key]
    const props = { className: 'form-control', name: key, value: values[key], onChange: event => onChange(key, event.target.value) }
    if (typeof defaults[key] === 'boolean') return <label className="exam-checkbox" key={key}><input type="checkbox" checked={values[key]} onChange={event => onChange(key, event.target.checked)} />{t(name)}</label>
    const choices = key === 'subject' ? options.subjects.filter(row => !/^EXAM-[a-f0-9]{32}$/i.test(row.code || '') || String(row.id)===String(values.subject)).map(row => ({ value: row.id, label: row.code && !/^SUB-[a-f0-9]{32}$/i.test(row.code) ? `${row.name} (${row.code})` : row.name, raw: true })) : key === 'group' ? options.groups.map(row => ({ value: row.id, label: row.name, raw: true })) : options.choices[key]
    if (key === 'subject' && !isNew && values.is_combined) return <div className="exam-subject-field" key={key}><strong>{t('Combined exam')}</strong></div>
    if (key === 'subject') return <div className="exam-subject-field" key={key}><label>{t(name)}<select {...props} value={values.subject ?? ''} required={!isNew} disabled={subjectLocked}><option value="">{t(isNew ? 'Combined exam (no specific subject)' : 'Select a subject')}</option>{choices.map(row => <option key={row.value} value={row.value}>{row.label}</option>)}</select></label>
      
      {!isNew && !choices.length && <small>{t(onCreateSubject ? 'No subjects have been created for this institution yet.' : 'Ask your institution administrator to create a subject.')}</small>}
      {subjectLocked ? <small>{t('Remove attached questions before changing the subject.')}</small> : onCreateSubject && <Button className="exam-subject-create" variant="secondary" size="small" aria-haspopup="dialog" onClick={onCreateSubject}>{t('Create a subject')}</Button>}
    </div>
    if (choices) return <label key={key}>{t(name)}<select {...props} required={key === 'subject'} disabled={key === 'subject' && subjectLocked}>{['subject', 'group'].includes(key) && <option value="">{t('Not set')}</option>}{key === 'candidate_access' && values[key] === 'specific_candidates' && <option value="specific_candidates">{t('specific_candidates')}</option>}{choices.map(row => <option key={row.value} value={row.value}>{row.raw ? row.label : t(row.value)}</option>)}</select>{key === 'subject' && subjectLocked && <small>{t('Remove attached questions before changing the subject.')}</small>}</label>
    if (key === 'description') return <label className="exam-wide" key={key}>{t(name)}<textarea {...props} rows={3} /></label>
    const numeric = ['duration_minutes', 'pass_mark', 'attempt_limit'].includes(key)
    return <label key={key}>{t(name)}<input {...props} type={['start_at', 'end_at'].includes(key) ? 'datetime-local' : numeric ? 'number' : 'text'} min={key === 'pass_mark' ? 0 : numeric ? 1 : undefined} step={key === 'pass_mark' ? '.01' : numeric ? '1' : undefined} required={['duration_minutes', 'pass_mark', 'attempt_limit'].includes(key) || (key === 'title' && !isNew)} maxLength={key === 'title' ? 200 : undefined} /></label>
  }
  const essentials = ['title', 'subject', 'duration_minutes', 'start_at', 'end_at', 'result_visibility']
  return <fieldset disabled={disabled} className="exam-form"><legend>{t('Exam configuration')}</legend>{compact ? <>
    {essentials.map(field)}
    <details className="exam-wide exam-advanced" onInvalid={event => { event.currentTarget.open = true }}><summary>{t('Advanced settings')}</summary><div className="exam-form">{Object.keys(defaults).filter(key => !essentials.includes(key)).map(field)}</div></details>
  </> : Object.keys(defaults).map(field)}</fieldset>
}
export function DeliveryChoice({ t, onChoose, delivery, disabled }) {
  return <fieldset className="exam-delivery-choice" disabled={disabled}><legend>{t('How will candidates enter this exam?')}</legend>
    <div className="exam-delivery-options">{[['quick_exam', 'Quick Exam', 'Exam code, ID & PIN'], ['account_login', 'Through their account', 'Sign in with account']].map(([value, label, description]) =>
      <label className="exam-delivery-option" key={value}><input type="radio" name="delivery" required checked={delivery === value} onChange={() => onChoose(value)} /><span><strong>{t(label)}</strong><small>{t(description)}</small></span></label>)}</div><small>{t('Delivery method is fixed when the exam is created.')}</small>
  </fieldset>
}
export function Form({ institutionId, id, canCreateSubject = false }) {
  const { t, direction } = useExamCopy()
  const navigate = useNavigate()
  const { hash } = useLocation()
  const state = useOwnerRead(`${institutionId}:${id || 'new'}:form`, async signal => {
    const [options, exam] = await Promise.all([examRequest(institutionId, 'form-options/', { signal }), id ? getExam(institutionId, id, { signal }) : Promise.resolve(null)])
    return { options, exam }
  })
  const [advanced, setAdvanced] = useState(false)
  const [delivery, setDelivery] = useState(null)
  const [values, setValues] = useState(defaults)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [subjectOpen, setSubjectOpen] = useState(false)
  const [updatedSubjects, setUpdatedSubjects] = useState(null)
  const pending = useRef(false)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => { const exam = state.data?.exam; if (exam) setValues({ ...defaults, ...exam, group: exam.group || '', start_at: localDateValue(exam.start_at), end_at: localDateValue(exam.end_at) }) }, [state.data])
  useEffect(() => {
    if (hash === '#result-availability' && state.data) {
      const target = document.getElementById('result-availability')
      target?.scrollIntoView({ block: 'center' })
      target?.querySelector('select')?.focus({ preventScroll: true })
    }
  }, [hash, state.data])
  const blocked = state.data?.exam && (state.data.exam.status !== 'draft' || state.data.exam.has_attempt_history)
  const availableSubjects = updatedSubjects ?? state.data?.options.subjects ?? []
  function subjectCreated(subject) {
    if (!alive.current) return
    setUpdatedSubjects(previous => [...(previous ?? state.data.options.subjects).filter(row => row.id !== subject.id), subject])
    setValues(previous => ({ ...previous, subject: String(subject.id) }))
    setSubjectOpen(false)
  }
  function subjectsRefreshed(subjects) {
    if (!alive.current) return
    setUpdatedSubjects(subjects)
    setSubjectOpen(false)
  }
  async function save(event) {
    event.preventDefault(); if (pending.current || subjectOpen || (!id && !delivery)) return; pending.current = true; setBusy(true); setError('')
    try {
      const body = examFields(values)
      delete body.group; delete body.candidate_access
      if (!id) {
        body.delivery_mode = delivery
        body.is_combined = !values.subject
        if (body.is_combined) delete body.subject
        if (!body.title.trim()) delete body.title
      } else if (state.data.exam?.is_combined) delete body.subject
      const exam = await examRequest(institutionId, id ? `${id}/` : '', { method: id ? 'PATCH' : 'POST', body })
      if (alive.current) navigate(id ? `/app/exams/${id}` : `/app/exams/${exam.id}?section=questions`, { replace: true })
    } catch (failure) { if (alive.current) setError(examError(failure)) }
    finally { pending.current = false; if (alive.current) setBusy(false) }
  }
  return <section className="exam-page exam-create-page" dir={direction}><Link className="work-action-link work-back-link" to={id ? `/app/exams/${id}` : '/app/exams'}>{t('Back to Exams')}</Link><h1>{t(id ? 'Edit Exam' : 'Create Exam')}</h1>{id && <p>{t(state.data?.exam?.delivery_mode === 'quick_exam' ? 'Quick Exam' : 'Through their account')}</p>}<ReadState state={state} t={t}>{state.data && <>{blocked ? <p role="alert">{t('Only drafts without attempt history can be edited.')}</p> : <>{!id && <DeliveryChoice t={t} onChoose={setDelivery} delivery={delivery} disabled={busy} />}
    {!id && delivery === 'quick_exam' && <button type="button" className="work-action-link" onClick={() => setAdvanced(!advanced)}>
      {advanced ? 'Upload papers instead' : 'Use advanced setup'}
    </button>}
    {!id && delivery === 'quick_exam' && !advanced ?
      <PaperWizard send={(body, signal) => examRequest(institutionId, 'quick-paper/', { method:'POST', body, signal })}/>
      : <form className="exam-panel exam-create-panel" onSubmit={save}><ExamFields compact isNew={!id} values={values} options={{ ...state.data.options, subjects: availableSubjects }} t={t} disabled={busy} onCreateSubject={canCreateSubject && !busy && !state.data.exam?.is_combined ? () => setSubjectOpen(true) : undefined} subjectLocked={Boolean(state.data.exam?.is_combined || state.data.exam?.question_count > 0)} onChange={(key, value) => setValues(previous => ({ ...previous, [key]: value }))} />{error && <p role="alert" className="exam-error">{t(error)}</p>}<div className="exam-actions"><Button type="submit" loading={busy}>{t(id ? 'Save exam' : 'Create & add questions')}</Button></div></form>}{subjectOpen && canCreateSubject && !(state.data.exam?.question_count > 0) && <ExamSubjectDialog institutionId={institutionId} subjects={availableSubjects} t={t} direction={direction} onClose={() => setSubjectOpen(false)} onCreated={subjectCreated} onRefreshed={subjectsRefreshed} />}{id && <div className="exam-actions"><Link className="work-action-link" to={`/app/exams/${id}?section=questions`}>{t('Manage Questions')}</Link><Link className="work-action-link" to={`/app/exams/${id}?section=candidates`}>{t('Manage Candidates')}</Link></div>}</>}</>}</ReadState></section>
}
export default function ExamFormPage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { assessmentId } = useParams()
  return <Form key={`${currentWorkspace.institution.id}:${assessmentId || 'new'}`} institutionId={currentWorkspace.institution.id} id={assessmentId} canCreateSubject={canCreateExamSubject(currentRole, currentWorkspace.institution)} />
}

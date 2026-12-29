import QuestionMedia from '../../components/common/QuestionMedia.jsx'
import { useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { getExam, examRequest, examError } from '../../services/assessments.js'
import { examWorkflowActions, canManageQuickAccess, canPrepareWorkspace } from '../../utils/staffCapabilities.js'
import Button from '../../components/common/Button.jsx'
import Modal from '../../components/common/Modal.jsx'
import ExamPreview from '../../components/staff/ExamPreview.jsx'
import ExamAccess from './ExamAccess.jsx'
import ExamOutcomes from './ExamOutcomes.jsx'
import { QuestionsSetup, CandidatesSetup, SetupReadiness } from './ExamSetup.jsx'
import { resultAvailabilityLabel } from '../../services/resultAvailability.js'
import { useExamCopy, useOwnerRead, ReadState, Facts } from './exam-ui.jsx'

export function ExamSections({ section, administrator, preparation = true, guided = false, t, onChange }) {
  const steps = guided ? ['questions', 'candidates', ...(administrator ? ['access'] : []), 'overview'] : ['overview', ...(preparation ? ['questions'] : []), 'candidates', ...(administrator ? ['access'] : [])]
  const outcomes = ['submissions', 'results', 'reports']
  const links = values => values.map(value => <Link key={value} to={`?section=${value}`} aria-current={section === value ? 'page' : undefined} onClick={onChange}>{guided && steps.includes(value) && <span className="exam-step-number" aria-hidden="true">{steps.indexOf(value)+1}</span>}{t({ overview: guided ? 'Review & schedule' : 'Overview', questions: 'Questions', candidates: 'Candidates', access: 'Access', submissions: 'Submissions', results: 'Results', reports: 'Reports' }[value])}</Link>)
  return guided ? <nav className="exam-guided-nav" aria-label={t('Exam sections')}><div className="exam-sections exam-guided-steps">{links(steps)}</div><details className="exam-guided-more" open={outcomes.includes(section) || undefined}><summary>{t('Submissions, results & reports')}</summary><div className="exam-sections">{links(outcomes)}</div></details></nav> : <nav className="exam-sections" aria-label={t('Exam sections')}>{links([...steps, ...outcomes])}</nav>
}
export function canApproveAndSchedule(administrator, exam) {
  return Boolean(administrator && exam && ['draft', 'review'].includes(exam.status) && !exam.has_attempt_history &&
    exam.question_count > 0 && exam.start_at && exam.end_at &&
    (exam.candidate_access !== 'assigned_group' || exam.group) &&
    (!(exam.delivery_mode === 'quick_exam' || exam.candidate_access === 'access_code') || exam.quick_access_configured))
}
export function ExamOverview({ exam, t }) {
  const display = value => typeof value === 'string' ? t(value) : value
  return <div className="exam-panel"><p className="exam-description"><bdi>{exam.description}</bdi></p><Facts t={t} entries={[
    ['Assessment type', display(exam.assessment_type)], ['Status', display(exam.status)], ['Subject', exam.subject_name], ['Group / Cohort', exam.group_name],
    ['Duration', `${exam.duration_minutes} ${t('minutes')}`], ['Total marks', exam.total_marks], ['Pass mark', exam.pass_mark], ['Start', exam.start_at ? new Date(exam.start_at).toLocaleString() : null], ['End', exam.end_at ? new Date(exam.end_at).toLocaleString() : null], ['Attempt limit', exam.attempt_limit], ['Resume allowed', exam.resume_allowed], ['Review allowed', exam.review_allowed], ['Randomize questions', exam.randomize_questions], ['Randomize options', exam.randomize_options], ['Security level', display(exam.security_level)], ['Candidate eligibility', exam.candidate_access === 'access_code' ? t('Quick Exam credentials') : t(exam.candidate_access === 'specific_candidates' ? 'Specific Candidates' : 'Group / Cohort')], ['Result availability', t(resultAvailabilityLabel(exam))], ['Questions', exam.question_count], ['Quick Exam configured', exam.quick_access_configured], ['Created', new Date(exam.created_at).toLocaleString()], ['Updated', new Date(exam.updated_at).toLocaleString()]
  ]} /></div>
}
export function QuestionInspection({ rows, t }) {
  return <div className="exam-panel">{!rows.length && <p>{t('No questions attached')}</p>}{rows.map(row => <article className="exam-question" key={row.id}><h3>{t('Question')} {row.order} &middot; {row.marks} {t('marks')}</h3><p style={{ whiteSpace: 'pre-wrap' }}><bdi>{row.question.text}</bdi></p><QuestionMedia media={row.question.media} /><p>{t(row.question.question_type)} &middot; {t(row.question.difficulty)} &middot; {t(row.question.status)}{row.question.topic_name && <> &middot; <bdi>{row.question.topic_name}</bdi></>}</p><ol>{row.question.options.map(option => <li key={option.id} className={option.is_correct ? 'exam-correct' : ''}><bdi>{option.text}</bdi>{option.is_correct && <> &middot; {t('Correct answer')}</>}</li>)}</ol>{row.question.explanation && <><h4>{t('Explanation')}</h4><p><bdi>{row.question.explanation}</bdi></p></>}</article>)}</div>
}
export function EligibilityRoster({ data, t }) {
  return <div className="exam-panel"><p>{t(data.mode === 'access_code' ? 'These candidates have associated Quick credentials. Credential validity is managed separately in Access.' : data.mode === 'specific_candidates' ? 'Only directly assigned active candidates are eligible.' : 'Active candidates with effective group membership are shown.')}</p><p>{t('Status')}: {t(data.workflow_status)} &middot; {t('Window')}: {t(data.window)}</p>{!data.results.length ? <p>{t('No associated candidates')}</p> : <div className="exam-table-scroll"><table className="exam-table"><thead><tr>{['Candidate ID', 'Name', 'Status'].map(text => <th key={text}>{t(text)}</th>)}</tr></thead><tbody>{data.results.map(candidate => <tr key={candidate.id}><td><bdi>{candidate.candidate_id}</bdi></td><td><bdi>{candidate.name}</bdi></td><td>{t(candidate.status)}</td></tr>)}</tbody></table></div>}</div>
}
function Detail({ institutionId, id, currentRole, workspaceMode }) {
  const { t, direction } = useExamCopy()
  const [params] = useSearchParams()
  const preparation = canPrepareWorkspace(currentRole, workspaceMode)
  const administrator = preparation && canManageQuickAccess(currentRole)
  const requested = params.get('section') || 'overview'
  const section = ['overview', ...(preparation ? ['questions'] : []), 'candidates', ...(administrator ? ['access'] : []), 'submissions', 'results', 'reports'].includes(requested) ? requested : 'overview'
  const state = useOwnerRead(`${institutionId}:${id}`, signal => getExam(institutionId, id, { signal }))
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [error, setError] = useState('')
  const [confirmation, setConfirmation] = useState(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const preview = useOwnerRead(`${institutionId}:${id}:preview:${previewOpen}`, signal => previewOpen ? examRequest(institutionId, `${id}/preview/`, { signal }) : Promise.resolve(null))
  async function workflow(action) {
    if (pending.current || !action) return
    pending.current = true; setBusy(true); setError('')
    const body = action === 'approve-and-schedule' ? { expected_status: exam.status, expected_updated_at: exam.updated_at } : {}
    try { await examRequest(institutionId, `${id}/${action}/`, { method: 'POST', body }); setConfirmation(null); state.retry() }
    catch (failure) { setError(examError(failure)) }
    finally { pending.current = false; setBusy(false) }
  }
  const exam = state.data
  const guided = preparation && Boolean(exam && ['draft', 'review', 'approved'].includes(exam.status) && !exam.has_attempt_history)
  const shortcut = canApproveAndSchedule(administrator, exam)
  const actions = exam ? examWorkflowActions(currentRole, exam) : []
  const workflowButtons = actions.filter(action => action !== 'edit')
  const primary = shortcut ? 'approve-and-schedule' : actions.find(action => ['submit-review', 'approve', 'schedule'].includes(action))
  return <section className={`exam-page${guided ? " exam-guided-page" : ""}`} dir={direction}><Link className="work-action-link work-back-link" to="/app/exams">{t('Back to Exams')}</Link><ReadState state={state} t={t}>{exam && <>
    <header className="exam-heading"><div><h1><bdi>{exam.title}</bdi></h1><p>{t(exam.status)}</p></div><div className="exam-actions">{preparation && !(guided && section === 'overview') && <Button variant="outline" onClick={() => setPreviewOpen(true)}>{t('Preview Exam')}</Button>}{preparation && actions.includes('edit') && <Button as={Link} variant="outline" to={`/app/exams/${id}/edit`}>{t('Edit')}</Button>}{preparation && !guided && workflowButtons.map(action => <Button key={action} disabled={busy} variant="outline" onClick={() => { setError(''); setConfirmation(action) }}>{t(action)}</Button>)}</div></header>
    <ExamSections section={section} administrator={administrator} preparation={preparation} guided={guided} t={t} onChange={() => setPreviewOpen(false)} />
    {section === 'overview' && <>{guided ? <>
      <SetupReadiness institutionId={institutionId} exam={exam} administrator={administrator} t={t} />
      <section className="exam-panel exam-finalize"><h2>{t('Review & schedule')}</h2>
        <div className="exam-prepare-actions"><Button variant="outline" onClick={() => setPreviewOpen(true)}>{t('Preview Exam')}</Button>{primary && <Button disabled={busy || state.loading} onClick={() => { setError(''); setConfirmation(primary) }}>{t(primary)}</Button>}</div>
        {workflowButtons.some(action => action !== primary) && <details className="exam-advanced"><summary>{t('Other workflow actions')}</summary><div className="exam-actions">{workflowButtons.filter(action => action !== primary).map(action => <Button key={action} variant="outline" disabled={busy || state.loading} onClick={() => { setError(''); setConfirmation(action) }}>{t(action)}</Button>)}</div></details>}
      </section><details className="exam-advanced exam-panel"><summary>{t('Exam details')}</summary><ExamOverview exam={exam} t={t} /></details>
    </> : <><ExamOverview exam={exam} t={t} />{preparation && <SetupReadiness institutionId={institutionId} exam={exam} administrator={administrator} t={t} />}<ExamOutcomes key={`${institutionId}:${id}:overview`} institutionId={institutionId} exam={exam} section={section} administrator={administrator} t={t} direction={direction} /></>}</>}
    {section === 'questions' && <QuestionsSetup institutionId={institutionId} exam={exam} editable={preparation && examWorkflowActions(currentRole, exam).includes('edit')} t={t} direction={direction} onUpdate={state.retry} />}
    {section === 'candidates' && <CandidatesSetup institutionId={institutionId} exam={exam} administrator={administrator} canImport={preparation && currentRole !== "teacher"} editable={preparation && examWorkflowActions(currentRole, exam).includes('edit')} t={t} direction={direction} onUpdate={state.retry} />}
    {section === 'access' && administrator && <ExamAccess key={`${institutionId}:${id}`} institutionId={institutionId} exam={exam} t={t} direction={direction} onUpdate={state.retry} />}
    {['submissions', 'results', 'reports'].includes(section) && <ExamOutcomes key={`${institutionId}:${id}:${section}`} institutionId={institutionId} exam={exam} section={section} administrator={administrator} t={t} direction={direction} />}
    <Modal open={Boolean(confirmation)} title={t('Confirm action')} closeLabel={t('Close dialog')} onClose={() => { setConfirmation(null); setError('') }} canClose={!busy} dir={direction}>{confirmation === 'approve-and-schedule' ? <><p><bdi>{exam.title}</bdi></p><p>{t('I have reviewed the questions, candidate access and exam dates. Approve and schedule this exam?')}</p><p><bdi>{new Date(exam.start_at).toLocaleString()} – {new Date(exam.end_at).toLocaleString()}</bdi></p></> : <p>{t('Confirm this workflow change?')} {t(confirmation || '')}</p>}{error && <p role="alert" className="exam-error">{t(error)}</p>}<div className="exam-actions"><Button loading={busy} onClick={() => workflow(confirmation)}>{t(confirmation === 'approve-and-schedule' ? 'Approve & schedule' : 'Confirm')}</Button><Button variant="outline" disabled={busy} onClick={() => setConfirmation(null)}>{t('Cancel')}</Button></div></Modal>
    <Modal open={previewOpen} title={t('Preview Exam')} closeLabel={t('Close dialog')} onClose={() => setPreviewOpen(false)} dir={direction}>{previewOpen && <ReadState state={preview} t={t}>{preview.data && <ExamPreview key={`${institutionId}:${id}`} paper={preview.data} t={t} onClose={() => setPreviewOpen(false)} />}</ReadState>}</Modal>
  </>}</ReadState></section>
}
export default function ExamDetailPage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { assessmentId } = useParams()
  return <Detail key={`${currentWorkspace.institution.id}:${assessmentId}`} institutionId={currentWorkspace.institution.id} id={assessmentId} currentRole={currentRole} workspaceMode={currentWorkspace.institution.workspace_mode} />
}

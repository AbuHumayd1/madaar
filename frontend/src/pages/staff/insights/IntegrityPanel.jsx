import { useState } from 'react'
import Button from '../../../components/common/Button.jsx'
import { insightRequest, insightPost, insightError } from '../../../services/insights.js'
import { useExamCopy, useOwnerRead, ReadState } from '../exam-ui.jsx'
import { useInsightLanguage, Table } from './parts.jsx'
import { categoryWords, levelWords, statusWords } from './wording.js'

const nextStatuses = { open: ['under_review', 'resolved', 'dismissed'], under_review: ['resolved', 'dismissed'], resolved: ['under_review'], dismissed: ['under_review'] }

function IncidentRecord({ incident, busy, onUpdate }) {
  const { l, w } = useInsightLanguage()
  const [note, setNote] = useState(''), [status, setStatus] = useState('')
  return <article className="insight-record">
    <header><strong>{w(categoryWords[incident.category])}{incident.candidate_id && <> · <bdi>{incident.candidate_id}</bdi></>}</strong>
      <span className="insight-flag">{w(levelWords[incident.severity])} · {w(statusWords[incident.status])}</span></header>
    <p dir="auto">{incident.summary}</p>
    <details><summary>{l('Timeline and actions', 'السجل والإجراءات')} ({incident.entries.length})</summary>
      <ol className="insight-timeline">{incident.entries.map((entry, index) => <li key={index}><span dir="auto">{entry.note}</span>
        <small><bdi>{entry.author}</bdi> · {new Date(entry.created_at).toLocaleString()}{entry.to_status && <> · {w(statusWords[entry.to_status])}</>}</small></li>)}</ol>
      <form className="insight-form" onSubmit={event => { event.preventDefault(); onUpdate(incident.id, { note, ...(status ? { status } : {}) }, () => { setNote(''); setStatus('') }) }}>
        <label>{l('Note', 'ملاحظة')}<textarea className="form-control" maxLength={2000} value={note} onChange={event => setNote(event.target.value)} /></label>
        <label>{l('Change status', 'تغيير الحالة')}<select className="form-control" value={status} onChange={event => setStatus(event.target.value)}><option value="">{l('Keep current status', 'إبقاء الحالة')}</option>
          {nextStatuses[incident.status].map(value => <option key={value} value={value}>{w(statusWords[value])}</option>)}</select></label>
        <Button type="submit" disabled={busy || note.trim().length < 3}>{l('Add to record', 'إضافة إلى السجل')}</Button>
      </form>
    </details>
  </article>
}

export default function IntegrityPanel({ institutionId, assessmentId }) {
  const { l, w } = useInsightLanguage()
  const { t } = useExamCopy()
  const path = `assessments/${assessmentId}/integrity/`
  const empty = { attempt: null, candidate: '', category: 'focus_loss', severity: 'medium', summary: '' }
  const [draft, setDraft] = useState(empty), [busy, setBusy] = useState(false), [error, setError] = useState(''), [message, setMessage] = useState('')
  const state = useOwnerRead(`${institutionId}:integrity:${assessmentId}`, signal => insightRequest(institutionId, path, { signal }))
  async function send(target, body, done, success) {
    setBusy(true); setError(''); setMessage('')
    try { await insightPost(institutionId, target, body); done(); setMessage(success); state.retry() }
    catch (failure) { setError(insightError(failure)) }
    finally { setBusy(false) }
  }
  const set = key => event => setDraft({ ...draft, [key]: event.target.value })
  return <ReadState state={state} t={t}>{state.data && <>
    {error && <p role="alert" className="exam-error"><bdi>{error}</bdi></p>}{message && <p role="status">{message}</p>}
    <section className="exam-panel"><h2>{l('Activity signals', 'مؤشرات النشاط')}</h2>
      <p>{l('Signals show what the browser reported. They are a reason to look, not proof of wrongdoing.', 'تعرض المؤشرات ما أبلغ عنه المتصفح. هي سبب للمراجعة وليست دليلًا على المخالفة.')}</p>
      {state.data.rows.length ? <Table label={l('Activity signals', 'مؤشرات النشاط')} columns={[l('Candidate', 'المرشح'), l('Level', 'المستوى'), l('Left screen', 'مغادرة الشاشة'), l('Copy attempts', 'محاولات النسخ'), l('Auto-submitted', 'تسليم تلقائي'), l('Action', 'إجراء')]}>
        {state.data.rows.map(row => <tr key={row.attempt}><td><bdi>{row.name}</bdi><small><bdi>{row.candidate_id}</bdi></small></td><td><span className={`insight-flag is-${row.level}`}>{w(levelWords[row.level])}</span></td><td>{row.interruptions}</td><td>{row.copy_attempts}</td><td>{row.auto_submitted ? l('Yes', 'نعم') : l('No', 'لا')}</td>
          <td><Button variant="outline" onClick={() => { setDraft({ ...empty, attempt: row.attempt, candidate: row.candidate_id }); document.getElementById('incident-form')?.scrollIntoView({ behavior: 'smooth' }) }}>{l('Record incident', 'تسجيل واقعة')}</Button></td></tr>)}
      </Table> : <p>{l('No activity signals for this examination.', 'لا توجد مؤشرات نشاط لهذا الاختبار.')}</p>}
    </section>
    <section className="exam-panel"><h2>{l('Incident records', 'سجل الوقائع')}</h2>
      {!state.data.incidents.length && <p>{l('No incidents recorded.', 'لا توجد وقائع مسجلة.')}</p>}
      {state.data.incidents.map(incident => <IncidentRecord key={incident.id} incident={incident} busy={busy} onUpdate={(id, body, done) => send(`${path}incidents/${id}/`, body, done, l('Record updated.', 'تم تحديث السجل.'))} />)}
    </section>
    <form id="incident-form" className="exam-panel insight-form" onSubmit={event => { event.preventDefault(); send(path, { attempt: draft.attempt, category: draft.category, severity: draft.severity, summary: draft.summary }, () => setDraft(empty), l('Incident recorded.', 'سُجلت الواقعة.')) }}>
      <h2>{l('Record an incident', 'تسجيل واقعة')}</h2>
      {draft.attempt && <p>{l('Candidate', 'المرشح')}: <bdi>{draft.candidate}</bdi> <Button variant="outline" onClick={() => setDraft({ ...draft, attempt: null, candidate: '' })}>{l('Remove', 'إزالة')}</Button></p>}
      <label>{l('Type', 'النوع')}<select className="form-control" value={draft.category} onChange={set('category')}>{Object.entries(categoryWords).map(([key, pair]) => <option key={key} value={key}>{w(pair)}</option>)}</select></label>
      <label>{l('Severity', 'الخطورة')}<select className="form-control" value={draft.severity} onChange={set('severity')}>{['low', 'medium', 'high'].map(key => <option key={key} value={key}>{w(levelWords[key])}</option>)}</select></label>
      <label>{l('What happened', 'ما الذي حدث')}<textarea className="form-control" maxLength={300} value={draft.summary} onChange={set('summary')} /></label>
      <Button type="submit" disabled={busy || draft.summary.trim().length < 5}>{l('Save incident', 'حفظ الواقعة')}</Button>
    </form>
  </>}</ReadState>
}

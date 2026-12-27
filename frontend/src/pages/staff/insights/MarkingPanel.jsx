import { useState } from 'react'
import Button from '../../../components/common/Button.jsx'
import { insightRequest, insightPost, insightError } from '../../../services/insights.js'
import { ownerOutcomes } from '../../../services/outcomes.js'
import { useExamCopy, useOwnerRead, ReadState } from '../exam-ui.jsx'
import { useInsightLanguage, Table } from './parts.jsx'
import { kindWords, statusWords } from './wording.js'

function ProposalForm({ institutionId, assessmentId, questions, busy, onSubmit }) {
  const { l, w } = useInsightLanguage()
  const [questionId, setQuestionId] = useState(''), [kind, setKind] = useState('answer_key')
  const [chosen, setChosen] = useState([]), [reason, setReason] = useState('')
  const [search, setSearch] = useState(''), [rows, setRows] = useState([]), [attempt, setAttempt] = useState(''), [marks, setMarks] = useState('')
  const question = questions.find(item => String(item.question) === questionId)
  const single = question && question.type !== 'multiple_select'
  const kinds = Object.keys(kindWords).filter(key => key !== 'also_accept' || single)
  const usesOptions = kind === 'answer_key' || kind === 'also_accept'
  const toggle = id => setChosen(current => kind === 'answer_key' && single ? [id]
    : current.includes(id) ? current.filter(value => value !== id) : [...current, id])
  async function find() {
    try {
      const data = await ownerOutcomes(institutionId, assessmentId, 'submissions', { search })
      setRows(data.results.filter(row => ['submitted', 'auto_submitted'].includes(row.submission_status)))
    } catch { setRows([]) }
  }
  function submit(event) {
    event.preventDefault()
    onSubmit({ question: Number(questionId), kind, reason,
      ...(usesOptions ? { option_ids: chosen } : {}),
      ...(kind === 'candidate_marks' ? { attempt: Number(attempt), marks } : {}) },
    () => { setChosen([]); setReason(''); setMarks('') })
  }
  const ready = question && reason.trim().length >= 5 && (!usesOptions || chosen.length) && (kind !== 'candidate_marks' || (attempt && marks !== ''))
  return <form className="exam-panel insight-form" onSubmit={submit}>
    <h2>{l('Propose a correction', 'اقتراح تصحيح')}</h2>
    <p>{l('Candidates’ answers are never edited. A second administrator must approve before any mark changes.', 'لا تُعدَّل إجابات المرشحين. يجب أن يعتمد مسؤول ثانٍ قبل تغيير أي درجة.')}</p>
    <label>{l('Question', 'السؤال')}<select className="form-control" value={questionId} onChange={event => { setQuestionId(event.target.value); setChosen([]); setKind('answer_key') }}>
      <option value="">{l('Choose a question', 'اختر سؤالًا')}</option>
      {questions.map(item => <option key={item.question} value={item.question}>{item.order}. {item.text.slice(0, 80)}</option>)}</select></label>
    <label>{l('Correction', 'نوع التصحيح')}<select className="form-control" value={kind} onChange={event => { setKind(event.target.value); setChosen([]) }}>
      {kinds.map(key => <option key={key} value={key}>{w(kindWords[key])}</option>)}</select></label>
    {question && usesOptions && <fieldset><legend>{kind === 'answer_key' ? l('Correct answer should be', 'الإجابة الصحيحة هي') : l('Also accept', 'اقبل أيضًا')}</legend>
      {question.options.map(option => <label className="insight-check" key={option.id}><input type={kind === 'answer_key' && single ? 'radio' : 'checkbox'} name="option" checked={chosen.includes(option.id)} onChange={() => toggle(option.id)} />
        <span dir="auto">{option.text}{option.is_correct && ` (${l('current key', 'المفتاح الحالي')})`}</span></label>)}</fieldset>}
    {kind === 'candidate_marks' && <>
      <label>{l('Find candidate', 'ابحث عن المرشح')}<span className="insight-search"><input className="form-control" value={search} onChange={event => setSearch(event.target.value)} /><Button variant="outline" onClick={find}>{l('Search', 'بحث')}</Button></span></label>
      <label>{l('Candidate', 'المرشح')}<select className="form-control" value={attempt} onChange={event => setAttempt(event.target.value)}><option value="">{l('Choose a candidate', 'اختر مرشحًا')}</option>
        {rows.map(row => <option key={row.attempt} value={row.attempt}>{row.name} · {row.candidate_id}</option>)}</select></label>
      <label>{l('Marks to award', 'الدرجة الممنوحة')}<input className="form-control" type="number" min="0" step="0.01" value={marks} onChange={event => setMarks(event.target.value)} /></label>
    </>}
    <label>{l('Reason (kept in the record)', 'السبب (يُحفظ في السجل)')}<textarea className="form-control" maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label>
    <Button type="submit" disabled={!ready || busy}>{l('Send for approval', 'إرسال للاعتماد')}</Button>
  </form>
}

export default function MarkingPanel({ institutionId, assessmentId, insight, onChanged }) {
  const { l, w } = useInsightLanguage()
  const { t } = useExamCopy()
  const base = `assessments/${assessmentId}/`
  const [busy, setBusy] = useState(false), [message, setMessage] = useState(''), [error, setError] = useState('')
  const [preview, setPreview] = useState(null), [notes, setNotes] = useState({})
  const state = useOwnerRead(`${institutionId}:marking:${assessmentId}`, signal => insightRequest(institutionId, `${base}grading/`, { signal }))
  async function act(path, body, done) {
    setBusy(true); setError(''); setMessage('')
    try {
      const data = await insightPost(institutionId, `${base}${path}`, body)
      done(data); state.retry()
    } catch (failure) { setError(insightError(failure)) }
    finally { setBusy(false) }
  }
  const decided = data => { setPreview(null); setMessage(l(`Done. ${data.changed} results changed.`, `تم. تغيرت ${data.changed} نتيجة.`)); onChanged() }
  const byId = Object.fromEntries(insight.questions.map(question => [question.question, question]))
  return <ReadState state={state} t={t}>{state.data && <>
    {error && <p role="alert" className="exam-error"><bdi>{error}</bdi></p>}{message && <p role="status">{message}</p>}
    <section className="exam-panel"><h2>{l('Grading status', 'حالة التصحيح')}</h2>
      {state.data.unmarked_count ? <>
        <p>{l(`Finished attempts without a result: ${state.data.unmarked_count}`, `محاولات منتهية بلا نتيجة: ${state.data.unmarked_count}`)}</p>
        <Button disabled={busy} onClick={() => act('grading/mark-missing/', {}, data => { setMessage(l(`Marked ${data.marked}; ${data.failed} failed; ${data.remaining} remaining.`, `صُحِّحت ${data.marked}، وتعذرت ${data.failed}، وبقيت ${data.remaining}.`)); onChanged() })}>{l('Mark them now', 'صحّحها الآن')}</Button>
        <Table label={l('Unmarked attempts', 'محاولات غير مصححة')} columns={[l('Candidate', 'المرشح'), l('ID', 'الرقم'), l('State', 'الحالة')]}>
          {state.data.unmarked.map(row => <tr key={row.attempt}><td><bdi>{row.name}</bdi></td><td><bdi>{row.candidate_id}</bdi></td><td>{w(statusWords[row.state])}</td></tr>)}</Table>
      </> : <p>{l('Every finished attempt has a result.', 'لكل محاولة منتهية نتيجة.')}</p>}
    </section>
    <section className="exam-panel"><h2>{l('Corrections', 'التصحيحات')}</h2>
      {!state.data.adjustments.length && <p>{l('No corrections have been proposed.', 'لم تُقترح أي تصحيحات.')}</p>}
      {state.data.adjustments.map(item => <article className="insight-record" key={item.id}>
        <header><strong>{l('Question', 'السؤال')} {byId[item.question]?.order ?? '—'} · {w(kindWords[item.kind])}</strong><span className="insight-flag">{w(statusWords[item.status])}</span></header>
        <p dir="auto">{item.reason}</p>
        <p className="insight-meta">{l('Proposed by', 'اقترحه')} <bdi>{item.proposed_by}</bdi>{item.decided_by && <> · {l('Decided by', 'قرره')} <bdi>{item.decided_by}</bdi></>}
          {item.changed > 0 && <> · {item.changed} {l('score changes recorded', 'تغييرات درجات مسجلة')}</>}{item.decision_note && <> · <bdi>{item.decision_note}</bdi></>}</p>
        {insight.permissions.approve && item.status === 'pending' && <div className="exam-actions">
          {item.mine ? <p>{l('Another administrator must approve this.', 'يجب أن يعتمده مسؤول آخر.')}</p> : <>
            <Button variant="outline" disabled={busy} onClick={() => act(`adjustments/${item.id}/preview/`, {}, data => setPreview({ id: item.id, ...data }))}>{l('Preview impact', 'معاينة الأثر')}</Button>
            <Button disabled={busy || preview?.id !== item.id} onClick={() => act(`adjustments/${item.id}/approve/`, {}, decided)}>{l('Approve and re-mark', 'اعتماد وإعادة التصحيح')}</Button></>}
          <Button variant="outline" disabled={busy} onClick={() => act(`adjustments/${item.id}/reject/`, {}, decided)}>{l('Reject', 'رفض')}</Button>
        </div>}
        {preview?.id === item.id && <p role="status">{l(`${preview.changed} of ${preview.remarked} results will change: ${preview.now_passing} newly pass, ${preview.now_failing} newly fail, average change ${preview.average_change} points.`,
          `ستتغير ${preview.changed} من ${preview.remarked} نتيجة: ${preview.now_passing} ينجحون، و${preview.now_failing} يرسبون، ومتوسط التغير ${preview.average_change} نقطة.`)}</p>}
        {insight.permissions.approve && item.status === 'applied' && <div className="insight-search">
          <input className="form-control" aria-label={l('Reason for reverting', 'سبب التراجع')} placeholder={l('Reason for reverting', 'سبب التراجع')} value={notes[item.id] || ''} onChange={event => setNotes({ ...notes, [item.id]: event.target.value })} />
          <Button variant="outline" disabled={busy || (notes[item.id] || '').trim().length < 5} onClick={() => act(`adjustments/${item.id}/revert/`, { note: notes[item.id] }, decided)}>{l('Revert', 'تراجع')}</Button></div>}
      </article>)}
    </section>
    {insight.permissions.answer_key && insight.questions.length > 0 && <ProposalForm institutionId={institutionId} assessmentId={assessmentId} questions={insight.questions} busy={busy}
      onSubmit={(body, reset) => act('adjustments/', body, () => { reset(); setMessage(l('Sent for approval.', 'أُرسل للاعتماد.')) })} />}
  </>}</ReadState>
}

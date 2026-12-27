import { useEffect, useRef, useState } from 'react'
import Button from '../../components/common/Button.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { staffApiFetch } from '../../services/api.js'
import './assessment-intelligence.css'

const root = 'assessment-intelligence/'
const get = (path, signal) => staffApiFetch(root + path, {signal, cache: 'no-store'})
const post = (path, body, signal) => staffApiFetch(root + path, {method: 'POST', body, signal})
const query = values => new URLSearchParams(Object.entries(values).filter(([, value]) => value !== '')).toString()

function useRead(path, revision) {
  const [state, setState] = useState({path: null, revision: -1})
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    get(path, controller.signal).then(data => {
      if (!controller.signal.aborted) setState({path, revision, data})
    }).catch(error => {
      if (!controller.signal.aborted) setState({path, revision, error: error.message})
    })
    return () => controller.abort()
  }, [path, revision])
  if (!path) return {}
  return state.path === path && state.revision === revision ? state : {loading: true}
}
function Notice({state, t, refresh}) {
  if (state.loading) return <p role="status">{t('Loading…', 'جار التحميل…')}</p>
  if (state.error) return <div role="alert">{t('Unable to load data.', 'تعذر تحميل البيانات.')} <Button variant="outline" onClick={refresh}>{t('Retry', 'إعادة المحاولة')}</Button></div>
  if (state.data && !state.data.results.length) return <p>{t('No records found.', 'لا توجد سجلات.')}</p>
  return null
}
function Pager({data, page, setPage, t}) {
  if (!data || data.count <= 25) return null
  return <div className="intel-actions"><Button variant="outline" disabled={!data.previous} onClick={() => setPage(page - 1)}>{t('Previous', 'السابق')}</Button><span>{page} / {Math.ceil(data.count / 25)}</span><Button variant="outline" disabled={!data.next} onClick={() => setPage(page + 1)}>{t('Next', 'التالي')}</Button></div>
}
function Table({headers, children}) {
  return <div className="intel-scroll" role="region" tabIndex={0} aria-label={headers.join(', ')}><table><thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}
function DecisionForm({action, actions, close, refresh, t}) {
  const [note, setNote] = useState(''), [choice, setChoice] = useState(actions[0][0]), [busy, setBusy] = useState(false), [error, setError] = useState('')
  const controller = useRef(null)
  useEffect(() => () => controller.current?.abort(), [])
  async function submit(event) {
    event.preventDefault()
    if (controller.current || !note.trim()) return
    const pending = new AbortController()
    controller.current = pending
    setBusy(true); setError('')
    try {
      await action(choice, note.trim(), pending.signal)
      if (!pending.signal.aborted) { refresh(); close() }
    } catch (e) {
      if (!pending.signal.aborted) setError(e.message)
    } finally {
      if (!pending.signal.aborted) { controller.current = null; setBusy(false) }
    }
  }
  return <form className="intel-decision" onSubmit={submit}>
    <label>{t('Action', 'الإجراء')}<select className="form-control" value={choice} onChange={e => setChoice(e.target.value)} disabled={busy}>{actions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    <label>{t('Reason / review note', 'السبب / ملاحظة المراجعة')}<textarea className="form-control" required maxLength={1000} value={note} disabled={busy} onChange={e => setNote(e.target.value)} /></label>
    {error && <p role="alert">{error}</p>}
    <div className="intel-actions"><Button type="submit" disabled={busy || !note.trim()}>{busy ? t('Saving…', 'جار الحفظ…') : t('Confirm', 'تأكيد')}</Button><Button variant="outline" type="button" disabled={busy} onClick={close}>{t('Cancel', 'إلغاء')}</Button></div>
  </form>
}
function ExamAnalytics({exam, role, t}) {
  const [kind, setKind] = useState('questions'), [page, setPage] = useState(1), [revision, setRevision] = useState(0), [target, setTarget] = useState(null)
  const refresh = () => setRevision(v => v + 1)
  const state = useRead('exams/' + exam.id + '/' + (kind === 'regrades' ? 'regrades/?' : 'analytics/?kind=' + kind + '&') + 'page=' + page, revision)
  const data = state.data
  const tabs = [['questions', t('Questions', 'الأسئلة')], ['topics', t('Topics', 'الموضوعات')], ['learners', t('Learners', 'المتعلمون')], ['regrades', t('Regrade requests', 'طلبات إعادة التصحيح')]]
  const counters = [t('Exposures', 'المحاولات'), t('Correct', 'صحيح'), t('Incorrect', 'خطأ'), t('Unanswered', 'بلا إجابة'), t('Invalid', 'غير صالح')]
  return <section className="intel-panel">
    <h2>{exam.title}</h2>
    <div className="intel-actions" role="group" aria-label={t('Analytics views', 'طرق عرض التحليل')}>{tabs.map(([value, label]) => <Button key={value} variant={kind === value ? 'primary' : 'outline'} aria-pressed={kind === value} onClick={() => {setKind(value); setPage(1); setTarget(null)}}>{label}</Button>)}</div>
    {data?.summary && <div className="intel-metrics">{[[t('Marked attempts', 'المحاولات المصححة'), data.summary.marked_attempts], [t('Distinct learners', 'المتعلمون'), data.summary.distinct_learners], [t('Passed attempts', 'المحاولات الناجحة'), data.summary.passed], [t('Mean score', 'متوسط النتيجة'), data.summary.mean_percentage == null ? '—' : Number(data.summary.mean_percentage).toFixed(1) + '%']].map(([label,value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>}
    <Notice state={state} t={t} refresh={refresh}/>
    {data?.results.length > 0 && (kind === 'questions' || kind === 'topics') && <><p>{t('Counts are per marked attempt, including retakes. Multiple-select option counts are not mutually exclusive.', 'الأعداد لكل محاولة مصححة بما في ذلك الإعادة. قد تتعدد الاختيارات في المحاولة الواحدة.')}</p><Table headers={[kind === 'questions' ? t('Question', 'السؤال') : t('Topic', 'الموضوع'), ...counters, ...(kind === 'questions' ? [t('Option selections (ID: count)', 'الاختيارات (الرقم: العدد)')] : [])]}>{data.results.map(row => <tr key={row.attempt_question__question_id ?? row.attempt_question__question__topic_id ?? 'untagged'}><td>{kind === 'questions' ? row.attempt_question__question__text : row.attempt_question__question__topic__name || t('Uncategorised', 'غير مصنف')}</td>{['exposures','correct','incorrect','unanswered','invalid'].map(k => <td key={k}>{row[k]}</td>)}{kind === 'questions' && <td>{row.selections.map(s => s.option + ': ' + s.count).join(' · ') || '—'}</td>}</tr>)}</Table></>}
    {data?.results.length > 0 && kind === 'learners' && <Table headers={[t('Learner', 'المتعلم'), t('Attempt', 'المحاولة'), t('Score', 'النتيجة'), t('Status', 'الحالة'), t('Action', 'الإجراء')]}>{data.results.map(row => <tr key={row.id}><td>{row.candidate__first_name} {row.candidate__last_name}<small>{row.candidate__candidate_id}</small></td><td>{row.attempt__attempt_number}</td><td>{row.marks_obtained}/{row.total_marks} ({row.percentage}%)</td><td>{row.status}</td><td><Button variant="outline" onClick={() => setTarget(row)}>{t('Request regrade', 'طلب إعادة التصحيح')}</Button></td></tr>)}</Table>}
    {data?.results.length > 0 && kind === 'regrades' && <Table headers={[t('Result', 'النتيجة'), t('Reason', 'السبب'), t('Status', 'الحالة'), t('Before / after', 'قبل / بعد'), t('Action', 'الإجراء')]}>{data.results.map(row => <tr key={row.id}><td>#{row.result}</td><td>{row.reason}<small>{row.decision_note}</small></td><td>{row.state}</td><td>{row.before.score}/{row.before.maximum} → {row.after.score ?? '—'}</td><td>{row.state === 'pending' && !row.requested_by_self && ['institution_admin','platform_admin'].includes(role) ? <Button variant="outline" onClick={() => setTarget(row)}>{t('Review request', 'مراجعة الطلب')}</Button> : '—'}</td></tr>)}</Table>}
    {target && <DecisionForm key={kind + target.id} actions={kind === 'learners' ? [['request', t('Request reviewed regrade', 'طلب إعادة التصحيح')]] : [['applied', t('Approve server regrade', 'الموافقة على إعادة التصحيح')], ['rejected', t('Reject request', 'رفض الطلب')]]} action={(decision,note,signal) => kind === 'learners' ? post('results/' + target.id + '/regrade/',{reason:note},signal) : post('regrades/' + target.id + '/decide/',{decision,note},signal)} close={() => setTarget(null)} refresh={() => {if (kind === 'learners') {setKind('regrades'); setPage(1)} refresh()}} t={t}/>}
    <Pager data={data} page={page} setPage={value => {setPage(value); setTarget(null)}} t={t}/>
  </section>
}
function AssessmentPanel({role, t}) {
  const [search, setSearch] = useState(''), [group,setGroup] = useState(''), [subject,setSubject] = useState(''), [page,setPage] = useState(1), [exam,setExam] = useState(null), [revision,setRevision] = useState(0)
  const state = useRead('exams/?' + query({search, group, subject, page}), revision)
  const filters = () => {setPage(1); setExam(null)}
  return <><section className="intel-panel">
    <h2>{t('Select assessment', 'اختر التقييم')}</h2>
    <div className="intel-filters"><label>{t('Search', 'بحث')}<input className="form-control" type="search" maxLength={100} value={search} onChange={e => {setSearch(e.target.value); filters()}}/></label>
    <label>{t('Class', 'الفصل')}<select className="form-control" value={group} onChange={e => {setGroup(e.target.value); filters()}}><option value="">{t('All classes', 'كل الفصول')}</option>{(state.data?.groups || []).map(g => <option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
    <label>{t('Subject', 'المادة')}<select className="form-control" value={subject} onChange={e => {setSubject(e.target.value); filters()}}><option value="">{t('All subjects', 'كل المواد')}</option>{(state.data?.subjects || []).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label></div>
    <Notice state={state} t={t} refresh={() => setRevision(v => v+1)}/>
    <div className="intel-exams">{state.data?.results.map(row => <Button variant={exam?.id === row.id ? 'primary' : 'outline'} key={row.id} aria-pressed={exam?.id === row.id} onClick={() => setExam(row)}>{row.title} · {row.subject__name}</Button>)}</div>
    <Pager data={state.data} page={page} setPage={setPage} t={t}/>
  </section>{exam && <ExamAnalytics key={exam.id} exam={exam} role={role} t={t}/>}</>
}
function IncidentPanel({t}) {
  const [page,setPage] = useState(1), [filter,setFilter] = useState('open'), [revision,setRevision] = useState(0), [target,setTarget] = useState(null)
  const state = useRead('incidents/?' + query({page,state:filter}),revision)
  const refresh = () => setRevision(v => v+1)
  return <section className="intel-panel"><h2>{t('Integrity incident review', 'مراجعة أحداث النزاهة')}</h2><p>{t('Browser signals are observations, not proof of misconduct. Reviewing them does not change marks or attempts.', 'إشارات المتصفح ملاحظات وليست دليلاً على المخالفة. المراجعة لا تغير الدرجات أو المحاولات.')}</p>
    <label>{t('Review status', 'حالة المراجعة')}<select className="form-control" value={filter} onChange={e => {setFilter(e.target.value);setPage(1);setTarget(null)}}><option value="open">{t('Open', 'مفتوح')}</option><option value="reviewed">{t('Reviewed', 'تمت المراجعة')}</option><option value="all">{t('All', 'الكل')}</option></select></label>
    <Notice state={state} t={t} refresh={refresh}/>
    {state.data?.results.length > 0 && <Table headers={[t('Assessment / learner', 'التقييم / المتعلم'), t('Signals', 'الإشارات'), t('Status', 'الحالة'), t('Action', 'الإجراء')]}>{state.data.results.map(row => <tr key={row.id}><td>{row.assessment}<small>{row.candidate_id} · #{row.attempt_number}</small></td><td>{Object.entries(row.signals).map(([signal,count]) => <small key={signal}>{signal.replaceAll('_',' ')}: {count}</small>)}</td><td>{row.state} · {row.attempt_status}<small>{row.review?.note}</small></td><td>{row.state === 'open' && row.attempt_status !== 'in_progress' && <Button variant="outline" onClick={() => setTarget(row)}>{t('Review', 'مراجعة')}</Button>}</td></tr>)}</Table>}
    {target && <DecisionForm key={target.id} actions={[[ 'resolved', t('Record reviewed', 'تسجيل المراجعة')], ['dismissed', t('Dismiss', 'استبعاد')]]} action={(status,note,signal) => post('incidents/' + target.id + '/review/', {state:status,note},signal)} close={() => setTarget(null)} refresh={refresh} t={t}/>}
    <Pager data={state.data} page={page} setPage={value => {setPage(value);setTarget(null)}} t={t}/>
  </section>
}
function WorkspacePanel({assessment, integrity, role, t}) {
  const [tab,setTab] = useState(assessment ? 'assessment' : 'integrity')
  return <section className="exam-page intelligence"><header className="exam-heading"><div><h1>{t('Assessment Intelligence', 'ذكاء التقييم')}</h1></div></header>
    <div className="intel-actions">{assessment && <Button variant={tab === 'assessment' ? 'primary' : 'outline'} onClick={() => setTab('assessment')}>{t('Assessment analysis', 'تحليل التقييم')}</Button>}{integrity && <Button variant={tab === 'integrity' ? 'primary' : 'outline'} onClick={() => setTab('integrity')}>{t('Integrity', 'النزاهة')}</Button>}</div>
    {tab === 'assessment' && assessment && <AssessmentPanel role={role} t={t}/>}
    {tab === 'integrity' && integrity && <IncidentPanel t={t}/>}
  </section>
}
export default function AssessmentIntelligencePage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t } = useLanguageMode()
  const institution = currentWorkspace?.institution
  const capabilities = institution?.access?.capabilities
  const assessment = capabilities?.advanced_assessment?.allowed === true
  const integrity = capabilities?.advanced_integrity?.allowed === true
  if (!institution || institution.workspace_mode === 'managed_exam' || !['institution_admin','platform_admin','examiner'].includes(currentRole) || (!assessment && !integrity)) return <p role="status">{t('This feature is unavailable.', 'هذه الميزة غير متاحة.')}</p>
  return <WorkspacePanel key={[institution.id,currentRole,assessment,integrity].join(':')} assessment={assessment} integrity={integrity} role={currentRole} t={t}/>
}

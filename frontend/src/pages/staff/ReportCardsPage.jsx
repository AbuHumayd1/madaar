import { useEffect, useRef, useState } from 'react'
import Button from '../../components/common/Button.jsx'
import PageHeader from '../../components/common/PageHeader.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'
import './report-cards.css'

const root = 'academic-records/'
const statusLabel = (state, t) => ({draft: t('Draft', 'مسودة'), published: t('Published', 'منشور'), withdrawn: t('Withdrawn', 'مسحوب')})[state] || state
function params(values) {
  return new URLSearchParams(Object.entries(values).filter(([, value]) => value !== '' && value != null)).toString()
}
function useReportRead(key, request) {
  const [state, setState] = useState({key: null, data: null, error: ''})
  const [version, setVersion] = useState(0)
  const refresh = () => setVersion(v => v + 1)
  useEffect(() => {
    if (!key) return undefined
    const controller = new AbortController()
    setState({key, data: null, error: ''})
    request(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({key, data, error: ''})
    }).catch(error => {
      if (!controller.signal.aborted) setState({key, data: null, error: error.message})
    })
    return () => controller.abort()
  }, [key, version])
  return {...(state.key === key ? state : {data: null, error: ''}), loading: Boolean(key && (state.key !== key || (!state.data && !state.error))), refresh}
}
function ReadNotice({state, t}) {
  if (state.loading) return <p role="status">{t('Loading…', 'جار التحميل…')}</p>
  if (state.error) return <div role="alert" className="report-error">{t('Could not load records.', 'تعذر تحميل السجلات.')} <Button variant="outline" onClick={state.refresh}>{t('Retry', 'إعادة المحاولة')}</Button></div>
  return null
}
export function ReportDocument({card, t}) {
  const s = card.snapshot
  return <article className="report-document report-print-target">
    <header><div><h2>{t('Academic report card', 'بطاقة التقرير الأكاديمي')}</h2><p>{s.institution}</p></div><span className="report-status">{statusLabel(card.state, t)} · {t('Revision', 'الإصدار')} {card.revision}</span></header>
    <dl>{[[t('Learner', 'المتعلم'), s.learner], [t('Candidate ID', 'رقم الطالب'), s.candidate_id], [t('Class', 'الفصل'), s.group], [t('Academic session', 'السنة الدراسية'), s.session], [t('Period', 'الفترة'), s.period], [t('Dates', 'التواريخ'), s.starts_on + ' – ' + s.ends_on]].map(([label,value]) => <div key={label}><dt>{label}</dt><dd><bdi>{value}</bdi></dd></div>)}</dl>
    <section><h2>{t('Recorded assessment results', 'نتائج التقييم المسجلة')}</h2><div className="report-table-wrap" role="region" aria-label={t('Assessment results', 'نتائج التقييم')} tabIndex={0}><table className="report-table"><thead><tr>{[[ 'Subject', 'المادة'], ['Assessment', 'التقييم'], ['Marks', 'الدرجات'], ['Percentage', 'النسبة'], ['Grade', 'التقدير']].map(label => <th key={label[0]} scope="col">{t(...label)}</th>)}</tr></thead><tbody>{s.results.map(row => <tr key={row.result_id}><td>{row.subject}</td><td>{row.assessment}<small className="report-muted">{t('Attempt', 'المحاولة')} {row.attempt}</small></td><td><bdi>{row.score} / {row.maximum}</bdi></td><td>{row.percentage}%</td><td>{row.grade}</td></tr>)}</tbody></table></div><p className="report-muted">{t('This report includes selected released assessments only; no term average or rank is inferred.', 'يتضمن التقرير التقييمات المنشورة المختارة فقط، ولا يستنتج معدلًا أو ترتيبًا للفترة.')}</p></section>
    <section><h2>{t('Recorded attendance', 'الحضور المسجل')}</h2><dl>{[['present','Present','حاضر'],['late','Late','متأخر'],['absent','Absent','غائب'],['excused','Excused','بعذر']].map(([key,en,ar]) => <div key={key}><dt>{t(en,ar)}</dt><dd>{s.attendance[key]}</dd></div>)}</dl><p className="report-muted">{t('Counts reflect recorded days, not all possible school days.', 'تعكس الأعداد الأيام المسجلة وليست جميع أيام الدراسة.')}</p></section>
    {s.remark && <section><h2>{t('Administrator remark', 'ملاحظة الإدارة')}</h2><p style={{whiteSpace:'pre-wrap'}}>{s.remark}</p></section>}
    {card.published_at && <p className="report-muted">{t('Published', 'نشر في')}: {new Date(card.published_at).toLocaleDateString()}</p>}
  </article>
}
export function StaffReportCards() {
  const { label: t } = useLanguageMode()
  const { currentWorkspace, currentRole } = useWorkspace()
  const id = currentWorkspace?.institution.id
  const allowed = ['institution_admin','platform_admin'].includes(currentRole) && currentWorkspace?.institution.workspace_mode !== 'managed_exam' && currentWorkspace?.institution.access?.capabilities?.report_cards?.allowed === true
  const [period,setPeriod] = useState('')
  const [group,setGroup] = useState('')
  const [search,setSearch] = useState('')
  const [query,setQuery] = useState('')
  const [page,setPage] = useState(1)
  const [enrolment,setEnrolment] = useState('')
  const [chosen,setChosen] = useState([])
  const [remark,setRemark] = useState('')
  const [active,setActive] = useState(null)
  const [busy,setBusy] = useState(false)
  const pending = useRef(false)
  const [error,setError] = useState('')
  const [confirmation,setConfirmation] = useState(null)
  const optionsKey = allowed && id ? params({institution:id,period,group,page,search:query}) : null
  const options = useReportRead(optionsKey, signal => staffApiFetch(root+'options/?'+optionsKey,{signal}))
  const cardsKey = allowed && id && period && enrolment ? params({institution:id,period,enrolment}) : null
  const records = useReportRead(cardsKey, signal => staffApiFetch(root+'cards/?'+cardsKey,{signal}))
  const cards = records.data?.cards || []
  const current = cards.find(c => ['draft','published'].includes(c.state))
  const selected = cards.find(c => c.id===active) || current || cards[0]
  function clearLearner() {setEnrolment('');setChosen([]);setRemark('');setActive(null);setError('');setConfirmation(null)}
  function changeContext(setter,value) {setter(value);setPage(1);setQuery('');setSearch('');clearLearner()}
  function choose(row) {
    setChosen(previous => previous.includes(row.result_id) ? previous.filter(id => id!==row.result_id) : [...previous.filter(id=>!records.data.results.some(r=>r.result_id===id && r.assessment_id===row.assessment_id)),row.result_id])
  }
  async function mutate(path,body) {
    if(pending.current) return
    pending.current=true;setBusy(true);setError('');setConfirmation(null)
    try {
      const card=await staffApiFetch(root+path,{method:'POST',body})
      setActive(card.id);setChosen([]);setRemark('');records.refresh()
    } catch (e) {
      const detail = e.data?.detail || e.data?.result_ids || e.data?.non_field_errors
      setError(Array.isArray(detail)?detail.join(' '):typeof detail==='string'?detail:e.message)
    } finally {pending.current=false;setBusy(false)}
  }
  if(!allowed) return <section className="report-workspace"><PageHeader title={t('Report cards','بطاقات التقارير')} /><p role="status">{t('Report cards are unavailable for this workspace or role.','بطاقات التقارير غير متاحة لهذه المؤسسة أو لهذا الدور.')}</p></section>
  return <section className="report-workspace">
    <div className="report-no-print"><PageHeader title={t('Academic records & report cards','السجلات الأكاديمية وبطاقات التقارير')} description={t('Prepare a term report from verified results and recorded attendance.','أعد تقرير الفترة من النتائج المعتمدة والحضور المسجل.')} /></div>
    <div className="report-panel report-no-print">
      <div className="report-controls">
        <label>{t('Academic period','الفترة الدراسية')}<select disabled={busy} value={period} onChange={e=>changeContext(setPeriod,e.target.value)}><option value="">{t('Select period','اختر الفترة')}</option>{options.data?.periods.map(p=><option key={p.id} value={p.id}>{p.session} · {p.name}</option>)}</select></label>
        <label>{t('Class','الفصل')}<select disabled={busy} value={group} onChange={e=>changeContext(setGroup,e.target.value)}><option value="">{t('Select class','اختر الفصل')}</option>{options.data?.groups.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
        <form className="report-controls" onSubmit={e=>{e.preventDefault();setQuery(search);setPage(1);clearLearner()}}><label>{t('Find learner','ابحث عن المتعلم')}<input type="search" value={search} maxLength={100} onChange={e=>setSearch(e.target.value)} disabled={busy||!period||!group}/></label><Button type="submit" variant="outline" disabled={busy||!period||!group}>{t('Search','بحث')}</Button></form>
        <label>{t('Learner','المتعلم')}<select disabled={busy||!period||!group||options.loading} value={enrolment} onChange={e=>{clearLearner();setEnrolment(e.target.value)}}><option value="">{t('Select learner','اختر متعلمًا')}</option>{options.data?.learners.map(l=><option key={l.id} value={l.id}>{l.name} · {l.candidate_id} · {l.start}</option>)}</select></label>
      </div>
      <ReadNotice state={options} t={t}/>
      {period&&group&&options.data&&<div className="report-actions"><Button variant="outline" disabled={page===1||busy} onClick={()=>{clearLearner();setPage(p=>p-1)}}>{t('Previous','السابق')}</Button><span>{page}</span><Button variant="outline" disabled={!options.data.has_more||busy} onClick={()=>{clearLearner();setPage(p=>p+1)}}>{t('Next','التالي')}</Button>{!options.data.learners.length&&<span>{t('No matching enrolments','لا توجد تسجيلات مطابقة')}</span>}</div>}
    </div>
    <div className="report-no-print"><ReadNotice state={records} t={t}/></div>
    {records.data&&<div className="report-panel report-no-print">
      <h2>{t('Report card revisions','إصدارات بطاقة التقرير')}</h2>
      {!!cards.length&&<div className="report-history">{cards.map(c=><Button key={c.id} variant={c.id===selected?.id?'primary':'outline'} onClick={()=>{setActive(c.id);setConfirmation(null)}}>{c.revision} · {statusLabel(c.state,t)}</Button>)}</div>}
      {!current&&<><h2>{t('Select verified results','اختر النتائج المعتمدة')}</h2><p className="report-muted">{t('Choose one released attempt per assessment.','اختر محاولة منشورة واحدة لكل تقييم.')}</p>{records.data.results_truncated&&<p role="alert">{t('Only the first 500 results are shown.','تظهر أول ٥٠٠ نتيجة فقط.')}</p>}
      {!records.data.results.length?<p>{t('No released class assessment results in this period.','لا توجد نتائج تقييم منشورة لهذا الفصل خلال الفترة.')}</p>:<div className="report-results">{records.data.results.map(row=><label className="report-choice" key={row.result_id}><input type="checkbox" checked={chosen.includes(row.result_id)} disabled={busy} onChange={()=>choose(row)}/><div><strong>{row.assessment}</strong><small>{row.subject} · {t('Attempt','المحاولة')} {row.attempt}</small></div><bdi>{row.score}/{row.maximum}</bdi></label>)}</div>}
      <label className="report-remark">{t('Administrator remark (optional)','ملاحظة الإدارة (اختيارية)')}<textarea maxLength={1000} value={remark} disabled={busy} onChange={e=>setRemark(e.target.value)}/></label>
      <div className="report-actions"><Button disabled={busy||!chosen.length||chosen.length>100} onClick={()=>mutate('cards/',{period:Number(period),enrolment:Number(enrolment),result_ids:chosen,remark})}>{t('Create draft','إنشاء مسودة')}</Button></div></>}
      {selected&&<div className="report-actions">{selected.state==='draft'&&<Button disabled={busy} onClick={()=>setConfirmation('publish')}>{t('Publish report card','نشر بطاقة التقرير')}</Button>}{['draft','published'].includes(selected.state)&&<Button variant="outline" disabled={busy} onClick={()=>setConfirmation('withdraw')}>{t('Withdraw','سحب')}</Button>}<Button variant="outline" onClick={()=>window.print()}>{t('Print / Save PDF','طباعة / حفظ PDF')}</Button></div>}
      {confirmation&&<div role="alert" className="report-actions"><span>{confirmation==='publish'?t('Release this report to the learner?','نشر التقرير للمتعلم؟'):t('Withdraw this revision? It will remain in history.','سحب هذا الإصدار؟ سيبقى في السجل.')}</span><Button disabled={busy} onClick={()=>mutate('cards/'+selected.id+'/'+confirmation+'/',{})}>{t('Confirm','تأكيد')}</Button><Button variant="outline" onClick={()=>setConfirmation(null)}>{t('Cancel','إلغاء')}</Button></div>}
      {error&&<p className="report-error" role="alert">{error}</p>}
    </div>}
    {selected&&<ReportDocument card={selected} t={t}/>}
  </section>
}
export function StudentReportCards(){
  const {label:t}=useLanguageMode()
  const {user}=useAuth()
  const records=useReportRead(user?.id?String(user.id):null,signal=>apiFetch(root+'my/',{signal}))
  const [active,setActive]=useState(null)
  const selected=records.data?.find(c=>c.id===active)||records.data?.[0]
  return <section className="report-workspace"><div className="report-no-print"><PageHeader title={t('My report cards','بطاقات تقاريري')}/><ReadNotice state={records} t={t}/>{records.data&&!records.data.length&&<p>{t('No published report cards yet.','لا توجد بطاقات تقارير منشورة بعد.')}</p>}{selected&&<div className="report-panel"><label>{t('Select report','اختر التقرير')} <select value={selected.id} onChange={e=>setActive(Number(e.target.value))}>{records.data.map(c=><option key={c.id} value={c.id}>{c.snapshot.institution} · {c.snapshot.learner} · {c.snapshot.session} · {c.snapshot.period}</option>)}</select></label><div className="report-actions"><Button variant="outline" onClick={records.refresh}>{t('Refresh','تحديث')}</Button><Button variant="outline" onClick={()=>window.print()}>{t('Print / Save PDF','طباعة / حفظ PDF')}</Button></div></div>}</div>{selected&&<ReportDocument card={selected} t={t}/>}</section>
}

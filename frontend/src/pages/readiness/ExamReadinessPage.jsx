import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Button from '../../components/common/Button.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'
import ReadinessExtensions from './ReadinessExtensions.jsx'
import './exam-readiness.css'

const root = 'exam-readiness/'
const boards = ['jamb', 'waec', 'neco', 'nbais']
const query = values => new URLSearchParams(Object.entries(values).filter(([, v]) => v !== '' && v != null)).toString()
const pct = value => value == null ? '—' : Number(value).toFixed(1) + '%'
const fetchStaff = (path, signal) => staffApiFetch(path, {signal, cache:'no-store'})
const fetchStudent = (path, signal) => apiFetch(path, {signal, cache:'no-store'})

function useRead(path, revision, read) {
  const [state,setState] = useState({path:null, revision:-1})
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    read(path,controller.signal).then(data => {
      if (!controller.signal.aborted) setState({path,revision,data})
    }).catch(error => {
      if (!controller.signal.aborted) setState({path,revision,error})
    })
    return () => controller.abort()
  }, [path,revision,read])
  if (!path) return {}
  return state.path === path && state.revision === revision ? state : {loading:true}
}

function useMutation(refresh) {
  const [busy,setBusy] = useState(false), [error,setError] = useState('')
  const active = useRef(null)
  useEffect(() => () => active.current?.abort(), [])
  async function mutate(path,body,onSuccess=()=>{}) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true);setError('')
    try {
      await staffApiFetch(root+path,{method:'POST',body,signal:controller.signal})
      if (!controller.signal.aborted) {onSuccess(); refresh()}
    } catch (err) {
      if (!controller.signal.aborted) setError(err.message)
    } finally {
      if (!controller.signal.aborted) {active.current=null;setBusy(false)}
    }
  }
  return {mutate,busy,error}
}

function Notice({state,t,refresh}) {
  if (state.loading) return <p role="status">{t('Loading…','جار التحميل…')}</p>
  if (state.error?.status === 403) return <p role="status">{t('Exam readiness is not available for your account.','الاستعداد للاختبارات غير متاح لحسابك.')}</p>
  if (state.error) return <p role="alert">{t('Unable to load records.','تعذر تحميل السجلات.')} <Button variant="outline" onClick={refresh}>{t('Retry','إعادة المحاولة')}</Button></p>
  if (state.data?.results?.length === 0) return <p>{t('No assessments found.','لا توجد تقييمات.')}</p>
}
function Pager({data,page,setPage,t}) {
  if (!data || data.count <= 25) return null
  return <div className="readiness-actions"><Button variant="outline" disabled={!data.previous} onClick={()=>setPage(page-1)}>{t('Previous','السابق')}</Button><span>{page} / {Math.ceil(data.count/25)}</span><Button variant="outline" disabled={!data.next} onClick={()=>setPage(page+1)}>{t('Next','التالي')}</Button></div>
}
function BoardFilter({value,onChange,t}) {
  return <div className="readiness-actions" role="group" aria-label={t('Examination board','جهة الاختبار')}>{['',...boards].map(board=><Button key={board||'all'} variant={board===value?'primary':'outline'} aria-pressed={board===value} onClick={()=>onChange(board)}>{board ? board.toUpperCase() : t('All','الكل')}</Button>)}</div>
}
function SubjectFilter({data,value,onChange,t}) {
  return <label>{t('Subject','المادة')}<select className="form-control" value={value} onChange={e=>onChange(e.target.value)}><option value="">{t('All subjects','كل المواد')}</option>{(data?.subjects||[]).map(s=><option key={s.subject_id} value={s.subject_id}>{s.subject__name}</option>)}</select></label>
}
function Table({head,children}) {
  return <div className="readiness-table" role="region" tabIndex={0} aria-label={head.join(', ')}><table><thead><tr>{head.map(h=><th key={h} scope="col">{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}
function ExamLabel({row,t}) {
  return <div className="readiness-exam-label"><strong>{row.title}</strong><small>{row.subject} · {row.purpose==='mock'?t('Mock','اختبار تجريبي'):t('Practice','تدريب')} · {row.board.toUpperCase()}</small></div>
}

function StaffLearners({profile,t,close}) {
  const [page,setPage]=useState(1),[revision,setRevision]=useState(0)
  const state=useRead(root+'profiles/'+profile.id+'/learners/?page='+page,revision,fetchStaff)
  return <section className="readiness-panel"><div className="readiness-heading"><h2>{profile.title}</h2><Button variant="outline" onClick={close}>{t('Close','إغلاق')}</Button></div>
    <p>{t('Latest released attempt per learner.','آخر محاولة منشورة لكل متعلم.')}</p>
    <Notice state={state} t={t} refresh={()=>setRevision(v=>v+1)}/>
    {state.data?.results.length>0 && <Table head={[t('Learner','المتعلم'),t('Score','النتيجة'),t('Target','الهدف')]}>{state.data.results.map(row=><tr key={row.candidate_id}><td>{row.name}<small>{row.candidate_id}</small></td><td>{row.score}/{row.maximum} · {pct(row.percentage)}</td><td>{row.target_met==null?'—':row.target_met?t('Met','تحقق'):t('Below target','دون الهدف')}</td></tr>)}</Table>}
    <Pager data={state.data} page={page} setPage={setPage} t={t}/>
  </section>
}
function Registration({exam,t,close,refresh}) {
  const [board,setBoard]=useState('jamb'), [target,setTarget]=useState('')
  const {mutate,busy,error}=useMutation(refresh)
  const purpose=exam.assessment_type==='mock_exam'?'mock':'practice'
  return <form className="readiness-registration" onSubmit={event=>{event.preventDefault();mutate('profiles/',{assessment:exam.id,board,purpose,target_percentage:target===''?null:target},close)}}>
    <h3>{exam.title}</h3><label>{t('Examination board','جهة الاختبار')}<select className="form-control" value={board} disabled={busy} onChange={e=>setBoard(e.target.value)}>{boards.map(v=><option key={v} value={v}>{v.toUpperCase()}</option>)}</select></label>
    <label>{t('Institution target percentage (optional)','النسبة المستهدفة للمؤسسة (اختياري)')}<input className="form-control" type="number" min="0" max="100" step="0.01" value={target} disabled={busy} onChange={e=>setTarget(e.target.value)}/></label>
    <p>{t('Use institution-authored or authorized material. This is an internal preparation assessment, not an official examination or score prediction.','استخدم مواد المؤسسة أو المواد المصرح بها. هذا تقييم تدريبي داخلي وليس اختبارًا رسميًا أو تنبؤًا بالنتيجة.')}</p>
    {error&&<p role="alert">{error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy}>{t('Register assessment','تسجيل التقييم')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
  </form>
}
function StaffPanel({t}) {
  const [view,setView]=useState('profiles'),[board,setBoard]=useState(''),[subject,setSubject]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[selected,setSelected]=useState(null),[learnerProfile,setLearnerProfile]=useState(null)
  const refresh=()=>setRevision(v=>v+1)
  const state=useRead(root+view+'/?'+query({board:view==='profiles'?board:'',subject,search,page}),revision,fetchStaff)
  const mutation=useMutation(refresh)
  function reset() {setPage(1);setSelected(null);setLearnerProfile(null)}
  function chooseView(v) {setView(v);setSubject('');reset()}
  return <section className="readiness-page exam-page">
    <header className="exam-heading"><div><h1>{t('External Exam Readiness','الاستعداد للاختبارات الخارجية')}</h1><p>{t('Register approved practice tests and mocks for JAMB, WAEC, NECO or NBAIS preparation.','سجّل الاختبارات التدريبية المعتمدة للتحضير لاختبارات JAMB وWAEC وNECO وNBAIS.')}</p></div><Button as={Link} to="/app/exams/new" variant="outline">{t('Create assessment','إنشاء تقييم')}</Button></header>
    <div className="readiness-actions"><Button variant={view==='profiles'?'primary':'outline'} onClick={()=>chooseView('profiles')}>{t('Preparation catalogue','قائمة التدريبات')}</Button><Button variant={view==='catalogue'?'primary':'outline'} onClick={()=>chooseView('catalogue')}>{t('Register existing assessment','تسجيل تقييم موجود')}</Button></div>
    <section className="readiness-panel">
      {view==='profiles'&&<BoardFilter value={board} onChange={v=>{setBoard(v);reset()}} t={t}/>}
      <label>{t('Search assessments','بحث في التقييمات')}<input className="form-control" type="search" maxLength={100} value={search} onChange={e=>{setSearch(e.target.value);reset()}}/></label>
      <SubjectFilter data={state.data} value={subject} onChange={v=>{setSubject(v);reset()}} t={t}/>
      <Notice state={state} t={t} refresh={refresh}/>
      {mutation.error&&<p role="alert">{mutation.error}</p>}
      {view==='catalogue'&&state.data?.results.map(exam=><div className="readiness-row" key={exam.id}><div><strong>{exam.title}</strong><small>{exam.subject__name}</small></div><Button variant="outline" onClick={()=>setSelected(exam)}>{t('Select','اختيار')}</Button></div>)}
      {selected&&view==='catalogue'&&<Registration key={selected.id} exam={selected} t={t} close={()=>setSelected(null)} refresh={()=>{chooseView('profiles');refresh()}}/>}
      {view==='profiles'&&state.data?.results.length>0&&<Table head={[t('Assessment','التقييم'),t('Released learners','المتعلمون ذوو النتائج المنشورة'),t('Mean score','متوسط الدرجات'),t('Local target','الهدف المحلي'),t('Status','الحالة'),t('Actions','الإجراءات')]}>{state.data.results.map(row=><tr key={row.id}><td><ExamLabel row={row} t={t}/></td><td>{row.evidence.learners}</td><td>{pct(row.evidence.mean_percentage)}</td><td>{pct(row.target_percentage)}</td><td>{!row.eligible?t('Unavailable','غير متاح'):row.is_active?t('Active','نشط'):t('Paused','متوقف')}</td><td><div className="readiness-actions">
        {row.is_active&&row.eligible&&<Button variant="outline" onClick={()=>setLearnerProfile(row)}>{t('Learners','المتعلمون')}</Button>}
        <Button variant="outline" disabled={mutation.busy||(!row.eligible&&!row.is_active)} onClick={()=>mutation.mutate('profiles/'+row.id+'/activation/',{active:!row.is_active},()=>setLearnerProfile(null))}>{row.is_active?t('Pause','إيقاف'):t('Enable','تفعيل')}</Button>
      </div></td></tr>)}</Table>}
      <Pager data={state.data} page={page} setPage={v=>{setPage(v);setSelected(null);setLearnerProfile(null)}} t={t}/>
    </section>
    <ReadinessExtensions staff={true} t={t}/>
    {learnerProfile&&<StaffLearners key={learnerProfile.id} profile={learnerProfile} t={t} close={()=>setLearnerProfile(null)}/>}
    <p className="readiness-note">{t('Internal preparation evidence only. Scores are not official JAMB, WAEC, NECO or NBAIS marks, grades, or predictions.','أدلة تدريبية داخلية فقط. الدرجات ليست نتائج رسمية أو توقعات لاختبارات JAMB أو WAEC أو NECO أو NBAIS.')}</p>
  </section>
}
function TopicPanel({profile,t,close}) {
  const [page,setPage]=useState(1),[revision,setRevision]=useState(0)
  const state=useRead(root+'my/'+profile.id+'/topics/?page='+page,revision,fetchStudent)
  return <section className="readiness-panel"><div className="readiness-heading"><h2>{t('Topic review','مراجعة الموضوعات')} · {profile.title}</h2><Button variant="outline" onClick={close}>{t('Close','إغلاق')}</Button></div>
    <Notice state={state} t={t} refresh={()=>setRevision(v=>v+1)}/>
    {state.data?.results.length>0&&<Table head={[t('Topic','الموضوع'),t('Questions','الأسئلة'),t('Correct','صحيح'),t('Incorrect','خطأ'),t('Unanswered','بلا إجابة'),t('Invalid','غير صالح')]}>{state.data.results.map(row=><tr key={row.attempt_question__question__topic_id??'untagged'}><td>{row.attempt_question__question__topic__name||t('Uncategorised','غير مصنف')}</td>{['exposures','correct','incorrect','unanswered','invalid'].map(key=><td key={key}>{row[key]}</td>)}</tr>)}</Table>}
    <Pager data={state.data} page={page} setPage={setPage} t={t}/>
  </section>
}
function StudentPanel({t}) {
  const [board,setBoard]=useState(''),[subject,setSubject]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[selected,setSelected]=useState(null)
  const state=useRead(root+'my/?'+query({board,subject,search,page}),revision,fetchStudent)
  const exams=useRead(state.data?'candidate/me/exams/':null,revision,fetchStudent)
  const available=new Map((exams.data?.exams||[]).map(exam=>[exam.id,exam]))
  const summary=state.data?.summary
  function reset(){setPage(1);setSelected(null)}
  return <section className="student-page readiness-page"><header><h1>{t('Exam Readiness','الاستعداد للاختبارات')}</h1><p>{t('Your assigned practice tests and mock examinations.','اختباراتك التدريبية والتجريبية المخصصة لك.')}</p></header>
    <BoardFilter value={board} onChange={v=>{setBoard(v);reset()}} t={t}/>
    <label>{t('Search assessments','بحث في التقييمات')}<input className="form-control" type="search" maxLength={100} value={search} onChange={e=>{setSearch(e.target.value);reset()}}/></label>
    <SubjectFilter data={state.data} value={subject} onChange={v=>{setSubject(v);reset()}} t={t}/>
    <Notice state={state} t={t} refresh={()=>setRevision(v=>v+1)}/>
    {summary&&<div className="readiness-metrics">{[[t('Assigned assessments','التقييمات المخصصة'),summary.assigned_assessments],[t('Released results','النتائج المنشورة'),summary.released_assessments],[t('Mean released score','متوسط النتائج المنشورة'),pct(summary.mean_percentage)],[t('Local targets met','الأهداف المحلية المحققة'),summary.targets_assessed?summary.target_met+' / '+summary.targets_assessed:'—']].map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>}
    <div className="readiness-cards">{state.data?.results.map(row=>{
      const exam=available.get(row.assessment)
      const tab=exam?.status==='in_progress'?'available':exam?.status
      return <article key={row.id} className="readiness-panel"><ExamLabel row={row} t={t}/><div className="readiness-score">{row.result ? <><strong>{pct(row.result.percentage)}</strong><small>{t('Latest released attempt','آخر محاولة منشورة')} #{row.result.attempt}</small></> : <span>{t('No released result yet','لا توجد نتيجة منشورة بعد')}</span>}</div>
        {row.target_percentage!=null&&<p>{t('Local target','الهدف المحلي')}: {pct(row.target_percentage)} {row.result?.target_met===true?'✓':''}</p>}
        <div className="readiness-actions">{exam&&<Button as={Link} to={'/student/exams?exam='+exam.id+'&tab='+tab}>{exam.can_resume?t('Resume via My Exams','متابعة عبر اختباراتي'):exam.can_start?t('Open assessment','فتح التقييم'):t('View assessment','عرض التقييم')}</Button>}{row.result&&<Button variant="outline" onClick={()=>setSelected(row)}>{t('Topic review','مراجعة الموضوعات')}</Button>}</div>
      </article>
    })}</div>
    <Pager data={state.data} page={page} setPage={v=>{setPage(v);setSelected(null)}} t={t}/>
    {state.data&&<ReadinessExtensions staff={false} t={t} available={available}/>}
    {selected&&<TopicPanel key={selected.id} profile={selected} t={t} close={()=>setSelected(null)}/>}
    <p className="readiness-note">{t('Scores reflect released practice evidence, not official examination results or predictions. Retakes use the latest released attempt.','تعكس النتائج التدريبية المنشورة فقط وليست نتائج رسمية أو توقعات. تُحتسب آخر محاولة منشورة عند الإعادة.')}</p>
  </section>
}
export function StaffExamReadiness() {
  const {currentWorkspace,currentRole}=useWorkspace()
  const {label:t}=useLanguageMode()
  const institution=currentWorkspace?.institution
  if (!institution||institution.workspace_mode==='managed_exam'||!['institution_admin','platform_admin','examiner'].includes(currentRole)||institution.access?.capabilities?.external_exam_readiness?.allowed!==true) return <p role="status">{t('Exam readiness is unavailable.','الاستعداد للاختبارات غير متاح.')}</p>
  return <StaffPanel key={institution.id+':'+currentRole} t={t}/>
}
export function StudentExamReadiness() {
  const {user}=useAuth()
  const {label:t}=useLanguageMode()
  return user ? <StudentPanel key={user.id} t={t}/> : null
}

import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../../context/AuthContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'
import { canAccessWorkspaceCapability } from '../../utils/staffCapabilities.js'
import './learner-intelligence.css'

const root = 'learner-intelligence/'
function useRead(fetcher, path, revision) {
  const [state, setState] = useState({})
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let generation = 0
    function refresh() {
      const id = ++generation
      setState({path, revision})
      fetcher(root + path, {signal:controller.signal, cache:'no-store'}).then(data => {
        if (!controller.signal.aborted && generation === id) setState({path,revision,data})
      }).catch(error => {
        if (!controller.signal.aborted && generation === id) setState({path,revision,error:error.message})
      })
    }
    refresh()
    window.addEventListener('focus', refresh)
    return () => { controller.abort(); window.removeEventListener('focus', refresh) }
  }, [fetcher, path, revision])
  return state.path === path && state.revision === revision ? state : {}
}
function Status({state,t,retry}) {
  return state.error ? <div role="alert">{state.error} <button onClick={retry}>{t('Retry','إعادة المحاولة')}</button></div> : !state.data ? <p role="status">{t('Loading…','جار التحميل…')}</p> : null
}
function Evidence({data,t,onSuggest}) {
  const e=data.evidence
  const labels={focus:t('Revise first','راجع أولاً'),developing:t('Keep practising','واصل التدريب'),strong:t('Strong evidence','أداء قوي'),insufficient:t('More evidence needed','نحتاج إلى مزيد من الأدلة')}
  return <>
    <div className="li-summary">
      <article><span>{t('Released assessments','التقييمات المنشورة')}</span><strong>{e.assessments}{e.assessment_limit_reached?'+':''}</strong></article>
      <article><span>{t('Topics to revise','موضوعات للمراجعة')}</span><strong>{e.attention_topics}</strong></article>
      <article><span>{t('Attendance records · 30 days','سجلات الحضور · ٣٠ يوماً')}</span><strong>{Object.values(e.attendance).reduce((a,b)=>a+b,0)}</strong></article>
    </div>
    <section className="li-panel"><h2>{t('Learning focus','أولويات التعلم')}</h2>
      <p>{t('Based on released results only. A topic needs at least five scored questions across two assessments before a recommendation.','تستند إلى النتائج المنشورة فقط. يلزم خمسة أسئلة مصححة في تقييمين على الأقل قبل التوصية.')}</p>
      {!e.topics.length?<p>{t('No topic evidence yet.','لا توجد أدلة على الموضوعات بعد.')}</p>:<ul className="li-list">{e.topics.map(row=><li key={row.id}><div><strong>{row.name}</strong><small>{row.subject} · {row.observations} {t('questions','أسئلة')} · {row.assessments} {t('assessments','تقييمات')}</small></div><div className="li-score"><strong>{row.percentage===null?'—':Number(row.percentage).toFixed(1)+'%'}</strong><span className={'li-state li-'+row.state}>{labels[row.state]}</span>{onSuggest&&row.state==='focus'&&<button type="button" onClick={()=>onSuggest(t('Revise','راجع')+' '+row.name)}>{t('Plan revision','خطط للمراجعة')}</button>}</div></li>)}</ul>}
      {e.topic_limit_reached&&<p>{t('Showing the first 50 topics in priority order.','عرض أول ٥٠ موضوعاً حسب الأولوية.')}</p>}
    </section>
    <div className="li-columns">
      <section className="li-panel"><h2>{t('Recent results','النتائج الأخيرة')}</h2>{!e.latest_results.length?<p>{t('No released results.','لا توجد نتائج منشورة.')}</p>:<ul className="li-list">{e.latest_results.map(row=><li key={row.id}><div><strong>{row.name}</strong><small>{new Date(row.date).toLocaleDateString()}</small></div><strong>{Number(row.percentage).toFixed(1)}%</strong></li>)}</ul>}</section>
      <section className="li-panel"><h2>{t('Attendance · 30 days','الحضور · ٣٠ يوماً')}</h2>{!Object.keys(e.attendance).length?<p>{t('No attendance records.','لا توجد سجلات حضور.')}</p>:<ul className="li-list">{[['present',t('Present','حاضر')],['late',t('Late','متأخر')],['absent',t('Absent','غائب')],['excused',t('Excused','بعذر')]].map(([key,label])=><li key={key}><span>{label}</span><strong>{e.attendance[key]||0}</strong></li>)}</ul>}</section>
    </div>
  </>
}
function Pathway({data,path,staff,fetcher,t,refresh,suggestion}) {
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[title,setTitle]=useState(suggestion||'')
  useEffect(()=>{if(suggestion)setTitle(suggestion.slice(0,160))},[suggestion])
  const pending=useRef(null)
  useEffect(()=>()=>pending.current?.abort(),[])
  async function mutate(url,body) {
    if(pending.current)return
    const controller=new AbortController()
    pending.current=controller;setBusy(true);setError('')
    try {
      await fetcher(root+url,{method:'POST',body,signal:controller.signal,cache:'no-store'})
      if(!controller.signal.aborted)refresh()
    }catch(e){if(!controller.signal.aborted)setError(e.message)}
    finally{if(!controller.signal.aborted){pending.current=null;setBusy(false)}}
  }
  const states={assigned:t('Assigned','مكلّف'),submitted:t('Ready for review','جاهز للمراجعة'),completed:t('Completed','مكتمل'),cancelled:t('Cancelled','ملغى')}
  return <section className="li-panel"><h2>{t('Learning plan','خطة التعلم')}</h2>
    {error&&<p role="alert">{error}</p>}
    {staff&&<form className="li-form" onSubmit={e=>{e.preventDefault();const values=Object.fromEntries(new FormData(e.currentTarget));mutate(path+'actions/',{title:values.title,instructions:values.instructions,due_date:values.due_date||null})}}>
      <label>{t('Learning action','نشاط التعلم')}<input name="title" value={title} onChange={e=>setTitle(e.target.value)} required maxLength={160} placeholder={t('e.g. Revise algebra','مثلاً: مراجعة الجبر')}/></label>
      <label>{t('Instructions (optional)','التعليمات (اختياري)')}<textarea name="instructions" maxLength={1000}/></label>
      <label>{t('Due date (optional)','تاريخ التسليم (اختياري)')}<input name="due_date" type="date"/></label>
      <button type="submit" disabled={busy}>{t('Assign action','تكليف نشاط')}</button>
    </form>}
    {!data.actions.length?<p>{t('No learning actions yet.','لا توجد أنشطة تعلم بعد.')}</p>:<ul className="li-list li-actions-list">{data.actions.map(row=>{
      const choices=staff?(row.state==='submitted'?[['completed',t('Confirm complete','تأكيد الإكمال')],['assigned',t('Return to learner','إعادة إلى الطالب')],['cancelled',t('Cancel action','إلغاء النشاط')]]:row.state==='assigned'?[['cancelled',t('Cancel action','إلغاء النشاط')]]:[]):row.state==='assigned'?[['submitted',t('Ready for review','جاهز للمراجعة')]]:[]
      return <li key={row.id}><div><strong>{row.title}</strong><small>{states[row.state]}{row.due_date?' · '+row.due_date:''}</small>{row.instructions&&<p>{row.instructions}</p>}</div><div className="li-actions">{choices.map(([state,label])=><button type="button" key={state} disabled={busy} onClick={()=>mutate(path+'actions/'+row.id+'/',{state,expected_state:row.state})}>{label}</button>)}</div></li>
    })}</ul>}
  </section>
}
function Detail({path,staff,t}) {
  const [revision,setRevision]=useState(0),[suggestion,setSuggestion]=useState('')
  const fetcher=staff?staffApiFetch:apiFetch
  const state=useRead(fetcher,path,revision)
  const refresh=()=>{setSuggestion('');setRevision(v=>v+1)}
  return <><Status state={state} t={t} retry={refresh}/>{state.data&&<><header className="li-header"><div><h2>{state.data.learner}</h2><p>{state.data.institution}</p></div><button onClick={refresh}>{t('Refresh','تحديث')}</button></header><Evidence data={state.data} t={t} onSuggest={staff&&state.data.can_plan?setSuggestion:null}/>{state.data.can_plan&&<Pathway data={state.data} path={path} staff={staff} fetcher={fetcher} refresh={refresh} t={t} suggestion={suggestion}/>}</>}</>
}
function StaffContent({t}) {
  const [search,setSearch]=useState(''),[page,setPage]=useState(1),[selected,setSelected]=useState(null),[revision,setRevision]=useState(0)
  const state=useRead(staffApiFetch,'staff/learners/?'+new URLSearchParams({search,page}),revision)
  return <><section className="li-panel"><label>{t('Find learner','البحث عن طالب')}<input type="search" value={search} onChange={e=>{setSearch(e.target.value);setPage(1);setSelected(null)}}/></label>
    <Status state={state} t={t} retry={()=>setRevision(v=>v+1)}/>
    {state.data&&<><div className="li-learner-list">{state.data.items.map(row=><button type="button" aria-pressed={selected===row.id} key={row.id} onClick={()=>setSelected(row.id)}>{row.name} <small>{row.candidate_id}</small></button>)}{!state.data.items.length&&<p>{t('No learners found.','لم يتم العثور على طلاب.')}</p>}</div>
    <div className="li-actions"><button disabled={page===1} onClick={()=>{setPage(v=>v-1);setSelected(null)}}>{t('Previous','السابق')}</button><button disabled={!state.data.has_more} onClick={()=>{setPage(v=>v+1);setSelected(null)}}>{t('Next','التالي')}</button></div></>}
  </section>{selected&&<Detail key={selected} path={'staff/learners/'+selected+'/'} staff t={t}/>}</>
}
export function StaffLearnerIntelligence() {
  const {user}=useAuth(),{currentWorkspace,currentRole}=useWorkspace(),{label:t,direction}=useLanguageMode()
  const institution=currentWorkspace?.institution
  if(!institution||!user||!canAccessWorkspaceCapability(currentRole,'learner_intelligence',institution.workspace_mode)||institution.access?.capabilities?.learner_intelligence?.allowed!==true) return <p role="alert">{t('Learner intelligence is unavailable.','ذكاء التعلم غير متاح.')}</p>
  return <main className="li-shell" dir={direction}><h1>{t('Learner intelligence','ذكاء التعلم')}</h1><StaffContent key={user.id+':'+institution.id} t={t}/></main>
}
export function StudentLearnerIntelligence() {
  const {user}=useAuth(),{label:t,direction}=useLanguageMode()
  return <section className="li-shell" dir={direction}><h1>{t('My learning','تعلمي')}</h1>{user&&<Detail key={user.id} path="my/" t={t}/>}</section>
}

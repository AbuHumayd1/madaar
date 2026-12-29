import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'
import AccountMenu from '../../components/common/AccountMenu.jsx'
import { canAccessWorkspaceCapability } from '../../utils/staffCapabilities.js'
import './guardians.css'

function useRequest(fetcher, path, identity, version = 0) {
  const [state, setState] = useState({path: '', identity: null, data: null, error: ''})
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    setState({path, identity, data: null, error: ''})
    let generation = 0
    const run = () => {
      const id = ++generation
      return fetcher(path, { signal: controller.signal, cache: 'no-store' }).then(data => {
        if (!controller.signal.aborted && id === generation) setState({path, identity, data, error: ''})
      }).catch(error => {
        if (!controller.signal.aborted && id === generation) setState({path, identity, data: null, error: error.message})
      })
    }
    run()
    const focus = () => { setState({path, identity, data: null, error: ''}); run() }
    window.addEventListener('focus', focus)
    return () => { controller.abort(); window.removeEventListener('focus', focus) }
  }, [fetcher, path, identity, version])
  return state.path === path && state.identity === identity ? state : { data: null, error: '' }
}

function Status({ state, retry, t }) {
  if (state.error) return <div role="alert">{state.error} <button onClick={retry}>{t('Retry', 'إعادة المحاولة')}</button></div>
  if (!state.data) return <p role="status">{t('Loading…', 'جار التحميل…')}</p>
  return null
}

function Pager({ page, setPage, more, t }) {
  return <div className="guardian-actions"><button type="button" disabled={page===1} onClick={()=>setPage(p=>p-1)}>{t('Previous', 'السابق')}</button><button type="button" disabled={!more} onClick={()=>setPage(p=>p+1)}>{t('Next', 'التالي')}</button></div>
}

export function GuardianJoin() {
  const { user, refreshUser } = useAuth()
  const { label: t, direction } = useLanguageMode()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [newAccount, setNewAccount] = useState(false)
  const [accepted, setAccepted] = useState(false)
  async function submit(event) {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      const body = Object.fromEntries(new FormData(event.currentTarget))
      if (user) body.email = user.email
      await apiFetch('guardians/invite/accept/', {method:'POST', body})
      if (user) { await refreshUser(); navigate('/guardian', {replace:true}) }
      else setAccepted(true)
    } catch (e) {
      const details = e.data && Object.values(e.data).flat().filter(v=>typeof v==='string').join(' ')
      setError(details || e.message)
    } finally { setBusy(false) }
  }
  return <div className="guardian-shell" dir={direction}><section className="guardian-panel">
    <h1>{t('Guardian invitation', 'دعوة ولي الأمر')}</h1>
    {accepted ? <><p role="status">{t('Invitation accepted. Sign in to view your learner.', 'تم قبول الدعوة. سجل الدخول لعرض الطالب.')}</p><Link to="/signin" state={{from:{pathname:'/guardian'}}}>{t('Sign in', 'تسجيل الدخول')}</Link></> :
    <>{user ? <p><bdi>{user.email}</bdi></p> : <div className="guardian-actions"><Link to="/signin" state={{from:{pathname:'/guardian/join'}}}>{t('Sign in to existing account', 'تسجيل الدخول إلى حساب موجود')}</Link><button type="button" onClick={()=>setNewAccount(true)}>{t('Create guardian account', 'إنشاء حساب ولي الأمر')}</button></div>}
    {(user || newAccount) && <form onSubmit={submit} className="guardian-form">
      {!user && <><label>{t('Email', 'البريد الإلكتروني')}<input name="email" type="email" required /></label><label>{t('First name', 'الاسم الأول')}<input name="first_name" required maxLength={150}/></label><label>{t('Last name', 'اسم العائلة')}<input name="last_name" required maxLength={150}/></label><label>{t('Password', 'كلمة المرور')}<input name="password" type="password" autoComplete="new-password" required minLength={8}/></label><label>{t('Confirm password', 'تأكيد كلمة المرور')}<input name="password_confirmation" type="password" autoComplete="new-password" required minLength={8}/></label></>}
      <label>{t('Invitation code', 'رمز الدعوة')}<input name="code" autoComplete="off" required maxLength={64}/></label><button type="submit" disabled={busy}>{t('Accept invitation', 'قبول الدعوة')}</button>
    </form>}{error && <p role="alert">{error}</p>}</>}
    {user && <Link to="/guardian">{t('My learners', 'طلابي')}</Link>}
  </section></div>
}

function MessagePanel({ fetcher, path, identity, t }) {
  const [version, reload] = useState(0), [page, setPage] = useState(1), [body, setBody] = useState(''), [error, setError] = useState(''), [busy,setBusy] = useState(false)
  const state = useRequest(fetcher, path+'?page='+page, identity, version)
  async function send(event) {
    event.preventDefault()
    setBusy(true); setError('')
    try { await fetcher(path,{method:'POST',body:{body}}); setBody(''); setPage(1); reload(v=>v+1) }
    catch(e) { setError(e.message); reload(v=>v+1) } finally { setBusy(false) }
  }
  return <section className="guardian-panel"><h2>{t('Messages', 'الرسائل')}</h2>
    <Status state={state} retry={()=>reload(v=>v+1)} t={t}/>
    {state.data && <><div className="guardian-messages">{state.data.items.map(m=><article key={m.id}><strong>{m.side==='guardian'?t('Guardian','ولي الأمر'):t('School','المؤسسة')}</strong><small>{new Date(m.created_at).toLocaleString()}</small><p>{m.body}</p></article>)}</div>
    <Pager page={page} setPage={setPage} more={state.data.has_more} t={t}/><form className="guardian-form" onSubmit={send}><label>{t('Message', 'الرسالة')}<textarea required maxLength={2000} value={body} onChange={e=>setBody(e.target.value)}/></label><button disabled={busy||!body.trim()}>{t('Send', 'إرسال')}</button></form></>}
    {error&&<p role="alert">{error}</p>}
  </section>
}

function Overview({ id, identity, t }) {
  const [version,reload] = useState(0)
  const state=useRequest(apiFetch,'guardians/my/'+id+'/',identity,version)
  return <><Status state={state} retry={()=>reload(v=>v+1)} t={t}/>{state.data && <div className="guardian-grid">
    <section className="guardian-panel"><h2>{t('Results','النتائج')}</h2>{state.data.results.length ? <ul>{state.data.results.map(r=><li key={r.result_id}><span>{r.assessment} · {r.subject}</span><strong>{r.score} / {r.maximum}</strong></li>)}</ul>:<p>{t('No published results','لا توجد نتائج منشورة')}</p>}</section>
    <section className="guardian-panel"><h2>{t('Report cards','بطاقات التقارير')}</h2>{state.data.cards.length ? state.data.cards.map(c=><details key={c.id}><summary>{c.snapshot.session} · {c.snapshot.period}</summary><p>{c.snapshot.group}</p><ul>{c.snapshot.results.map(r=><li key={r.result_id}><span>{r.assessment}</span><strong>{r.score} / {r.maximum}</strong></li>)}</ul><p>{c.snapshot.remark}</p><p>{Object.entries(c.snapshot.attendance||{}).map(([k,v])=>k+': '+v).join(' · ')}</p></details>):<p>{t('No published report cards','لا توجد بطاقات منشورة')}</p>}</section>
    <section className="guardian-panel"><h2>{t('Attendance','الحضور')}</h2>{state.data.attendance.length?<ul>{state.data.attendance.map((r,i)=><li key={i}><span>{r.attendance_date} · {r.group__name}</span><strong>{t(r.status,({present:'حاضر',late:'متأخر',absent:'غائب',excused:'بعذر'})[r.status]||r.status)}</strong></li>)}</ul>:<p>{t('No attendance records','لا توجد سجلات حضور')}</p>}</section>
    <MessagePanel key={id} fetcher={apiFetch} path={'guardians/my/'+id+'/messages/'} identity={identity} t={t}/>
  </div>}</>
}

export function GuardianPortal() {
  const {user}=useAuth()
  const {label:t,direction}=useLanguageMode()
  return <div key={user.id} className="guardian-shell" dir={direction}><header className="guardian-heading"><h1>{t('My learners','طلابي')}</h1><AccountMenu/></header><GuardianContent identity={user.id} t={t}/></div>
}
function GuardianContent({identity,t}) {
  const [selected,setSelected]=useState(null),[version,reload]=useState(0)
  const state=useRequest(apiFetch,'guardians/my/',identity,version)
  const id=state.data?.some(l=>l.id===selected)?selected:state.data?.[0]?.id
  return <><div className="guardian-actions"><Link to="/guardian/join">{t('Add learner','إضافة طالب')}</Link></div><Status state={state} retry={()=>reload(v=>v+1)} t={t}/>
    {state.data?.length===0&&<p>{t('No linked learners. Ask your institution for an invitation.','لا يوجد طلاب مرتبطون. اطلب دعوة من المؤسسة.')}</p>}
    <div className="guardian-select">{state.data?.map(l=><button key={l.id} aria-pressed={id===l.id} onClick={()=>setSelected(l.id)}><strong>{l.learner}</strong><small>{l.institution}</small></button>)}</div>
    {id&&<Overview key={id} id={id} identity={identity} t={t}/>}
  </>
}

export function StaffGuardians() {
  const {currentWorkspace,currentRole}=useWorkspace()
  const {user}=useAuth()
  const {label:t}=useLanguageMode()
  const inst=currentWorkspace?.institution
  if(!inst || !canAccessWorkspaceCapability(currentRole,'parent_portal',inst.workspace_mode)||inst.access?.capabilities?.parent_portal?.allowed!==true)
    return <p role="alert">{t('Guardian access is unavailable.','وصول أولياء الأمور غير متاح.')}</p>
  return <StaffContent key={user.id+':'+inst.id} identity={user.id+':'+inst.id} t={t}/>
}
function StaffContent({identity,t}) {
  const [version,reload]=useState(0),[search,setSearch]=useState(''),[page,setPage]=useState(1),[learnerSearch,setLearnerSearch]=useState(''),[learnerPage,setLearnerPage]=useState(1),[selected,setSelected]=useState(null),[invite,setInvite]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const state=useRequest(staffApiFetch,'guardians/staff/links/?page='+page+'&search='+encodeURIComponent(search),identity,version)
  const learners=useRequest(staffApiFetch,state.data?.can_manage?'guardians/staff/learners/?page='+learnerPage+'&search='+encodeURIComponent(learnerSearch):null,identity,version)
  async function issue(event) {
    event.preventDefault();setBusy(true);setError('');setInvite(null)
    try {const fields=Object.fromEntries(new FormData(event.currentTarget));const result=await staffApiFetch('guardians/staff/links/',{method:'POST',body:{candidate:Number(fields.candidate),email:fields.email}});setInvite(result);reload(v=>v+1)}
    catch(e){setError(e.message)}finally{setBusy(false)}
  }
  async function revoke(id) {
    if(!window.confirm(t('Revoke this guardian’s access?','إلغاء وصول ولي الأمر؟')))return
    setInvite(null);setSelected(null);setBusy(true);setError('')
    try{await staffApiFetch('guardians/staff/links/'+id+'/revoke/',{method:'POST'});reload(v=>v+1)}catch(e){setError(e.message)}finally{setBusy(false)}
  }
  return <section className="guardian-shell guardian-staff"><h1>{t('Guardians','أولياء الأمور')}</h1>
    <Status state={state} retry={()=>reload(v=>v+1)} t={t}/>
    {state.data?.can_manage&&<section className="guardian-panel"><h2>{t('Invite guardian','دعوة ولي أمر')}</h2><label>{t('Find learner','البحث عن طالب')}<input value={learnerSearch} onChange={e=>{setLearnerSearch(e.target.value);setLearnerPage(1)}}/></label>
      <Status state={learners} retry={()=>reload(v=>v+1)} t={t}/><Pager page={learnerPage} setPage={setLearnerPage} more={learners.data?.has_more} t={t}/>
      <form className="guardian-form" onSubmit={issue}><label>{t('Learner','الطالب')}<select name="candidate" aria-label={t('Learner', 'الطالب')} required key={learnerSearch+learnerPage}><option value="">{t('Select learner','اختر الطالب')}</option>{learners.data?.items.map(l=><option key={l.id} value={l.id}>{l.name} · {l.candidate_id}</option>)}</select></label><label>{t('Guardian email','بريد ولي الأمر')}<input name="email" type="email" required/></label><button disabled={busy||!learners.data?.items.length}>{t('Create invitation','إنشاء دعوة')}</button></form>
    </section>}
    {invite&&<section className="guardian-panel" role="status"><h2>{t('Invitation created','تم إنشاء الدعوة')}</h2><p>{t('Share privately with the verified guardian. Expires in 48 hours.','شارك الرمز بشكل خاص مع ولي الأمر الموثق. ينتهي خلال 48 ساعة.')}</p><p><Link to="/guardian/join">{window.location.origin}/guardian/join</Link></p><input aria-label={t('Invitation code','رمز الدعوة')} readOnly value={invite.code} onFocus={e=>e.target.select()}/><button onClick={()=>setInvite(null)}>{t('Done','تم')}</button></section>}
    {error&&<p role="alert">{error}</p>}
    <section className="guardian-panel"><h2>{t('Learner links','روابط الطلاب')}</h2><label>{t('Search','بحث')}<input value={search} onChange={e=>{setSearch(e.target.value);setPage(1);setSelected(null)}}/></label>
      {state.data?.items.map(l=><article className="guardian-link" key={l.id}><div><strong>{l.learner}</strong><small>{l.email ? l.email+' · ' : ''}{l.state}</small></div><div className="guardian-actions">{l.state==='active'&&<button onClick={()=>setSelected(l.id)}>{t('Messages','الرسائل')}</button>}{state.data.can_manage&&l.state!=='revoked'&&<button disabled={busy} onClick={()=>revoke(l.id)}>{t('Revoke','إلغاء')}</button>}</div></article>)}
      <Pager page={page} setPage={setPage} more={state.data?.has_more} t={t}/>
    </section>{state.data?.items.some(l=>l.id===selected&&l.state==='active')&&<MessagePanel key={selected} path={'guardians/staff/links/'+selected+'/messages/'} fetcher={staffApiFetch} identity={identity} t={t}/>}
  </section>
}

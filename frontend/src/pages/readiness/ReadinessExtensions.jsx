import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Button from '../../components/common/Button.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'

const root='exam-readiness/'
const boards=['jamb','waec','neco']
const query=values=>new URLSearchParams(Object.entries(values).filter(([,v])=>v!==''&&v!=null)).toString()
const pct=v=>v==null?'—':Number(v).toFixed(1)+'%'
function useRead(path,revision,staff) {
  const [state,setState]=useState({path:null,revision:-1})
  useEffect(()=>{
    if (!path) return
    const controller=new AbortController()
    const read=staff?staffApiFetch:apiFetch
    read(root+path,{signal:controller.signal,cache:'no-store'}).then(data=>{
      if(!controller.signal.aborted)setState({path,revision,data})
    }).catch(error=>{
      if(!controller.signal.aborted)setState({path,revision,error})
    })
    return()=>controller.abort()
  },[path,revision,staff])
  return !path?{}:state.path===path&&state.revision===revision?state:{loading:true}
}
function useSave(refresh) {
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const active=useRef(null)
  useEffect(()=>()=>active.current?.abort(),[])
  async function save(path,body,then=()=>{}) {
    if(active.current)return
    const controller=new AbortController()
    active.current=controller;setBusy(true);setError('')
    try{
      await staffApiFetch(root+path,{method:'POST',body,signal:controller.signal})
      if(!controller.signal.aborted){then();refresh()}
    }catch(e){if(!controller.signal.aborted)setError(e.message)}
    finally{if(!controller.signal.aborted){active.current=null;setBusy(false)}}
  }
  return {busy,error,save}
}
function ReadNotice({state,t,retry}) {
  if(state.loading)return <p role="status">{t('Loading…','جار التحميل…')}</p>
  if(state.error)return <p role="alert">{t('Unable to load records.','تعذر تحميل السجلات.')} <Button variant="outline" onClick={retry}>{t('Retry','إعادة المحاولة')}</Button></p>
  if(state.data?.results?.length===0)return <p>{t('No records yet.','لا توجد سجلات بعد.')}</p>
}
function Page({data,page,setPage,t}) {
  return data?.count>25?<div className="readiness-actions"><Button variant="outline" disabled={!data.previous} onClick={()=>setPage(page-1)}>{t('Previous','السابق')}</Button><span>{page} / {Math.ceil(data.count/25)}</span><Button variant="outline" disabled={!data.next} onClick={()=>setPage(page+1)}>{t('Next','التالي')}</Button></div>:null
}
function Board({value,change,t,disabled=false}) {
  return <label>{t('Examination board','جهة الاختبار')}<select className="form-control" value={value} disabled={disabled} onChange={e=>change(e.target.value)}>{boards.map(b=><option key={b} value={b}>{b.toUpperCase()}</option>)}</select></label>
}
function SyllabusBuilder({t,close,refresh}) {
  const [board,setBoard]=useState('jamb'),[subject,setSubject]=useState(''),[edition,setEdition]=useState(''),[url,setUrl]=useState(''),[reference,setReference]=useState(''),[target,setTarget]=useState('60'),[minimum,setMinimum]=useState('5'),[confirmed,setConfirmed]=useState(false),[entries,setEntries]=useState([{id:1,code:'',label:'',local_topic:''}])
  const sequence=useRef(2)
  const [templateId,setTemplateId]=useState('')
  const state=useRead('syllabus/options/?'+query({subject}),0,true)
  const options=state.data
  const {busy,error,save}=useSave(refresh)
  const sources=options?.sources?.[board]||[]
  const templates=(options?.templates||[]).filter(item=>item.board===board)
  function applyTemplate(){
    const template=templates.find(item=>item.id===templateId)
    if(!template)return
    if(entries.some(e=>e.label||e.code||e.local_topic)&&!window.confirm(t('Replace the unsaved outline with this starter map?','استبدال المسودة بالخريطة الأولية؟')))return
    setUrl(template.url);setReference(template.revision+' · '+template.subject+' · local starter outline, not complete');setEdition(template.subject+' · local starter v1');setConfirmed(false)
    setEntries(template.entries.map(e=>({...e,id:sequence.current++,local_topic:''})))
  }
  function patch(id,key,value){setEntries(items=>items.map(item=>item.id===id?{...item,[key]:value}:item))}
  function submit(event){event.preventDefault();save('syllabus/',{board,subject:Number(subject),edition:edition.trim(),source_url:url.trim(),source_reference:reference.trim(),target_percentage:target,minimum_questions:Number(minimum),confirmed_source:confirmed,entries:entries.map(e=>({code:e.code.trim(),label:e.label.trim(),local_topic:e.local_topic?Number(e.local_topic):null}))},close)}
  return <form className="readiness-registration" onSubmit={submit}>
    <h3>{t('New syllabus edition','إصدار منهج جديد')}</h3>
    <div className="readiness-grid">
      <Board value={board} change={v=>{setBoard(v);setUrl('');setTemplateId('');setConfirmed(false)}} t={t} disabled={busy}/>
      <label>{t('Institution subject','مادة المؤسسة')}<select className="form-control" required value={subject} disabled={busy} onChange={e=>{setSubject(e.target.value);setEntries(items=>items.map(i=>({...i,local_topic:''})));setConfirmed(false)}}><option value="">{t('Select subject','اختر المادة')}</option>{(options?.subjects||[]).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label>{t('Edition / local revision','الإصدار / المراجعة المحلية')}<input className="form-control" maxLength={100} required value={edition} onChange={e=>{setEdition(e.target.value);setConfirmed(false)}} disabled={busy}/></label>
      <label>{t('Local target (%)','الهدف المحلي (%)')}<input className="form-control" required type="number" min="0" max="100" step=".01" value={target} onChange={e=>setTarget(e.target.value)} disabled={busy}/></label>
      <label>{t('Minimum valid question observations','أقل عدد من الأسئلة الصالحة')}<input className="form-control" required type="number" min="1" max="100" value={minimum} onChange={e=>setMinimum(e.target.value)} disabled={busy}/></label>
    </div>
    {templates.length>0&&<div className="readiness-actions"><label>{t('Starter study map','خريطة دراسة أولية')}<select className="form-control" value={templateId} onChange={e=>setTemplateId(e.target.value)} disabled={busy}><option value="">{t('Choose a subject outline','اختر مخطط مادة')}</option>{templates.map(item=><option key={item.id} value={item.id}>{item.subject}</option>)}</select></label><Button variant="outline" disabled={busy||!templateId} onClick={applyTemplate}>{t('Use outline','استخدم المخطط')}</Button></div>}
    {templates.length>0&&<small>{t('Reference-based summaries only. Check the official edition, add missing topics and map local topics before activation.','ملخصات مرجعية فقط. تحقق من الإصدار وأضف الموضوعات الناقصة واربط الموضوعات المحلية قبل التفعيل.')}</small>}
    <label>{t('Official reference directory','دليل المراجع الرسمية')}<select className="form-control" value={sources.some(s=>s.url===url)?url:''} onChange={e=>{setUrl(e.target.value);setConfirmed(false)}} disabled={busy}><option value="">{t('Choose or enter official URL','اختر أو أدخل رابطًا رسميًا')}</option>{sources.map(s=><option key={s.url} value={s.url}>{s.label}</option>)}</select></label>
    <label>{t('Official HTTPS URL','الرابط الرسمي')}<input className="form-control" type="url" required maxLength={500} value={url} onChange={e=>{setUrl(e.target.value);setConfirmed(false)}} disabled={busy}/></label>
    {sources.filter(s=>s.url===url).map(s=><a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">{s.label}</a>)}
    <label>{t('Edition, page or authorized copy reference','مرجع الإصدار أو الصفحة أو النسخة المصرح بها')}<input className="form-control" required maxLength={300} value={reference} onChange={e=>{setReference(e.target.value);setConfirmed(false)}} disabled={busy}/></label>
    <p>{t('Register concise local outline labels and map them to existing question-bank topics. Unmapped items remain visible as gaps. This is a local mapping, not a board-certified syllabus copy.','سجّل عناوين موجزة محلية واربطها بموضوعات بنك الأسئلة. تبقى العناصر غير المرتبطة فجوات ظاهرة. هذه خريطة محلية وليست نسخة معتمدة من الجهة.')}</p>
    {entries.map((entry,index)=><div key={entry.id} className="readiness-outline-row">
      <label>{t('Code','الرمز')}<input className="form-control" required maxLength={40} value={entry.code} onChange={e=>patch(entry.id,'code',e.target.value)} disabled={busy}/></label>
      <label>{t('Outline label','عنوان الموضوع')}<input className="form-control" required maxLength={160} value={entry.label} onChange={e=>patch(entry.id,'label',e.target.value)} disabled={busy}/></label>
      <label>{t('Local topic','الموضوع المحلي')}<select className="form-control" value={entry.local_topic} onChange={e=>patch(entry.id,'local_topic',e.target.value)} disabled={busy}><option value="">{t('Not mapped','غير مرتبط')}</option>{(options?.topics||[]).map(topic=><option key={topic.id} value={topic.id}>{topic.name}</option>)}</select></label>
      <Button variant="outline" disabled={busy||entries.length===1} onClick={()=>setEntries(items=>items.filter(i=>i.id!==entry.id))}>{t('Remove','إزالة')} {index+1}</Button>
    </div>)}
    <div className="readiness-actions"><Button variant="outline" disabled={busy||entries.length>=200} onClick={()=>setEntries(items=>[...items,{id:sequence.current++,code:'',label:'',local_topic:''}])}>{t('Add outline item','إضافة موضوع')}</Button></div>
    <label className="readiness-confirm"><input type="checkbox" required checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={busy}/> {t('I checked the applicable source edition and have authorization for the local content.','تحققت من الإصدار المناسب ومصرح لي باستخدام المحتوى المحلي.')}</label>
    {error&&<p role="alert">{error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy||!confirmed||!subject}>{t('Save edition','حفظ الإصدار')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
  </form>
}
const evidenceLabels={
  unmapped:['Not mapped','غير مرتبط'],insufficient_evidence:['Limited evidence','أدلة محدودة'],on_local_target:['On local target','ضمن الهدف المحلي'],review_recommended:['Review recommended','يوصى بالمراجعة']
}
const actionLabels={
 ask_for_mapping:['Ask your teacher to map this topic.','اطلب من المعلم ربط الموضوع.'],
 collect_practice_evidence:['Practise this topic in assigned assessments to build evidence.','تدرب في التقييمات المخصصة لبناء الأدلة.'],
 revise_then_practise:['Revise this topic, then practise it again.','راجع الموضوع ثم تدرب عليه مرة أخرى.'],
 maintain_with_spaced_practice:['Keep this topic fresh with spaced practice.','حافظ على الموضوع بالمراجعة المتباعدة.']
}
const coverageLabels={unmapped:['Not mapped','غير مرتبط'],no_approved_bank:['Add approved questions','أضف أسئلة معتمدة'],not_assessed:['Add to practice assessments','أضف إلى التقييمات'],no_released_evidence:['Await released results','انتظر النتائج المنشورة'],evidence_available:['Released evidence','أدلة منشورة']}
function CoveragePanel({row,t}){
  const [page,setPage]=useState(1),[rev,setRev]=useState(0)
  const state=useRead('syllabus/'+row.id+'/coverage/?page='+page,rev,true)
  const summary=state.data?.summary
  return <div className="readiness-registration"><h3>{t('Institution coverage','تغطية المؤسسة')}</h3>
    <ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/>
    {summary&&<div className="readiness-metrics">{[[t('Mapped','مرتبطة'),summary.mapped],[t('Approved bank','بنك معتمد'),summary.with_approved_bank],[t('In assessments','في التقييمات'),summary.with_attached_questions],[t('Released evidence','أدلة منشورة'),summary.with_released_evidence]].map(([label,value])=><div key={label}><span>{label}</span><strong>{value} / {summary.entries}</strong></div>)}</div>}
    {state.data?.results.map(item=><div key={item.code} className="readiness-row"><div><strong>{item.label}</strong><small>{t(...coverageLabels[item.state])}</small></div><div><small>{item.approved_questions} {t('approved','معتمدة')} · {item.attached_questions} {t('attached','مضافة')} · {item.learners} {t('learners with evidence','متعلمين بأدلة')}</small><small>{item.observations} {t('valid observations','ملاحظات صالحة')}</small></div></div>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
    <small>{t('Coverage of this local outline; released observations from active preparation profiles, not a claim of official curriculum completion.','تغطية المخطط المحلي؛ الأدلة المنشورة من ملفات التدريب النشطة وليست إثباتًا لاكتمال المنهج الرسمي.')}</small>
  </div>
}
function SyllabusDetail({row,staff,t,close}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0),[coverage,setCoverage]=useState(false)
  const state=useRead((staff?'syllabus/'+row.id+'/entries/':'my/syllabuses/'+row.id+'/evidence/')+'?page='+page,rev,staff)
  return <section className="readiness-panel"><div className="readiness-heading"><h3>{row.subject} · {row.edition}</h3><Button variant="outline" onClick={close}>{t('Close','إغلاق')}</Button></div>
    <p>{row.source_reference} · <a href={row.source_url} target="_blank" rel="noopener noreferrer">{t('Official source reference','مرجع المصدر الرسمي')}</a></p>
    {!staff&&<p>{t('An on-target indicator requires the local minimum of valid questions across at least two distinct assessments. Unmapped and low-evidence entries are not classified as mastered.','يتطلب مؤشر الهدف الحد الأدنى المحلي من الأسئلة الصالحة عبر تقييمين منفصلين على الأقل. لا تصنف العناصر غير المرتبطة أو محدودة الأدلة على أنها متقنة.')}</p>}
    {staff&&<Button variant="outline" onClick={()=>setCoverage(v=>!v)}>{coverage?t('Hide coverage','إخفاء التغطية'):t('View coverage','عرض التغطية')}</Button>}
    {staff&&coverage&&<CoveragePanel row={row} t={t}/>}
    <ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/>
    {state.data?.results.map(item=><div key={item.code} className="readiness-row"><div><strong>{item.code} · {item.label}</strong><small>{staff?(item.local_topic||t('Not mapped','غير مرتبط')):t(...evidenceLabels[item.state])}</small>{!staff&&actionLabels[item.next_action]&&<p>{t(...actionLabels[item.next_action])}</p>}</div>{!staff&&<div><strong>{pct(item.percentage)}</strong><small>{item.valid_questions} {t('valid questions','أسئلة صالحة')} · {item.assessments} {t('assessments','تقييمات')}</small></div>}</div>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
  </section>
}
function SyllabusPanel({staff,t}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0),[creating,setCreating]=useState(false),[selected,setSelected]=useState(null)
  const refresh=()=>setRev(v=>v+1)
  const state=useRead((staff?'syllabus/':'my/syllabuses/')+'?page='+page,rev,staff)
  const mutation=useSave(refresh)
  return <><section className="readiness-panel"><div className="readiness-heading"><h2>{t('Syllabus mapping','ربط المنهج')}</h2>{staff&&<Button onClick={()=>setCreating(v=>!v)}>{t('New edition','إصدار جديد')}</Button>}</div>
    {creating&&staff&&<SyllabusBuilder t={t} close={()=>setCreating(false)} refresh={refresh}/>}
    <ReadNotice state={state} t={t} retry={refresh}/>
    {mutation.error&&<p role="alert">{mutation.error}</p>}
    {state.data?.results.map(row=><div className="readiness-row" key={row.id}><div><strong>{row.board.toUpperCase()} · {row.subject}</strong><small>{row.edition} · {row.entry_count} {t('local outline items','عناصر محلية')}{staff?' · '+(row.active?t('Active','نشط'):t('Inactive','غير نشط')):''}</small></div><div className="readiness-actions"><Button variant="outline" onClick={()=>setSelected(row)}>{staff?t('View mapping','عرض الربط'):t('Review evidence','مراجعة الأدلة')}</Button>{staff&&<Button variant="outline" disabled={mutation.busy} onClick={()=>mutation.save('syllabus/'+row.id+'/activation/',{active:!row.active},()=>setSelected(null))}>{row.active?t('Retire','إيقاف'):t('Activate','تفعيل')}</Button>}</div></div>)}
    <Page data={state.data} page={page} setPage={v=>{setPage(v);setSelected(null)}} t={t}/>
  </section>{selected&&<SyllabusDetail key={selected.id} row={selected} staff={staff} t={t} close={()=>setSelected(null)}/>}</>
}
function ProgrammeBuilder({t,close,refresh}) {
  const [board,setBoard]=useState('jamb'),[title,setTitle]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[chosen,setChosen]=useState([]),[retry,setRetry]=useState(0)
  const state=useRead('mock-options/?'+query({board,search,page}),retry,true)
  const {busy,error,save}=useSave(refresh)
  return <form className="readiness-registration" onSubmit={event=>{event.preventDefault();save('programmes/',{board,title:title.trim(),profile_ids:chosen.map(p=>p.id)},close)}}>
    <h3>{t('New multi-paper mock programme','برنامج اختبار تجريبي متعدد الأوراق')}</h3>
    <Board value={board} change={v=>{setBoard(v);setChosen([]);setPage(1)}} t={t} disabled={busy}/>
    <label>{t('Programme title','عنوان البرنامج')}<input className="form-control" required maxLength={150} value={title} onChange={e=>setTitle(e.target.value)} disabled={busy}/></label>
    <p>{t('Select 2–12 existing registered mock papers in order. Each paper retains its original timing, assignment, grading and release rules.','اختر ٢–١٢ اختبارًا تجريبيًا مسجلًا بالترتيب. يحتفظ كل اختبار بوقته وتكليفاته وتصحيحه وقواعد نشره.')}</p>
    <label>{t('Find mock papers','بحث عن اختبارات تجريبية')}<input className="form-control" type="search" maxLength={100} value={search} onChange={e=>{setSearch(e.target.value);setPage(1)}} disabled={busy}/></label>
    <ReadNotice state={state} t={t} retry={()=>setRetry(v=>v+1)}/>
    {state.data?.results.map(row=><div className="readiness-row" key={row.id}><span>{row.assessment__title} · {row.assessment__subject__name}</span><Button variant="outline" disabled={busy||chosen.length>=12||chosen.some(p=>p.id===row.id)} onClick={()=>setChosen(p=>[...p,row])}>{t('Add paper','إضافة اختبار')}</Button></div>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
    <ol>{chosen.map(row=><li key={row.id}>{row.assessment__title} <Button variant="outline" disabled={busy} onClick={()=>setChosen(p=>p.filter(x=>x.id!==row.id))}>{t('Remove','إزالة')}</Button></li>)}</ol>
    {error&&<p role="alert">{error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy||chosen.length<2}>{t('Save programme','حفظ البرنامج')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
  </form>
}
const checkLabels={subject_label_matches:['Subject label','اسم المادة'],questions_match:['Question count','عدد الأسئلة'],duration_matches:['Duration','المدة'],objective_only:['Objective questions','أسئلة موضوعية'],options_match:['Answer options','خيارات الإجابة'],four_distinct_subjects:['Four distinct subjects','أربع مواد مختلفة'],one_english:['One English section','قسم إنجليزي واحد'],total_questions:['180 questions','١٨٠ سؤالًا'],total_duration:['120 minutes','١٢٠ دقيقة'],section_checks:['Section checks','فحص الأقسام']}
function Checks({checks,t}){return <div className="readiness-checks">{Object.entries(checks||{}).map(([key,value])=><div key={key}><span>{t(...(checkLabels[key]||[key,key]))}</span><strong>{value===null?t('Not specified','غير محدد'):value?t('Matches','مطابق'):t('Review','راجع')}</strong></div>)}</div>}
function ProgrammeFormat({id,t}){
  const [rev,setRev]=useState(0)
  const state=useRead('programmes/'+id+'/format/',rev,true)
  return <div className="readiness-registration"><ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/>{state.data&&<><a href={state.data.source} target="_blank" rel="noopener noreferrer">{state.data.edition}</a><Checks checks={state.data.checks} t={t}/><small>{t('Independent timers: not a single UTME sitting. Subject combinations and official grades are not certified.','مؤقتات مستقلة وليست جلسة رسمية واحدة. لا اعتماد للمجموعات أو الدرجات الرسمية.')}</small></>}</div>
}
function FormatPanel({t}){
  const [rev,setRev]=useState(0),[format,setFormat]=useState(''),[profile,setProfile]=useState(''),[page,setPage]=useState(1),[checked,setChecked]=useState(null)
  const references=useRead('formats/',rev,true)
  const spec=references.data?.formats.find(item=>item.id===format)
  const choices=useRead(spec?'mock-options/?'+query({board:spec.board,page}):null,rev,true)
  const outcome=useRead(checked?'formats/check/?'+query(checked):null,rev,true)
  return <section className="readiness-panel"><h2>{t('Exam format check','فحص صيغة الاختبار')}</h2>
    <ReadNotice state={references} t={t} retry={()=>setRev(v=>v+1)}/>
    <label>{t('Reference paper','ورقة مرجعية')}<select className="form-control" value={format} onChange={e=>{setFormat(e.target.value);setProfile('');setPage(1);setChecked(null)}}><option value="">{t('Select reference','اختر المرجع')}</option>{references.data?.formats.map(item=><option value={item.id} key={item.id}>{item.edition} · {item.label}</option>)}</select></label>
    {spec&&<><a href={spec.source} target="_blank" rel="noopener noreferrer">{t('Official reference','المرجع الرسمي')}</a><p>{spec.questions!=null?spec.questions+' '+t('questions','أسئلة'):t('Count not verified','العدد غير متحقق')} · {spec.minutes!=null?spec.minutes+' '+t('minutes','دقائق'):t('Part of a shared 120-minute UTME','جزء من اختبار موحد مدته ١٢٠ دقيقة')}</p>
      {spec.other_components.length>0&&<small>{t('Other required components are not simulated here:','الأجزاء الأخرى غير محاكاة هنا:')} {spec.other_components.map(p=>p.label+' ('+p.minutes+' min)').join(' · ')}</small>}
      <ReadNotice state={choices} t={t} retry={()=>setRev(v=>v+1)}/>
      <label>{t('Registered mock','اختبار تجريبي مسجل')}<select className="form-control" value={profile} onChange={e=>{setProfile(e.target.value);setChecked(null)}}><option value="">{t('Select mock','اختر الاختبار')}</option>{choices.data?.results.map(row=><option key={row.id} value={row.id}>{row.assessment__title} · {row.assessment__subject__name}</option>)}</select></label>
      <Page data={choices.data} page={page} setPage={v=>{setPage(v);setProfile('');setChecked(null)}} t={t}/>
      <Button disabled={!profile} onClick={()=>setChecked({format,profile})}>{t('Check format','افحص الصيغة')}</Button></>}
    <ReadNotice state={outcome} t={t} retry={()=>setRev(v=>v+1)}/>
    {outcome.data&&<div className="readiness-registration"><strong>{outcome.data.title}</strong><p>{outcome.data.actual_questions} {t('questions','أسئلة')} · {outcome.data.actual_minutes} {t('minutes','دقائق')}</p><Checks checks={outcome.data.checks} t={t}/><small>{t('Known fields only; not official equivalence.','الحقول المعروفة فقط؛ ليست معادلة رسمية.')}</small></div>}
  </section>
}
function ProgrammePanel({staff,t,available}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0),[creating,setCreating]=useState(false)
  const refresh=()=>setRev(v=>v+1)
  const state=useRead((staff?'programmes/':'my/programmes/')+'?page='+page,rev,staff)
  const mutation=useSave(refresh)
  const [formatProgramme,setFormatProgramme]=useState(null)
  return <section className="readiness-panel"><div className="readiness-heading"><h2>{t('Multi-paper mock programmes','برامج الاختبارات متعددة الأوراق')}</h2>{staff&&<Button onClick={()=>setCreating(v=>!v)}>{t('New programme','برنامج جديد')}</Button>}</div>
    {creating&&staff&&<ProgrammeBuilder t={t} close={()=>setCreating(false)} refresh={refresh}/>}
    <ReadNotice state={state} t={t} retry={refresh}/>
    {mutation.error&&<p role="alert">{mutation.error}</p>}
    {state.data?.results.map(row=><article className="readiness-registration" key={row.id}><div className="readiness-heading"><h3>{row.board.toUpperCase()} · {row.title}</h3>{staff&&<Button variant="outline" disabled={mutation.busy} onClick={()=>mutation.save('programmes/'+row.id+'/activation/',{active:!row.active})}>{row.active?t('Pause','إيقاف'):t('Enable','تفعيل')}</Button>}</div>
      <p>{staff?row.available_papers+' / '+row.paper_count+' '+t('available papers','اختبارات متاحة'):row.released_papers+' / '+row.paper_count+' '+t('released papers','اختبارات منشورة')}</p>
      {staff&&row.board==='jamb'&&<Button variant="outline" onClick={()=>setFormatProgramme(formatProgramme===row.id?null:row.id)}>{t('Check UTME structure','فحص هيكل الاختبار')}</Button>}
      {staff&&formatProgramme===row.id&&<ProgrammeFormat key={row.id} id={row.id} t={t}/>}
      {!staff&&row.complete&&<p>{t('Mean of released paper percentages','متوسط نسب الاختبارات المنشورة')}: {pct(row.mean_complete_percentage)}</p>}
      {row.papers.map(paper=>{const exam=available?.get(paper.assessment);const tab=exam?.status==='in_progress'?'available':exam?.status;return <div className="readiness-row" key={paper.profile}><div><strong>{paper.position}. {paper.title}</strong><small>{paper.subject} · {paper.duration_minutes} {t('min','دقيقة')}{!staff?' · '+pct(paper.percentage):''}</small></div>{!staff&&exam&&<Button as={Link} variant="outline" to={'/student/exams?exam='+exam.id+'&tab='+tab}>{t('Open in My Exams','فتح في اختباراتي')}</Button>}</div>})}
    </article>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
    <p>{t('Independent timed papers, not a single official exam session or official scaled grade.','اختبارات مستقلة محددة الوقت، وليست جلسة رسمية واحدة أو درجة رسمية.')}</p>
  </section>
}
export default function ReadinessExtensions({staff,t,available}) {
  const [tab,setTab]=useState('syllabus')
  return <div className="readiness-extensions">
    <div className="readiness-actions" role="group" aria-label={t('Preparation resources','موارد الاستعداد')}>
      <Button variant={tab==='syllabus'?'primary':'outline'} aria-pressed={tab==='syllabus'} onClick={()=>setTab('syllabus')}>{t('Syllabus','المنهج')}</Button>
      <Button variant={tab==='programme'?'primary':'outline'} aria-pressed={tab==='programme'} onClick={()=>setTab('programme')}>{t('Mock programmes','البرامج التجريبية')}</Button>
      {staff&&<Button variant={tab==='format'?'primary':'outline'} aria-pressed={tab==='format'} onClick={()=>setTab('format')}>{t('Format check','فحص الصيغة')}</Button>}
    </div>
    {tab==='syllabus'?<SyllabusPanel staff={staff} t={t}/>:tab==='format'&&staff?<FormatPanel t={t}/>:<ProgrammePanel staff={staff} t={t} available={available}/>}
  </div>
}

import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Button from '../../components/common/Button.jsx'
import { apiFetch, staffApiFetch } from '../../services/api.js'
import { parseOutline } from './outlineImport.js'

const root='exam-readiness/'
const boards=['jamb','waec','neco','nbais']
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
  const [templateId,setTemplateId]=useState(''),[historicalGroup,setHistoricalGroup]=useState('')
  const [outlineText,setOutlineText]=useState(''),[outlineError,setOutlineError]=useState(''),[outlinePage,setOutlinePage]=useState(1)
  const [reviewed,setReviewed]=useState(false),[expected,setExpected]=useState('')
  function resetReview(){setReviewed(false);setExpected('');setConfirmed(false)}
  function importOutline(){
    try{
      const rows=parseOutline(outlineText)
      if(entries.some(e=>e.label||e.code||e.local_topic)&&!window.confirm(t('Replace the unsaved outline?','استبدال المسودة؟')))return
      setEntries(rows.map(e=>({...e,id:sequence.current++})));setOutlinePage(1);setOutlineText('');setOutlineError('');resetReview()
    }catch(e){setOutlineError(e.message)}
  }
  const state=useRead('syllabus/options/?'+query({subject}),0,true)
  const options=state.data
  const {busy,error,save}=useSave(refresh)
  const historical=options?.nbais_historical
  const sources=[...(options?.sources?.[board]||[]),...(board==='nbais'&&historical?[{url:historical.source_url,label:t('2024 provisional timetable','جدول ٢٠٢٤ المؤقت')}]:[])]
  const copies=options?.waec_provisional||[]
  const templates=[...(options?.templates||[]),...copies].filter(item=>item.board===board)
  const provisional=board==='nbais'&&url.toLowerCase().includes('/june-july-2024-examination-table')||board==='waec'&&copies.some(row=>row.url===url)
  function useHistorical(name){
    setHistoricalGroup(name)
    const group=historical?.groups.find(row=>row.subject===name)
    if(!group)return
    setEdition('NBAIS 2024 · provisional '+group.subject);setUrl(historical.source_url)
    setReference('June/July 2024 timetable · '+group.subject+' · papers '+group.papers.join(', ')+'; local topics only')
    resetReview()
  }
  function useLocalTopics(){
    if(!options?.topics?.length)return
    if(entries.some(e=>e.label||e.code||e.local_topic)&&!window.confirm(t('Replace the unsaved outline?','استبدال المسودة؟')))return
    setEntries(options.topics.map(topic=>({id:sequence.current++,code:'LOCAL-'+topic.id,label:topic.name,local_topic:String(topic.id)})))
    setOutlinePage(1);resetReview()
  }
  function applyTemplate(){
    const template=templates.find(item=>item.id===templateId)
    if(!template)return
    if(entries.some(e=>e.label||e.code||e.local_topic)&&!window.confirm(t('Replace the unsaved outline with this topic map?','استبدال المسودة بخريطة الموضوعات؟')))return
    setUrl(template.url);setReference(template.revision+' · '+template.subject+(template.scope==='provisional_starter'?' · provisional starter only':' · local topic index; PDF page codes'));setEdition(template.subject+(template.scope==='provisional_starter'?' · provisional public copy':' · IBASS index 2026-12-28'));setConfirmed(false)
    setEntries(template.entries.map(e=>({...e,id:sequence.current++,local_topic:''})));setOutlinePage(1);resetReview()
  }
  function patch(id,key,value){setConfirmed(false);if(key!=='local_topic')resetReview();setEntries(items=>items.map(item=>item.id===id?{...item,[key]:value}:item))}
  function submit(event){event.preventDefault();save('syllabus/',{board,subject:Number(subject),edition:edition.trim(),source_url:url.trim(),source_reference:reference.trim(),target_percentage:target,minimum_questions:Number(minimum),confirmed_source:confirmed,outline_scope:reviewed&&!provisional?'reviewed_complete':'local',expected_entries:reviewed&&!provisional?Number(expected):null,entries:entries.map(e=>({code:e.code.trim(),label:e.label.trim(),local_topic:e.local_topic?Number(e.local_topic):null}))},close)}
  return <form className="readiness-registration" onSubmit={submit}>
    <h3>{t('New syllabus edition','إصدار منهج جديد')}</h3>
    <div className="readiness-grid">
      <Board value={board} change={v=>{setBoard(v);setUrl('');setTemplateId('');setHistoricalGroup('');resetReview()}} t={t} disabled={busy}/>
      <label>{t('Institution subject','مادة المؤسسة')}<select className="form-control" required value={subject} disabled={busy} onChange={e=>{setSubject(e.target.value);setEntries(items=>items.map(i=>({...i,local_topic:''})));resetReview()}}><option value="">{t('Select subject','اختر المادة')}</option>{(options?.subjects||[]).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label>{t('Edition / local revision','الإصدار / المراجعة المحلية')}<input className="form-control" maxLength={100} required value={edition} onChange={e=>{setEdition(e.target.value);resetReview()}} disabled={busy}/></label>
      <label>{t('Local target (%)','الهدف المحلي (%)')}<input className="form-control" required type="number" min="0" max="100" step=".01" value={target} onChange={e=>setTarget(e.target.value)} disabled={busy}/></label>
      <label>{t('Minimum valid question observations','أقل عدد من الأسئلة الصالحة')}<input className="form-control" required type="number" min="1" max="100" value={minimum} onChange={e=>setMinimum(e.target.value)} disabled={busy}/></label>
    </div>
    {templates.length>0&&<div className="readiness-actions"><label>{t('Source topic map','خريطة موضوعات المصدر')}<select className="form-control" value={templateId} onChange={e=>setTemplateId(e.target.value)} disabled={busy}><option value="">{t('Choose a subject outline','اختر مخطط مادة')}</option>{templates.map(item=><option key={item.id} value={item.id}>{item.subject}</option>)}</select></label><Button variant="outline" disabled={busy||!templateId} onClick={applyTemplate}>{t('Use outline','استخدم المخطط')}</Button></div>}
    {templates.length>0&&<small>{board==='waec'?t('Public copies: provisional starter topics only. Confirm the edition before official use.','نسخ عامة: موضوعات أولية مؤقتة فقط. تحقق من الإصدار قبل الاستخدام الرسمي.'):t('Topic labels refer to PDF pages (P01 = page 1). Confirm the applicable edition and map local topics before activation.','تشير رموز الموضوعات إلى صفحات الملف. تحقق من الإصدار واربط الموضوعات المحلية قبل التفعيل.')}</small>}
    {board==='nbais'&&historical&&<div className="readiness-registration">
      <label>{t('Use 2024 provisional reference','استخدم مرجع ٢٠٢٤ المؤقت')}<select className="form-control" value={historicalGroup} disabled={busy} onChange={e=>useHistorical(e.target.value)}><option value="">{t('Choose historical subject','اختر المادة التاريخية')}</option>{historical.groups.map(row=><option key={row.subject} value={row.subject}>{t(row.subject,row.subject_ar)} · {row.papers.join(', ')}</option>)}</select></label>
      {provisional&&<><small>{t('Paper list only. Use your own institution topics until the current syllabus arrives.','قائمة أوراق فقط. استخدم موضوعات مؤسستك حتى وصول المنهج الحالي.')}</small><Button variant="outline" disabled={busy||!subject||!options?.topics?.length||options.topics.some(topic=>topic.name.length>160)} onClick={useLocalTopics}>{t('Use existing local topics','استخدم الموضوعات المحلية الموجودة')}</Button></>}
    </div>}
    <label>{t('Official reference directory','دليل المراجع الرسمية')}<select className="form-control" value={sources.some(s=>s.url===url)?url:''} onChange={e=>{setUrl(e.target.value);resetReview()}} disabled={busy}><option value="">{t('Choose or enter official URL','اختر أو أدخل رابطًا رسميًا')}</option>{sources.map(s=><option key={s.url} value={s.url}>{s.label}</option>)}</select></label>
    <label>{provisional?t('Provisional HTTPS reference','الرابط المرجعي المؤقت'):t('Official HTTPS URL','الرابط الرسمي')}<input className="form-control" type="url" required maxLength={500} value={url} onChange={e=>{setUrl(e.target.value);resetReview()}} disabled={busy}/></label>
    {sources.filter(s=>s.url===url).map(s=><a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">{s.label}</a>)}
    <label>{t('Edition, page or authorized copy reference','مرجع الإصدار أو الصفحة أو النسخة المصرح بها')}<input className="form-control" required maxLength={300} value={reference} onChange={e=>{setReference(e.target.value);resetReview()}} disabled={busy}/></label>
    <p>{t('Register concise local outline labels and map them to existing question-bank topics. Unmapped items remain visible as gaps. This is a local mapping, not a board-certified syllabus copy.','سجّل عناوين موجزة محلية واربطها بموضوعات بنك الأسئلة. تبقى العناصر غير المرتبطة فجوات ظاهرة. هذه خريطة محلية وليست نسخة معتمدة من الجهة.')}</p>
    <details className="readiness-registration"><summary>{t('Import a complete outline','استيراد مخطط كامل')}</summary><label>{t('Paste authorized topic list (one per line)','ألصق قائمة الموضوعات المصرح بها، سطر لكل موضوع')}<textarea className="form-control" rows={5} maxLength={100000} value={outlineText} onChange={e=>setOutlineText(e.target.value)} disabled={busy}/></label><Button variant="outline" disabled={busy||!outlineText.trim()} onClick={importOutline}>{t('Import topics','استورد الموضوعات')}</Button>{outlineError&&<p role="alert">{outlineError}</p>}</details>
    <p>{entries.length} {t('outline items','عناصر المنهج')}</p>
    {entries.slice((outlinePage-1)*25,outlinePage*25).map((entry,index)=><div key={entry.id} className="readiness-outline-row">
      <label>{t('Code','الرمز')}<input className="form-control" required maxLength={40} value={entry.code} onChange={e=>patch(entry.id,'code',e.target.value)} disabled={busy}/></label>
      <label>{t('Outline label','عنوان الموضوع')}<input className="form-control" required maxLength={160} value={entry.label} onChange={e=>patch(entry.id,'label',e.target.value)} disabled={busy}/></label>
      <label>{t('Local topic','الموضوع المحلي')}<select className="form-control" value={entry.local_topic} onChange={e=>patch(entry.id,'local_topic',e.target.value)} disabled={busy}><option value="">{t('Not mapped','غير مرتبط')}</option>{(options?.topics||[]).map(topic=><option key={topic.id} value={topic.id}>{topic.name}</option>)}</select></label>
      <Button variant="outline" disabled={busy||entries.length===1} onClick={()=>{resetReview();setEntries(items=>items.filter(i=>i.id!==entry.id));setOutlinePage(v=>Math.min(v,Math.ceil((entries.length-1)/25)))}}>{t('Remove','إزالة')} {(outlinePage-1)*25+index+1}</Button>
    </div>)}
    {entries.length>25&&<div className="readiness-actions"><Button variant="outline" disabled={outlinePage===1} onClick={()=>setOutlinePage(v=>v-1)}>{t('Previous','السابق')}</Button><span>{outlinePage} / {Math.ceil(entries.length/25)}</span><Button variant="outline" disabled={outlinePage>=Math.ceil(entries.length/25)} onClick={()=>setOutlinePage(v=>v+1)}>{t('Next','التالي')}</Button></div>}
    <div className="readiness-actions"><Button variant="outline" disabled={busy||entries.length>=500} onClick={()=>{resetReview();setEntries(items=>[...items,{id:sequence.current++,code:'',label:'',local_topic:''}]);setOutlinePage(Math.ceil((entries.length+1)/25))}}>{t('Add outline item','إضافة موضوع')}</Button></div>
    <label className="readiness-confirm"><input type="checkbox" checked={reviewed&&!provisional} disabled={busy||provisional} onChange={e=>{setReviewed(e.target.checked);setExpected('');setConfirmed(false)}}/>{t('I checked every outline item against the complete authorized edition.','راجعت جميع العناصر مقابل الإصدار الكامل المصرح به.')}</label>
    {reviewed&&<label>{t('Topic count in the reviewed edition','عدد الموضوعات في الإصدار المراجع')}<input className="form-control" type="number" required min="1" max="500" value={expected} disabled={busy} onChange={e=>{setExpected(e.target.value);setConfirmed(false)}}/></label>}
    <label className="readiness-confirm"><input type="checkbox" required checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={busy}/> {provisional?t('I checked the provisional reference and have authorization for the local topics.','راجعت المرجع التاريخي ومصرح لي باستخدام الموضوعات المحلية.'):t('I checked the applicable source edition and have authorization for the local content.','تحققت من الإصدار المناسب ومصرح لي باستخدام المحتوى المحلي.')}</label>
    {error&&<p role="alert">{error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy||!confirmed||!subject||(reviewed&&Number(expected)!==entries.length)||entries.some(e=>!e.code.trim()||!e.label.trim())}>{t('Save edition','حفظ الإصدار')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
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
    {row.historical_reference&&<p>{t('Provisional local outline · 2024 timetable, not a complete official syllabus.','مخطط محلي مؤقت · جدول ٢٠٢٤ وليس منهجًا رسميًا كاملًا.')}</p>}
    {row.provisional_copy&&<p>{t('Provisional public copy · current edition not verified.','نسخة عامة مؤقتة · الإصدار الحالي غير مؤكد.')}</p>}<p>{row.source_reference} · <a href={row.source_url} target="_blank" rel="noopener noreferrer">{row.provisional_copy?t('Public-copy reference','مرجع النسخة العامة'):t('Official source reference','مرجع المصدر الرسمي')}</a></p>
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
    {state.data?.results.map(row=><div className="readiness-row" key={row.id}><div><strong>{row.board.toUpperCase()} · {row.subject}</strong><small>{row.edition} · {row.entry_count} {t('outline items','عناصر المنهج')} · {row.provisional_copy?t('Provisional public-copy outline','مخطط مؤقت من نسخة عامة'):row.historical_reference?t('2024 provisional outline','مخطط ٢٠٢٤ المؤقت'):row.outline_scope==='reviewed_complete'?t('Staff-reviewed complete outline','مخطط كامل راجعه الموظف'):t('Local outline','مخطط محلي')}{staff?' · '+(row.active?t('Active','نشط'):t('Inactive','غير نشط')):''}</small></div><div className="readiness-actions"><Button variant="outline" onClick={()=>setSelected(row)}>{staff?t('View mapping','عرض الربط'):t('Review evidence','مراجعة الأدلة')}</Button>{staff&&<Button variant="outline" disabled={mutation.busy} onClick={()=>mutation.save('syllabus/'+row.id+'/activation/',{active:!row.active},()=>setSelected(null))}>{row.active?t('Retire','إيقاف'):t('Activate','تفعيل')}</Button>}</div></div>)}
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
const checkLabels={combined_exam:['Combined exam','اختبار مركب'],subject_label_matches:['Subject label','اسم المادة'],questions_match:['Question count','عدد الأسئلة'],duration_matches:['Duration','المدة'],objective_only:['Objective questions','أسئلة موضوعية'],options_match:['Answer options','خيارات الإجابة'],four_distinct_subjects:['Four distinct subjects','أربع مواد مختلفة'],one_english:['One English section','قسم إنجليزي واحد'],total_questions:['180 questions','١٨٠ سؤالًا'],total_duration:['120 minutes','١٢٠ دقيقة'],section_checks:['Section checks','فحص الأقسام']}
function Checks({checks,t}){return <div className="readiness-checks">{Object.entries(checks||{}).map(([key,value])=><div key={key}><span>{t(...(checkLabels[key]||[key,key]))}</span><strong>{value===null?t('Not specified','غير محدد'):value?t('Matches','مطابق'):t('Review','راجع')}</strong></div>)}</div>}
function ProgrammeFormat({id,t}){
  const [rev,setRev]=useState(0)
  const state=useRead('programmes/'+id+'/format/',rev,true)
  return <div className="readiness-registration"><ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/>{state.data&&<><a href={state.data.source} target="_blank" rel="noopener noreferrer">{state.data.edition}</a><Checks checks={state.data.checks} t={t}/><small>{t('Independent timers: not a single UTME sitting. Subject combinations and official grades are not certified.','مؤقتات مستقلة وليست جلسة رسمية واحدة. لا اعتماد للمجموعات أو الدرجات الرسمية.')}</small></>}</div>
}
function SpecificationBuilder({t,close,refresh}){
  const [fields,setFields]=useState({board:'waec',subject:'',edition:'',paper_name:'',source_url:'',source_reference:'',questions:'',minutes:'',options:'',confirmed_source:false})
  const subjects=useRead('syllabus/options/',0,true)
  const {busy,error,save}=useSave(refresh)
  function update(key,value){setFields(prev=>({...prev,[key]:value,confirmed_source:false}))}
  const input=(key,label,attrs={})=><label>{label}<input className="form-control" {...attrs} value={fields[key]} disabled={busy} onChange={e=>update(key,e.target.value)}/></label>
  return <form className="readiness-registration" onSubmit={e=>{e.preventDefault();save('formats/local/',{...fields,subject:Number(fields.subject),questions:Number(fields.questions),minutes:Number(fields.minutes),options:fields.options?Number(fields.options):null},close)}}>
    <h3>{t('Reviewed objective paper','ورقة موضوعية مراجعة')}</h3>
    <Board value={fields.board} change={v=>update('board',v)} t={t} disabled={busy}/>
    <label>{t('Institution subject','مادة المؤسسة')}<select aria-label={t('Subject','المادة')} required className="form-control" value={fields.subject} disabled={busy} onChange={e=>update('subject',e.target.value)}><option value="">{t('Select subject','اختر المادة')}</option>{subjects.data?.subjects.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
    {input('edition',t('Source edition','إصدار المصدر'),{required:true,maxLength:100})}
    {input('paper_name',t('Paper name or number','اسم أو رقم الورقة'),{required:true,maxLength:100})}
    {input('source_url',t('Official HTTPS URL','الرابط الرسمي'),{required:true,type:'url',maxLength:500})}
    {input('source_reference',t('Page / authorized copy reference','مرجع الصفحة أو النسخة المصرح بها'),{required:true,maxLength:300})}
    <div className="readiness-grid">{input('questions',t('Question count','عدد الأسئلة'),{required:true,type:'number',min:1,max:1000})}{input('minutes',t('Duration (minutes)','المدة بالدقائق'),{required:true,type:'number',min:1,max:1440})}{input('options',t('Options per question (if specified)','عدد الخيارات إن حدد'),{type:'number',min:2,max:20})}</div>
    <label className="readiness-confirm"><input type="checkbox" checked={fields.confirmed_source} required disabled={busy} onChange={e=>setFields(prev=>({...prev,confirmed_source:e.target.checked}))}/>{t('I verified these values using the applicable authorized paper specification.','تحققت من القيم باستخدام مواصفات الورقة المصرح بها.')}</label>
    {error&&<p role="alert">{error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy||!fields.confirmed_source}>{t('Save reference','حفظ المرجع')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
  </form>
}
function FormatPanel({t}){
  const [sessionId,setSessionId]=useState(''),[newSpec,setNewSpec]=useState(false),[localPage,setLocalPage]=useState(1)
  const [rev,setRev]=useState(0),[format,setFormat]=useState(''),[profile,setProfile]=useState(''),[page,setPage]=useState(1),[checked,setChecked]=useState(null)
  const references=useRead('formats/',rev,true)
  const local=useRead('formats/local/?page='+localPage,rev,true)
  const formats=[...(references.data?.formats||[]),...(local.data?.results||[])]
  const spec=formats.find(item=>item.id===format)
  const session=references.data?.sessions?.find(item=>item.id===sessionId)
  const choices=useRead(spec?'mock-options/?'+query({board:spec.board,page}):null,rev,true)
  const outcome=useRead(checked?'formats/check/?'+query(checked):null,rev,true)
  return <section className="readiness-panel"><div className="readiness-heading"><h2>{t('Exam format check','فحص صيغة الاختبار')}</h2><Button variant="outline" onClick={()=>setNewSpec(v=>!v)}>{t('Add reviewed reference','أضف مرجعًا مراجعًا')}</Button></div>
    {newSpec&&<SpecificationBuilder t={t} close={()=>setNewSpec(false)} refresh={()=>{setLocalPage(1);setRev(v=>v+1)}}/>}
    <ReadNotice state={references} t={t} retry={()=>setRev(v=>v+1)}/>
    <label>{t('Reference paper','ورقة مرجعية')}<select className="form-control" value={format} onChange={e=>{setFormat(e.target.value);setProfile('');setPage(1);setChecked(null)}}><option value="">{t('Select reference','اختر المرجع')}</option>{formats.map(item=><option value={item.id} key={item.id}>{item.edition} · {item.label}{item.staff_reviewed?' · '+t('Staff-reviewed','راجعها الموظف'):''}</option>)}</select></label>
    <Page data={local.data} page={localPage} setPage={v=>{setLocalPage(v);setFormat('');setProfile('');setChecked(null)}} t={t}/>
    {spec&&<><a href={spec.source} target="_blank" rel="noopener noreferrer">{t('Official reference','المرجع الرسمي')}</a><p>{spec.staff_reviewed&&<span>{spec.source_reference} · </span>}{spec.questions!=null?spec.questions+' '+t('questions','أسئلة'):t('Count not verified','العدد غير متحقق')} · {spec.minutes!=null?spec.minutes+' '+t('minutes','دقائق'):t('Part of a shared 120-minute UTME','جزء من اختبار موحد مدته ١٢٠ دقيقة')}</p>
      {spec.other_components.length>0&&<small>{t('Other required components are not simulated here:','الأجزاء الأخرى غير محاكاة هنا:')} {spec.other_components.map(p=>p.label+' ('+(p.minutes==null?t('Not specified','غير محدد'):p.minutes+' min')+')').join(' · ')}</small>}
      <ReadNotice state={choices} t={t} retry={()=>setRev(v=>v+1)}/>
      <label>{t('Registered mock','اختبار تجريبي مسجل')}<select className="form-control" value={profile} onChange={e=>{setProfile(e.target.value);setChecked(null)}}><option value="">{t('Select mock','اختر الاختبار')}</option>{choices.data?.results.map(row=><option key={row.id} value={row.id}>{row.assessment__title} · {row.assessment__subject__name}</option>)}</select></label>
      <Page data={choices.data} page={page} setPage={v=>{setPage(v);setProfile('');setChecked(null)}} t={t}/>
      <Button disabled={!profile} onClick={()=>setChecked({reference:format,profile})}>{t('Check format','افحص الصيغة')}</Button></>}
    <details className="readiness-registration"><summary>{t('NECO combined paper schedules','جداول أوراق NECO المشتركة')}</summary><label>{t('Subject schedule','جدول المادة')}<select className="form-control" value={sessionId} onChange={e=>setSessionId(e.target.value)}><option value="">{t('Choose subject','اختر المادة')}</option>{references.data?.sessions?.map(item=><option key={item.id} value={item.id}>{item.subject}</option>)}</select></label>{session&&<><a href={session.source} target="_blank" rel="noopener noreferrer">{session.edition}</a><p>{session.session} · {session.minutes} {t('minutes total','دقائق إجمالاً')}</p><small>{t('Individual question counts and separate objective timing are not verified; this combined session is not simulated.','لم تتحقق أعداد الأسئلة والوقت المنفصل للأسئلة الموضوعية؛ هذه الجلسة المشتركة غير محاكاة.')}</small>{session.other_components.map(p=><div key={p.label}>{p.label} · {p.minutes==null?t('Not specified','غير محدد'):p.minutes+' min'}</div>)}</>}</details>
    <ReadNotice state={outcome} t={t} retry={()=>setRev(v=>v+1)}/>
    {outcome.data&&<div className="readiness-registration"><strong>{outcome.data.title}</strong><p>{outcome.data.actual_questions} {t('questions','أسئلة')} · {outcome.data.actual_minutes} {t('minutes','دقائق')}</p><Checks checks={outcome.data.checks} t={t}/>{outcome.data.sections?.map(section=><div key={section.question__subject_id}>{section.question__subject__name} · {section.questions} {t('questions','أسئلة')}</div>)}<small>{t('Known fields only; not official equivalence.','الحقول المعروفة فقط؛ ليست معادلة رسمية.')}</small></div>}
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
function OfficialSyllabusPanel({staff,t}) {
  const [board,setBoard]=useState('jamb'),[search,setSearch]=useState(''),[rev,setRev]=useState(0),[opened,setOpened]=useState(null),[topicSearch,setTopicSearch]=useState('')
  const state=useRead(staff?'sources/':'my/sources/',rev,staff)
  const rows=(state.data?.[board]||[]).filter(row=>row.subject.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))
  const historical=state.data?.nbais_historical
  return <section className="readiness-panel">
    <div className="readiness-heading"><h2>{t('Official syllabuses','المناهج الرسمية')}</h2></div>
    <div className="readiness-grid"><Board value={board} change={v=>{setBoard(v);setSearch('');setOpened(null);setTopicSearch('')}} t={t}/>
      {board==='jamb'&&<label>{t('Find a subject','ابحث عن مادة')}<input type="search" className="form-control" value={search} onChange={e=>setSearch(e.target.value)}/></label>}
    </div>
    {board==='jamb'&&<p>{t('Study the indexed topics and open the official IBASS document for full objectives. Confirm the applicable edition.','راجع الموضوعات وافتح ملف IBASS للأهداف الكاملة وتحقق من الإصدار.')}</p>}
    {board==='waec'&&<p>{t('The board provides subject syllabuses through candidate registration. The public reading list and subject rules are not full syllabuses.','توفر الجهة المناهج عبر تسجيل المرشحين. قائمة القراءة وقواعد المواد ليست مناهج كاملة.')}</p>}
    {board==='neco'&&<p>{t('The 2027 registration guide states that the syllabus is sold separately. Obtain the authorized copy for local mapping.','يوضح دليل تسجيل ٢٠٢٧ أن المنهج يباع بشكل منفصل. احصل على النسخة المصرح بها للربط المحلي.')}</p>}
    <ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/>
    {board==='nbais'&&<p>{t('Obtain the applicable authorized syllabus and paper instructions from NBAIS. Objective practice only; written and oral recitation assessments are not graded here.','احصل على المنهج المعتمد وتعليمات الاختبار من الهيئة. التدريب هنا للأسئلة الموضوعية فقط؛ لا يشمل تصحيح الاختبارات الكتابية أو التلاوة الشفهية.')}</p>}
    {rows.map(row=><div key={row.id}><div className="readiness-row"><div><strong>{row.subject}</strong><small>{row.access==='direct_pdf'?t('Official PDF','ملف رسمي'):row.access==='subject_picker'?t('Official subject catalogue','دليل المواد الرسمي'):row.access==='reading_list'?t('Reading list','قائمة القراءة'):row.access==='paid_syllabus_guidance'?t('Syllabus purchase guidance','إرشادات شراء المنهج'):t('Board guidance','إرشادات الجهة')}</small>{row.topic_count!=null&&<small>{row.topic_count} {t('topics','موضوعات')}</small>}</div>
      <div className="readiness-actions">{row.topic_count!=null&&<Button variant="outline" aria-expanded={opened===row.id} onClick={()=>{setOpened(opened===row.id?null:row.id);setTopicSearch('')}}>{opened===row.id?t('Hide topics','إخفاء الموضوعات'):t('View topics','عرض الموضوعات')}</Button>}
      <Button as="a" variant="outline" href={row.url} target="_blank" rel="noopener noreferrer">{row.access==='direct_pdf'?t('Open PDF','افتح الملف'):row.access==='subject_picker'?t('Open catalogue','افتح الدليل'):t('Open reference','افتح المرجع')}</Button>
      </div></div>
      {opened===row.id&&<section className="readiness-registration" aria-label={row.subject+' '+t('topic index','فهرس الموضوعات')}>
        <p>{t('Local topic index · source retrieved','فهرس موضوعات محلي · تاريخ الوصول إلى المصدر')} {row.retrieved_on} · {row.pdf_page_count} {t('PDF pages','صفحات الملف')}</p>
        <label>{t('Find a topic','ابحث عن موضوع')}<input type="search" className="form-control" value={topicSearch} onChange={e=>setTopicSearch(e.target.value)}/></label>
        <ul>{(row.topics||[]).filter(item=>item.label.toLocaleLowerCase().includes(topicSearch.trim().toLocaleLowerCase())).map(item=><li key={item.code}>{item.label} <small>· {t('PDF page','صفحة الملف')} {item.page}</small></li>)}</ul>
        <Button as="a" variant="outline" href={row.catalogue_url} target="_blank" rel="noopener noreferrer">{t('Open source catalogue','افتح دليل المصدر')}</Button>
      </section>}
    </div>)}
    {board==='waec'&&state.data?.waec_provisional&&<details className="readiness-registration"><summary>{t('Public soft copies · provisional','نسخ إلكترونية عامة · مؤقتة')}</summary><p>{t('Third-party references, not certified current editions.','مراجع من جهات أخرى وليست إصدارات حالية معتمدة.')}</p>{state.data.waec_provisional.map(row=><div className="readiness-row" key={row.id}><div><strong>{row.subject}</strong><small>{row.kind}</small></div><Button as="a" variant="outline" href={row.url} target="_blank" rel="noopener noreferrer">{t('Open copy','افتح النسخة')}</Button></div>)}</details>}
    {board==='nbais'&&historical&&<details className="readiness-registration">
      <summary>{t('2024 timetable · historical subject list','جدول ٢٠٢٤ · قائمة المواد التاريخية')}</summary>
      <p>{t('Past schedule only. Confirm current subjects, paper types and durations with NBAIS.','جدول سابق فقط. تحقق من المواد الحالية وأنواع الاختبارات ومددها لدى الهيئة.')}</p>
      <ul>{historical.groups.map(row=><li key={row.subject}>{t(row.subject,row.subject_ar)} <small>· {t('Papers','الأوراق')} {row.papers.join(', ')}</small></li>)}</ul>
      <Button as="a" variant="outline" href={historical.source_url} target="_blank" rel="noopener noreferrer">{t('Open 2024 timetable','افتح جدول ٢٠٢٤')}</Button>
    </details>}
    {state.data&&!rows.length&&<p>{t('No matching subjects.','لا توجد مواد مطابقة.')}</p>}
  </section>
}

function SupervisedBuilder({t,close,refresh}) {
  const [fields,setFields]=useState({board:'waec',kind:'written',name:'',subject:'',group:'',duration_minutes:'',max_marks:'',rubric:'',remote:false,prompt:''})
  const [rev,setRev]=useState(0)
  const state=useRead('supervised/options/',rev,true)
  const mutation=useSave(refresh)
  const set=(key,value)=>setFields(old=>({...old,[key]:value}))
  const busy=mutation.busy
  return <form className="readiness-registration" onSubmit={event=>{event.preventDefault();mutation.save('supervised/',{...fields,subject:Number(fields.subject),group:Number(fields.group),duration_minutes:Number(fields.duration_minutes)},close)}}>
    <h3>{t('New supervised paper','اختبار حضوري جديد')}</h3>
    <ReadNotice state={state} t={t} retry={()=>setRev(n=>n+1)}/>
    <div className="readiness-grid">
      <Board value={fields.board} change={v=>set('board',v)} t={t} disabled={busy}/>
      <label>{t('Paper type','نوع الاختبار')}<select className="form-control" value={fields.kind} disabled={busy} onChange={e=>set('kind',e.target.value)}>
        <option value="written">{t('Written','كتابي')}</option><option value="oral">{t('Oral','شفهي')}</option><option value="practical">{t('Practical','عملي')}</option>
      </select></label>
      <label>{t('Paper name','اسم الاختبار')}<input className="form-control" required maxLength={150} value={fields.name} disabled={busy} onChange={e=>set('name',e.target.value)}/></label>
      <label>{t('Subject','المادة')}<select required className="form-control" value={fields.subject} disabled={busy} onChange={e=>set('subject',e.target.value)}><option value="">{t('Select subject','اختر المادة')}</option>{state.data?.subjects.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
      <label>{t('Class or group','الفصل أو المجموعة')}<select aria-label={t('Class or group','الفصل أو المجموعة')} required className="form-control" value={fields.group} disabled={busy} onChange={e=>set('group',e.target.value)}><option value="">{t('Select group','اختر المجموعة')}</option>{state.data?.groups.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
      <label>{t('Duration (minutes)','المدة بالدقائق')}<input className="form-control" type="number" required min="1" max="1440" value={fields.duration_minutes} disabled={busy} onChange={e=>set('duration_minutes',e.target.value)}/></label>
      <label>{t('Maximum marks','الدرجة الكلية')}<input className="form-control" type="number" required min=".01" max="99999.99" step=".01" value={fields.max_marks} disabled={busy} onChange={e=>set('max_marks',e.target.value)}/></label>
    </div>
    <label className="readiness-confirm"><input type="checkbox" checked={fields.remote} disabled={busy} onChange={e=>set('remote',e.target.checked)}/>{t('Allow remote completion','إتاحة الإجابة عن بُعد')}</label>
    {fields.remote&&<label>{t('Candidate prompt','تعليمات المرشح')}<textarea className="form-control" required rows={5} maxLength={6000} value={fields.prompt} disabled={busy} onChange={e=>set('prompt',e.target.value)}/></label>}
    <label>{t('Marking rubric (staff only)','معايير التصحيح (للموظفين فقط)')}<textarea className="form-control" required rows={5} maxLength={6000} value={fields.rubric} disabled={busy} onChange={e=>set('rubric',e.target.value)}/></label>
    <small>{t('The active class roster is fixed at creation. Remote papers use a timed submission; staff mark completed evidence.','تثبت قائمة الفصل النشط عند الإنشاء. نفذ الاختبار تحت الإشراف قبل إدخال الدرجات.')}</small>
    {mutation.error&&<p role="alert">{mutation.error}</p>}
    <div className="readiness-actions"><Button type="submit" disabled={busy||!state.data}>{t('Create paper','إنشاء الاختبار')}</Button><Button variant="outline" disabled={busy} onClick={close}>{t('Cancel','إلغاء')}</Button></div>
  </form>
}
function SupervisedMarkRow({row,paper,t,refresh}) {
  const [score,setScore]=useState(row.score??''),[feedback,setFeedback]=useState(row.feedback)
  const mutation=useSave(refresh)
  return <form className="readiness-registration" onSubmit={event=>{event.preventDefault();mutation.save('supervised/marks/'+row.id+'/',{score,feedback})}}>
    <strong>{row.candidate_name} · {row.candidate_code}</strong>
    {paper.remote&&<StaffRemoteEvidence id={row.id} t={t}/>}
    <small>{row.released?t('Released','منشور'):row.score==null?t('Not marked','غير مصحح'):t('Awaiting release','بانتظار النشر')}</small>
    <div className="readiness-grid">
      <label>{t('Marks','الدرجة')} / {paper.max_marks}<input className="form-control" required type="number" min="0" max={paper.max_marks} step=".01" value={score} disabled={mutation.busy||row.released} onChange={e=>setScore(e.target.value)}/></label>
      <label>{t('Feedback','ملاحظات')}<input className="form-control" maxLength={2000} value={feedback} disabled={mutation.busy||row.released} onChange={e=>setFeedback(e.target.value)}/></label>
    </div>
    {mutation.error&&<p role="alert">{mutation.error}</p>}
    <div className="readiness-actions">
      {!row.released&&<Button type="submit" disabled={mutation.busy||score===''}>{t('Save mark','حفظ الدرجة')}</Button>}
      {!row.released&&row.can_release&&<Button variant="outline" disabled={mutation.busy||score!==row.score||feedback!==row.feedback} onClick={()=>mutation.save('supervised/marks/'+row.id+'/publication/',{release:true})}>{t('Release','نشر')}</Button>}
      {row.can_withhold&&<Button variant="outline" disabled={mutation.busy} onClick={()=>mutation.save('supervised/marks/'+row.id+'/publication/',{release:false})}>{t('Withhold','حجب')}</Button>}
    </div>
  </form>
}
const paperType=(kind,t)=>kind==='written'?t('Written','كتابي'):kind==='oral'?t('Oral','شفهي'):t('Practical','عملي')
function SupervisedRoster({paper,t,close}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0)
  const refresh=()=>setRev(n=>n+1)
  const state=useRead('supervised/'+paper.id+'/marks/?page='+page,rev,true)
  return <section className="readiness-panel">
    <div className="readiness-heading"><h3>{paper.name}</h3><Button variant="outline" onClick={close}>{t('Close','إغلاق')}</Button></div>
    <details><summary>{t('Marking rubric','معايير التصحيح')}</summary><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{paper.rubric}</p></details>
    <p>{t('A different authorized staff member must release the mark.','يجب أن ينشر الدرجة موظف آخر مخول.')}</p>
    <ReadNotice state={state} t={t} retry={refresh}/>
    {state.data?.results.map(row=><SupervisedMarkRow key={row.id} row={row} paper={paper} t={t} refresh={refresh}/>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
  </section>
}
function SupervisedPanel({staff,t}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0),[creating,setCreating]=useState(false),[selected,setSelected]=useState(null)
  const refresh=()=>setRev(n=>n+1)
  const state=useRead((staff?'supervised/':'my/supervised/')+'?page='+page,rev,staff)
  return <><section className="readiness-panel">
    <div className="readiness-heading"><h2>{t('Supervised papers','اختبارات حضورية')}</h2>{staff&&<Button onClick={()=>setCreating(v=>!v)}>{t('New paper','اختبار جديد')}</Button>}</div>
    {staff&&<small>{t('Local written, oral and practical assessments. Marks are recorded by staff, not automatically graded.','اختبارات كتابية وشفهية وعملية محلية. يسجل الموظفون الدرجات دون تصحيح آلي.')}</small>}
    {staff&&creating&&<SupervisedBuilder t={t} close={()=>setCreating(false)} refresh={refresh}/>}
    <ReadNotice state={state} t={t} retry={refresh}/>
    {state.data?.results.map(row=><div className="readiness-row" key={row.id}><div><strong>{row.name}</strong><small>{row.board.toUpperCase()} · {row.subject} · {paperType(row.kind,t)}</small>{staff?<small>{row.group} · {row.remote?t('Remote','عن بُعد'):t('In person','حضوري')} · {row.candidate_count} {t('candidates','مرشحون')}</small>:<><p>{row.score} / {row.max_marks}</p>{row.feedback&&<p style={{overflowWrap:'anywhere'}}>{row.feedback}</p>}</>}</div>{staff&&<Button variant="outline" onClick={()=>setSelected(row)}>{t('Mark papers','تصحيح الاختبارات')}</Button>}</div>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
  </section>{staff&&selected&&<SupervisedRoster key={selected.id} paper={selected} t={t} close={()=>setSelected(null)}/>}</>
}


const RECORDING_LIMIT=5*1024*1024
function StaffRemoteEvidence({id,t}) {
  const [opened,setOpened]=useState(false),[src,setSrc]=useState(''),[error,setError]=useState('')
  const state=useRead(opened?'supervised/marks/'+id+'/evidence/':null,0,true)
  const controller=useRef(null)
  const objectUrl=useRef('')
  useEffect(()=>()=>{controller.current?.abort();if(objectUrl.current)URL.revokeObjectURL(objectUrl.current)},[])
  async function loadRecording(){
    controller.current?.abort()
    const request=new AbortController();controller.current=request;setError('')
    try{
      const blob=await staffApiFetch(root+'supervised/marks/'+id+'/recording/',{responseType:'blob',cache:'no-store',signal:request.signal})
      if(request.signal.aborted)return
      if(objectUrl.current)URL.revokeObjectURL(objectUrl.current)
      objectUrl.current=URL.createObjectURL(blob);setSrc(objectUrl.current)
    }catch(e){if(!request.signal.aborted)setError(e.message)}
  }
  return <div><Button variant="outline" onClick={()=>setOpened(v=>!v)}>{opened?t('Hide evidence','إخفاء الإجابة'):t('Review evidence','مراجعة الإجابة')}</Button>
    {opened&&<div className="readiness-registration">
      {state.loading&&<p role="status">{t('Loading…','جار التحميل…')}</p>}
      {(state.error||state.data?.pending)&&<p role="status">{t('No completed evidence available.','لا توجد إجابة مكتملة.')}</p>}
      {state.data?.essay&&<p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{state.data.essay}</p>}
      {state.data?.recording_size>0&&<><Button variant="outline" onClick={loadRecording}>{t('Load recording','تحميل التسجيل')}</Button>
        {src&&(state.data.recording_type.startsWith('audio/')?<audio controls src={src}/>:<video controls playsInline src={src} style={{maxWidth:'100%'}}/>)}</>}
      {error&&<p role="alert">{error}</p>}
    </div>}
  </div>
}
function CandidateRecorder({kind,t,file,setFile,disabled}) {
  const [recording,setRecording]=useState(false),[waiting,setWaiting]=useState(false),[error,setError]=useState('')
  const stream=useRef(null),recorder=useRef(null),mounted=useRef(true),preview=useRef(null)
  const [url,setUrl]=useState('')
  const video=kind==='practical'
  function stop(){
    if(recorder.current?.state==='recording')recorder.current.stop()
    stream.current?.getTracks().forEach(track=>track.stop())
    stream.current=null
  }
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;stop()}},[])
  useEffect(()=>{if(disabled)stop()},[disabled])
  useEffect(()=>{if(!file){setUrl('');return}const objectUrl=URL.createObjectURL(file);setUrl(objectUrl);return()=>URL.revokeObjectURL(objectUrl)},[file])
  async function start(){
    setError('');setWaiting(true)
    try{
      if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw Error(t('Recording is unavailable in this browser. Choose a recording file instead.','التسجيل غير متاح في هذا المتصفح. اختر ملف تسجيل.'))
      const input=await navigator.mediaDevices.getUserMedia({audio:true,video:video?{width:{ideal:640},height:{ideal:360},frameRate:{ideal:15,max:24}}:false})
      if(!mounted.current||disabled){input.getTracks().forEach(track=>track.stop());return}
      stream.current=input
      if(preview.current&&video){preview.current.srcObject=input}
      const formats=video?['video/webm;codecs=vp8,opus','video/mp4','video/webm']:['audio/webm;codecs=opus','audio/mp4','audio/webm','audio/ogg']
      const mime=formats.find(x=>MediaRecorder.isTypeSupported(x))
      if(!mime)throw Error(t('Unsupported recording format. Choose a file instead.','تنسيق التسجيل غير مدعوم. اختر ملفا.'))
      const instance=new MediaRecorder(input,{mimeType:mime,audioBitsPerSecond:64000,...(video?{videoBitsPerSecond:350000}:{})})
      recorder.current=instance
      let parts=[],bytes=0,oversize=false
      instance.ondataavailable=event=>{
        if(!event.data.size)return
        bytes+=event.data.size
        if(bytes>RECORDING_LIMIT){oversize=true;stop();return}
        parts.push(event.data)
      }
      instance.onstop=()=>{
        if(!mounted.current)return
        setRecording(false)
        if(preview.current)preview.current.srcObject=null
        if(oversize){setError(t('Recording exceeded 5 MiB. Try a shorter recording.','تجاوز التسجيل ٥ ميبيبايت. حاول تسجيلًا أقصر.'));return}
        if(bytes){const type=(instance.mimeType||mime).split(';')[0];setFile(new File(parts,'response.'+(type.includes('mp4')?(video?'mp4':'m4a'):type.includes('ogg')?'ogg':'webm'),{type}))}
      }
      instance.onerror=()=>{stop();if(mounted.current)setError(t('Recording failed. Try again or choose a file.','فشل التسجيل. حاول مرة أخرى أو اختر ملفا.'))}
      setFile(null);instance.start(250);setRecording(true)
    }catch(e){stop();if(mounted.current)setError(e.message)}
    finally{if(mounted.current)setWaiting(false)}
  }
  function choose(event){
    setError('');const selected=event.target.files?.[0]
    if(!selected)return
    if(selected.size>RECORDING_LIMIT){setError(t('Choose a recording no larger than 5 MiB.','اختر تسجيلا لا يتجاوز ٥ ميبيبايت.'));return}
    setFile(selected)
  }
  return <div className="readiness-registration">
    <small>{t('Your microphone or camera is used only after you choose Record. Staff review only the final recording you submit. Maximum 5 MiB.','يستخدم الميكروفون أو الكاميرا عند اختيار التسجيل فقط. يراجع الموظفون التسجيل النهائي الذي ترسله فقط. الحد ٥ ميبيبايت.')}</small>
    {video&&<video ref={preview} autoPlay muted playsInline style={{maxWidth:'100%',display:recording?'block':'none'}}/>}
    <div className="readiness-actions">{recording?<Button variant="outline" onClick={stop}>{t('Stop recording','إيقاف التسجيل')}</Button>:<Button variant="outline" disabled={disabled||waiting} onClick={start}>{t('Record','تسجيل')}</Button>}</div>
    <label>{t('Or choose a recording','أو اختر تسجيلا')}<input className="form-control" type="file" accept={video?'video/webm,video/mp4':'audio/webm,audio/mp4,audio/ogg,audio/wav,audio/x-wav'} onChange={choose} disabled={disabled||recording||waiting}/></label>
    {url&&!recording&&(video?<video controls playsInline src={url} style={{maxWidth:'100%'}}/>:<audio controls src={url}/>)}
    {error&&<p role="alert">{error}</p>}
  </div>
}
function RemoteAnswer({initial,t,close,refresh}) {
  const [detail,setDetail]=useState(initial),[essay,setEssay]=useState(initial.essay||''),[file,setFile]=useState(null)
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[saved,setSaved]=useState('')
  const [clock,setClock]=useState(Date.now())
  const offset=useRef(new Date(initial.server_now).getTime()-Date.now())
  const requests=useRef(new Set())
  useEffect(()=>{const id=setInterval(()=>setClock(Date.now()),1000);return()=>{clearInterval(id);requests.current.forEach(r=>r.abort())}},[])
  const remaining=detail.expires_at?Math.max(0,Math.ceil((new Date(detail.expires_at).getTime()-clock-offset.current)/1000)):0
  const active=detail.status==='in_progress'&&remaining>0
  const written=detail.kind==='written'
  async function send(path,body){
    const controller=new AbortController();requests.current.add(controller)
    try{return await apiFetch(root+'my/remote/'+detail.id+'/'+path+'/',{method:'POST',body,signal:controller.signal,cache:'no-store'})}
    finally{requests.current.delete(controller)}
  }
  async function start(){
    if(busy)return
    setBusy(true);setError('')
    try{const next=await send('start',{});offset.current=new Date(next.server_now).getTime()-Date.now();setClock(Date.now());setDetail(next);setEssay(next.essay||'')}
    catch(e){setError(e.message)}finally{setBusy(false)}
  }
  useEffect(()=>{
    if(!active||!written||busy||essay===(detail.essay||''))return
    const timer=setTimeout(()=>{
      send('save',{essay,finalize:false}).then(next=>{
        setSaved(t('Draft saved','حفظت المسودة'))
        if(next.status!=='in_progress')setDetail(next)
        else setDetail(old=>({...old,essay:next.essay}))
      }).catch(e=>{if(e.name!=='AbortError')setSaved(t('Draft not saved. Check your connection.','لم تحفظ المسودة. تحقق من الاتصال.'))})
    },900)
    return()=>clearTimeout(timer)
  },[essay,active,written,busy,detail.essay])
  async function finish(){
    if(busy||!active)return
    setBusy(true);setError('')
    try{
      let body={essay,finalize:true}
      if(!written){body=new FormData();body.append('finalize','true');body.append('recording',file)}
      const next=await send('save',body);setDetail(next);setFile(null);refresh()
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  return <section className="readiness-panel">
    <div className="readiness-heading"><h3>{detail.name}</h3><Button variant="outline" disabled={busy} onClick={close}>{t('Close','إغلاق')}</Button></div>
    {detail.status==='available'&&<><p>{detail.duration_minutes} {t('minutes. Start when ready. The timer continues if you leave.','دقيقة. ابدأ عندما تكون جاهزا. يستمر المؤقت عند الخروج.')}</p><Button disabled={busy} onClick={start}>{t('Start paper','ابدأ الاختبار')}</Button></>}
    {active&&<><strong role="timer">{Math.floor(remaining/60)}:{String(remaining%60).padStart(2,'0')}</strong><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{detail.prompt}</p>
      {written?<><label>{t('Your essay','إجابتك الكتابية')}<textarea className="form-control" rows={12} maxLength={30000} disabled={busy} value={essay} onChange={e=>setEssay(e.target.value)}/></label><small role="status">{saved||t('Drafts save automatically.','تحفظ المسودات تلقائيا.')}</small></>:<CandidateRecorder kind={detail.kind} t={t} file={file} setFile={setFile} disabled={busy||!active}/>}
      <Button disabled={busy||(written?!essay.trim():!file)} onClick={finish}>{t('Submit final answer','إرسال الإجابة النهائية')}</Button></>}
    {detail.status==='submitted'&&<p role="status">{t('Submitted. Your examiner will review your answer.','تم الإرسال. سيراجع المصحح إجابتك.')}</p>}
    {(detail.status==='expired'||detail.status==='in_progress'&&!active)&&<p role="status">{t('Time ended. Saved written work is frozen for review; an unsent recording cannot be submitted.','انتهى الوقت. تثبت الإجابة الكتابية المحفوظة للمراجعة؛ لا يمكن إرسال تسجيل غير مرسل.')}</p>}
    {error&&<p role="alert">{error}</p>}
  </section>
}
function RemoteWorkspace({id,t,close,refresh}) {
  const [rev,setRev]=useState(0)
  const state=useRead('my/remote/'+id+'/',rev,false)
  return state.data?<RemoteAnswer initial={state.data} t={t} close={close} refresh={refresh}/>:<section className="readiness-panel"><Button variant="outline" onClick={close}>{t('Close','إغلاق')}</Button><ReadNotice state={state} t={t} retry={()=>setRev(v=>v+1)}/></section>
}
function RemotePanel({t}) {
  const [page,setPage]=useState(1),[rev,setRev]=useState(0),[selected,setSelected]=useState(null)
  const refresh=()=>setRev(v=>v+1)
  const state=useRead('my/remote/?page='+page,rev,false)
  if(selected)return <RemoteWorkspace key={selected} id={selected} t={t} close={()=>{setSelected(null);refresh()}} refresh={refresh}/>
  return <section className="readiness-panel"><h2>{t('Online papers','اختبارات عن بُعد')}</h2><ReadNotice state={state} t={t} retry={refresh}/>
    {state.data?.results.map(row=><div className="readiness-row" key={row.id}><div><strong>{row.name}</strong><small>{row.subject} · {paperType(row.kind,t)} · {row.duration_minutes} {t('min','دقيقة')}</small></div><Button variant="outline" onClick={()=>setSelected(row.id)}>{row.status==='available'?t('Open','فتح'):row.status==='in_progress'?t('Resume','متابعة'):t('View status','عرض الحالة')}</Button></div>)}
    <Page data={state.data} page={page} setPage={setPage} t={t}/>
  </section>
}

export default function ReadinessExtensions({staff,t,available}) {
  const [tab,setTab]=useState('syllabus')
  return <div className="readiness-extensions">
    <div className="readiness-actions" role="group" aria-label={t('Preparation resources','موارد الاستعداد')}>
      <Button variant={tab==='syllabus'?'primary':'outline'} aria-pressed={tab==='syllabus'} onClick={()=>setTab('syllabus')}>{t('Syllabus','المنهج')}</Button>
      <Button variant={tab==='sources'?'primary':'outline'} aria-pressed={tab==='sources'} onClick={()=>setTab('sources')}>{t('Official syllabuses','المناهج الرسمية')}</Button>
      <Button variant={tab==='programme'?'primary':'outline'} aria-pressed={tab==='programme'} onClick={()=>setTab('programme')}>{t('Mock programmes','البرامج التجريبية')}</Button>
      <Button variant={tab==='supervised'?'primary':'outline'} aria-pressed={tab==='supervised'} onClick={()=>setTab('supervised')}>{t('Supervised papers','اختبارات حضورية')}</Button>
      {!staff&&<Button variant={tab==='remote'?'primary':'outline'} aria-pressed={tab==='remote'} onClick={()=>setTab('remote')}>{t('Online papers','اختبارات عن بُعد')}</Button>}
      {staff&&<Button variant={tab==='format'?'primary':'outline'} aria-pressed={tab==='format'} onClick={()=>setTab('format')}>{t('Format check','فحص الصيغة')}</Button>}
    </div>
    {tab==='syllabus'?<SyllabusPanel staff={staff} t={t}/>:tab==='sources'?<OfficialSyllabusPanel staff={staff} t={t}/>:tab==='remote'&&!staff?<RemotePanel t={t}/>:tab==='supervised'?<SupervisedPanel staff={staff} t={t}/>:tab==='format'&&staff?<FormatPanel t={t}/>:<ProgrammePanel staff={staff} t={t} available={available}/>}
  </div>
}

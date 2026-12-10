import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { learningRequest, learningList, eligibleContexts, learningError, learningPayload, learningActions } from '../../services/teachingLearning.js'
import './learning.css'

export const learningTabs = [['schemes', 'Schemes of Work', 'خطط العمل'], ['plans', 'Plan Lessons', 'تخطيط الدروس'], ['deliveries', 'Record Lesson', 'تسجيل الدرس'], ['coverage', 'Curriculum Coverage', 'تغطية المنهج']]
const empty = { title: '', intended_date: '', learning_intentions: '', activities: '', resource_notes: '', assessment_approach: '', delivery_date: '', start_time: '', end_time: '', notes: '', reason: '', objectives: [], items: [], teacher: '', plan: '', scheme_item: '' }

export function LearningFeedback({ error, message, retry, t = en => en }) {
  return <>{error && <div role="alert"><p>{error}</p><button type="button" onClick={retry}>{t('Reload records', 'إعادة تحميل السجلات')}</button></div>}{message && <p role="status">{message}</p>}</>
}

export function LearningContextStatus({ loading, empty: noAllocations, t = en => en }) {
  if (noAllocations) return <p>{t('No eligible published curriculum is allocated. Ask your administrator to review curriculum allocation and teaching assignments.', 'لا يوجد منهج منشور مخصص لك. اطلب من المسؤول مراجعة تخصيص المنهج وتكليفات التدريس.')}</p>
  return <p role="status">{loading ? t('Loading learning context…', 'جار تحميل سياق التعلم…') : t('Learning context unavailable.', 'سياق التعلم غير متاح.')}</p>
}

export function ObjectiveChoices({ objectives, selected, onChange, label = 'Objectives' }) {
  return <fieldset><legend>{label}</legend>{objectives.map(obj => <label className="learning-check" key={obj.id}><input type="checkbox" checked={selected.includes(obj.id)} onChange={event => onChange(event.target.checked ? [...selected, obj.id] : selected.filter(id => id !== obj.id))} /><span><bdi>{obj.code}</bdi> · {obj.title}</span></label>)}</fieldset>
}

export function CoverageSummary({ data, t = en => en }) {
  return <section aria-label={t('Curriculum coverage', 'تغطية المنهج')}><h2>{t('Recorded teaching', 'التدريس المسجل')}</h2><p>{data.taught} / {data.total} {t('objectives taught', 'أهداف تم تدريسها')} · {data.remaining} {t('remaining', 'متبقية')} · {data.percentage == null ? t('No objectives', 'لا توجد أهداف') : `${data.percentage}%`}</p><p>{t('Planned content is separate from actual teaching. Delivery does not measure learner mastery.', 'التخطيط منفصل عن التدريس الفعلي. تسجيل التدريس لا يقيس إتقان المتعلم.')}</p>{data.scheme_progress && <p>{t('Scheme progress', 'تقدم خطة العمل')}: {data.scheme_progress.taught} / {data.scheme_progress.total} · {data.scheme_progress.percentage == null ? '—' : `${data.scheme_progress.percentage}%`}</p>}<ul>{data.objectives.map(obj => <li key={obj.id}>{obj.title} — {obj.taught ? t('Taught', 'تم التدريس') : t('Not yet recorded', 'لم يسجل بعد')} {obj.planned && <small>({t('Planned', 'مخطط')})</small>}</li>)}</ul></section>
}

function LearningWorkspace({ section, institution }) {
  const { label: t } = useLanguageMode()
  const location = useLocation()
  const [contexts, setContexts] = useState(null)
  const [filters, setFilters] = useState({ session: '', period: '', group: '', subject: '' })
  const [allocationId, setAllocationId] = useState('')
  const [records, setRecords] = useState([])
  const [schemes, setSchemes] = useState([])
  const [plans, setPlans] = useState([])
  const [coverage, setCoverage] = useState(null)
  const [schemeId, setSchemeId] = useState('')
  const [reportPeriod, setReportPeriod] = useState('')
  const [form, setForm] = useState(empty)
  const [editing, setEditing] = useState(null)
  const [pendingVoid, setPendingVoid] = useState(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [reload, setReload] = useState(0)
  const activeContext = useRef('')
  activeContext.current = `${institution}:${allocationId}:${section}`
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => {
    const controller = new AbortController()
    learningRequest(institution, 'contexts/', undefined, 'GET', undefined, controller.signal).then(data => {
      if (controller.signal.aborted) return
      if (String(data.institution) !== String(institution) || !Array.isArray(data.allocations)) throw new Error('Workspace context changed.')
      setContexts(data)
      const requested = new URLSearchParams(location.search).get('allocation')
      setAllocationId(requested && data.allocations.some(row => String(row.id) === requested) ? requested : '')
      setLoading(false)
    }).catch(err => { if (!controller.signal.aborted) { setError(learningError(err)); setLoading(false) } })
    return () => controller.abort()
  }, [institution, location.search])
  const eligible = eligibleContexts(contexts?.allocations || [], filters)
  const allocation = eligible.find(row => String(row.id) === allocationId)
  useEffect(() => {
    setRecords([]); setCoverage(null); setSchemes([]); setPlans([]); setEditing(null); setForm(empty); setSchemeId(''); setReportPeriod(''); setPendingVoid(null); setBusy(false)
  }, [allocationId, section])
  useEffect(() => {
    if (!allocation) return
    const controller = new AbortController()
    setLoading(true); setError('')
    const load = async () => {
      const [schemeRows, planRows, deliveryRows] = await Promise.all(['schemes', 'plans', 'deliveries'].map(kind => learningList(institution, kind, allocation.id, undefined, controller.signal)))
      const data = section === 'coverage' ? await learningRequest(institution, `coverage/${allocation.id}/`, undefined, 'GET', undefined, controller.signal) : null
      if (!controller.signal.aborted) { setSchemes(schemeRows); setPlans(planRows); setRecords(section === 'schemes' ? schemeRows : section === 'plans' ? planRows : deliveryRows); setCoverage(data); setLoading(false) }
    }
    load().catch(err => { if (!controller.signal.aborted) { setError(learningError(err)); setLoading(false) } })
    return () => controller.abort()
  }, [institution, allocation?.id, section, reload])
  const field = (key, value) => setForm(old => ({ ...old, [key]: value }))
  async function execute(path, body, method = 'POST') {
    const context = activeContext.current
    setBusy(true); setError(''); setMessage('')
    try {
      await learningRequest(institution, path, body, method)
      if (alive.current && context === activeContext.current) { setMessage(t('Saved.', 'تم الحفظ.')); setEditing(null); setPendingVoid(null); setReason(''); setForm(empty); setReload(value => value + 1) }
    } catch (err) { if (alive.current && context === activeContext.current) setError(learningError(err)) }
    finally { if (alive.current && context === activeContext.current) setBusy(false) }
  }
  function edit(row, correcting = false) {
    setEditing(row); setError('')
    setForm({ ...empty, ...row, correcting, items: row.items || [], plan: row.plan || '', scheme_item: row.scheme_item || '', start_time: row.start_time || '', end_time: row.end_time || '', reason: '' })
  }
  async function refreshCoverage(event) {
    event.preventDefault()
    const context = activeContext.current
    setBusy(true); setError('')
    try {
      const query = new URLSearchParams()
      if (schemeId) query.set('scheme', schemeId)
      if (reportPeriod) query.set('period', reportPeriod)
      const data = await learningRequest(institution, 'coverage/' + allocation.id + '/?' + query, undefined, 'GET')
      if (alive.current && context === activeContext.current) setCoverage(data)
    } catch (err) {
      if (alive.current && context === activeContext.current) setError(learningError(err))
    } finally {
      if (alive.current && context === activeContext.current) setBusy(false)
    }
  }
  function submit(event) {
    event.preventDefault()
    if (!allocation || busy) return
    const body = learningPayload(section, form, allocation, editing)
    execute(`${section}/${editing ? `${editing.id}/${section === 'deliveries' ? 'correct/' : ''}` : ''}`, body, editing && section !== 'deliveries' ? 'PUT' : 'POST')
  }
  function changeFilter(key, value) { setFilters(old => key === 'session' ? { session: value, period: '', group: '', subject: '' } : key === 'period' ? { ...old, period: value, group: '', subject: '' } : key === 'group' ? { ...old, group: value, subject: '' } : { ...old, subject: value }); setAllocationId(''); setError(''); setMessage('') }
  const text = (key, label, type = 'text', required = false) => <label>{t(label, { Title: 'العنوان', 'Intended date': 'تاريخ التدريس المخطط', 'Actual delivery date': 'تاريخ التدريس الفعلي', 'Start time': 'وقت البداية', 'End time': 'وقت النهاية', Reason: 'السبب' }[label] || label)}<input type={type} required={required} value={form[key] || ''} onChange={event => field(key, event.target.value)} /></label>
  const area = (key, label) => <label>{t(label, { 'Learning intentions': 'أهداف التعلم', Activities: 'أنشطة التدريس', 'Resource notes': 'ملاحظات الموارد', 'Assessment approach': 'أسلوب التقييم', 'Delivery notes': 'ملاحظات التدريس' }[label] || label)}<textarea value={form[key] || ''} onChange={event => field(key, event.target.value)} /></label>
  const canCreate = allocation && (allocation.operational || section === 'deliveries' && contexts.administrator)
  const updateItem = (index, key, value) => field('items', form.items.map((item, i) => i === index ? { ...item, [key]: value } : item))
  return <section className="learning-workspace"><header><h1>{t(...learningTabs.find(tab => tab[0] === section).slice(1))}</h1><nav aria-label={t('Teaching workflow', 'سير عمل التدريس')}>{learningTabs.map(([key, en, ar]) => <Link aria-current={section === key ? 'page' : undefined} key={key} to={`/app/learning/${key}`}>{t(en, ar)}</Link>)}</nav></header>
    <LearningFeedback error={error} message={message} t={t} retry={() => contexts ? (setEditing(null), setForm(empty), setReload(value => value + 1)) : window.location.reload()} />
    {!contexts ? <LearningContextStatus loading={loading} t={t} /> : !contexts.allocations.length ? <LearningContextStatus empty t={t} /> : <>
      <div className="learning-filters">{[['session', 'Academic session', 'الجلسة الدراسية'], ['period', 'Academic period', 'الفترة الدراسية'], ['group', 'Class', 'الفصل'], ['subject', 'Subject', 'المادة']].map(([key, label, ar]) => {
        const options = new Map(eligibleContexts(contexts.allocations || [], key === 'session' ? {} : { ...filters, [key]: '' }).map(row => [String(row[key] ?? 'session'), row[`${key}_name`] || t('Whole session', 'الجلسة كاملة')]))
        return <label key={key}>{t(label, ar)}<select value={filters[key]} onChange={event => changeFilter(key, event.target.value)}><option value="">{t('All eligible', 'جميع المتاح')}</option>{[...options].map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      })}<label>{t('Allocated curriculum', 'المنهج المخصص')}<select value={allocation ? allocationId : ''} onChange={event => { setAllocationId(event.target.value); setMessage(''); setError('') }}><option value="">{t('Choose curriculum and class', 'اختر المنهج والفصل')}</option>{eligible.map(row => <option key={row.id} value={row.id}>{row.group_name} · {row.subject_name} · {row.session_name} · {row.period_name || t('Whole session', 'الجلسة كاملة')} · {row.curriculum_title} v{row.revision} #{row.id}</option>)}</select></label></div>
      {!allocation ? <p>{t('Select an eligible curriculum allocation to continue.', 'اختر تخصيص منهج متاحًا للمتابعة.')}</p> : <><p><bdi>{allocation.group_name} · {allocation.subject_name} · {allocation.session_name} · {allocation.period_name}</bdi> — {t('Curriculum revision', 'إصدار المنهج')} {allocation.revision}</p>{loading ? <p role="status">{t('Loading records…', 'جار تحميل السجلات…')}</p> : <>
        {section === 'coverage' ? <>{coverage && <CoverageSummary data={coverage} t={t} />}<form onSubmit={refreshCoverage}><label>{t('Scheme progress', 'تقدم خطة العمل')}<select disabled={busy} value={schemeId} onChange={event => setSchemeId(event.target.value)}><option value="">{t('No scheme filter', 'بدون خطة عمل')}</option>{schemes.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}</select></label><label>{t('Reporting period (optional)', 'معرف فترة التقرير (اختياري)')}<select disabled={busy} value={reportPeriod} onChange={event => setReportPeriod(event.target.value)}><option value="">{t('All dates in allocation', '\u062c\u0645\u064a\u0639 \u062a\u0648\u0627\u0631\u064a\u062e \u0627\u0644\u062a\u062e\u0635\u064a\u0635')}</option>{allocation.periods.map(period => <option key={period.id} value={period.id}>{period.name}</option>)}</select></label><button disabled={busy}>{t('Update coverage', 'تحديث التغطية')}</button></form></> : <>
          {canCreate && <form className="learning-editor" onSubmit={submit}><h2>{editing ? t('Edit / correct record', 'تعديل أو تصحيح السجل') : t('Create record', 'إنشاء سجل')}</h2><fieldset disabled={busy}>{contexts.administrator && !editing && <label>{t('Actual / responsible teacher', 'المعلم الفعلي أو المسؤول')}<select required value={form.teacher} onChange={event => setForm(old => ({ ...old, teacher: event.target.value, scheme_item: '', plan: '' }))}><option value="">{t('Choose teacher', 'اختر المعلم')}</option>{allocation.teachers.filter(row => section === 'deliveries' || row.operational).map(row => <option key={row.teacher_id} value={row.teacher_id}>{`${row.teacher__user__first_name} ${row.teacher__user__last_name}`.trim() || `Teacher ${row.teacher_id}`}</option>)}</select></label>}
            {section !== 'deliveries' && text('title', 'Title', 'text', true)}
            {section === 'schemes' ? <><ol>{form.items.map((item, index) => <li key={index}><label>{t('Item title', 'عنوان البند')}<input required value={item.title} onChange={event => updateItem(index, 'title', event.target.value)} /></label><label>{t('Target date', 'التاريخ المستهدف')}<input type="date" value={item.target_date || ''} onChange={event => updateItem(index, 'target_date', event.target.value)} /></label><label>{t('Notes', 'ملاحظات')}<textarea value={item.notes} onChange={event => updateItem(index, 'notes', event.target.value)} /></label><ObjectiveChoices objectives={allocation.objectives} selected={item.objectives} onChange={value => updateItem(index, 'objectives', value)} label={t('Objectives', 'الأهداف')} /><button type="button" disabled={!index} onClick={() => { const items = [...form.items]; [items[index - 1], items[index]] = [items[index], items[index - 1]]; field('items', items) }}>{t('Move up', 'تحريك لأعلى')}</button><button type="button" onClick={() => field('items', form.items.filter((_, i) => i !== index))}>{t('Remove draft item', 'إزالة بند المسودة')}</button></li>)}</ol><button type="button" onClick={() => field('items', [...form.items, { title: '', notes: '', target_date: '', objectives: [] }])}>{t('Add scheme item', 'إضافة بند')}</button></> : <>
              {section === 'plans' ? <>{text('intended_date', 'Intended date', 'date', true)}<label>{t('Scheme item (optional)', 'بند خطة العمل (اختياري)')}<select value={form.scheme_item} onChange={event => field('scheme_item', event.target.value)}><option value="">{t('Standalone plan', 'خطة مستقلة')}</option>{schemes.filter(s => !form.teacher || String(s.teacher) === String(form.teacher)).flatMap(s => s.items.map(item => <option key={item.id} value={item.id}>{s.title} · {item.title}</option>))}</select></label>{area('learning_intentions', 'Learning intentions')}{area('activities', 'Activities')}{area('resource_notes', 'Resource notes')}{area('assessment_approach', 'Assessment approach')}</> : <><label>{t('Ready lesson plan (optional)', 'خطة درس جاهزة (اختياري)')}<select value={form.plan} onChange={event => field('plan', event.target.value)}><option value="">{t('Record without a plan', 'تسجيل بدون خطة')}</option>{plans.filter(row => row.status === 'ready' && (!form.teacher || String(row.teacher) === String(form.teacher))).map(row => <option key={row.id} value={row.id}>{row.title} · v{row.revision}</option>)}</select></label>{text('delivery_date', 'Actual delivery date', 'date', true)}{text('start_time', 'Start time', 'time')}{text('end_time', 'End time', 'time')}{area('notes', 'Delivery notes')}{text('reason', 'Reason', 'text', Boolean(editing || contexts.administrator))}<p>{t('Backdated recording requires a reason. Optional times must both be supplied; end must follow start.', 'التسجيل بأثر رجعي يتطلب سببًا. عند إدخال الوقت يلزم إدخال البداية والنهاية بترتيب صحيح.')}</p></>}
              <ObjectiveChoices objectives={allocation.objectives} selected={form.objectives} onChange={value => field('objectives', value)} label={t(section === 'deliveries' ? 'Objectives actually taught' : 'Planned objectives', section === 'deliveries' ? 'الأهداف التي تم تدريسها فعليًا' : 'الأهداف المخططة')} />
            </>}<button disabled={busy}>{busy ? t('Saving…', 'جار الحفظ…') : t(editing ? 'Save changes' : 'Save record', editing ? 'حفظ التعديلات' : 'حفظ السجل')}</button>{editing && <button type="button" onClick={() => { setEditing(null); setForm(empty) }}>{t('Cancel editing', 'إلغاء التعديل')}</button>}</fieldset></form>}
          <h2>{t('Records and history', 'السجلات والتاريخ')}</h2>{!records.length && <p>{t('No records in this allocation yet.', 'لا توجد سجلات لهذا التخصيص بعد.')}</p>}<ul className="learning-records">{records.map(row => <li key={row.id}><h3>{row.title || row.delivery_date} <small>#{row.id}</small></h3><p>{row.teacher_name} · {row.status || (row.voided ? t('Voided', 'ملغى') : row.effective ? t('Effective delivery', 'تدريس فعال') : t('Superseded', 'تم تصحيحه'))} {row.revision && `· v${row.revision}`} {row.used && `· ${t('Used', 'مستخدمة')}`}</p><p>{t('Recorded at', 'وقت التسجيل')}: <bdi>{row.created_at}</bdi> {row.previous && `· ${t('Previous record', 'السجل السابق')} #${row.previous}`}</p>{row.intended_date && <p>{row.intended_date}</p>}{row.reason && <p>{t('Reason', 'السبب')}: {row.reason}</p>}{['learning_intentions', 'activities', 'resource_notes', 'assessment_approach', 'notes'].map(key => row[key] && <p className="learning-notes" key={key}>{row[key]}</p>)}{row.items && <ol>{row.items.map(item => <li key={item.id}>{item.title} · {item.target_date}<p>{item.notes}</p><p>{item.objectives.map(id => allocation.objectives.find(obj => obj.id === id)?.title).join(' · ')}</p></li>)}</ol>}{row.objectives && <p>{row.objectives.map(id => allocation.objectives.find(obj => obj.id === id)?.title).join(' · ')}</p>}
            {row.can_manage && !busy && <div className="learning-actions">{learningActions(section, row).includes('edit') && <><button onClick={() => edit(row)}>{t('Edit draft', 'تعديل المسودة')}</button><button onClick={() => execute(`${section}/${row.id}/ready/`, { version: row.version })}>{t('Mark ready', 'وضع علامة جاهز')}</button></>}{learningActions(section, row).includes('revise') && <form onSubmit={event => { event.preventDefault(); execute(`plans/${row.id}/revise/`, { version: row.version, reason }) }}><label>{t('Revision reason', 'سبب المراجعة')}<input required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label><button>{t('Create revision', 'إنشاء إصدار جديد')}</button></form>}{learningActions(section, row).includes('correct') && <><button onClick={() => edit(row, true)}>{t('Correct', 'تصحيح')}</button><button onClick={() => { setPendingVoid(row); setReason('') }}>{t('Void record', 'إلغاء السجل')}</button></>}</div>}
          </li>)}</ul>{pendingVoid && <form className="learning-editor" onSubmit={event => { event.preventDefault(); execute(`deliveries/${pendingVoid.id}/void/`, { reason }) }}><h3>{t('Confirm voiding', 'تأكيد الإلغاء')} #{pendingVoid.id}</h3><p>{t('History will be retained. This delivery will stop counting towards coverage.', 'سيتم الاحتفاظ بالتاريخ ولن يحتسب هذا التدريس في التغطية.')}</p><label>{t('Reason', 'السبب')}<input required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label><button disabled={busy}>{t('Confirm void', 'تأكيد الإلغاء')}</button><button type="button" onClick={() => setPendingVoid(null)}>{t('Cancel', 'إلغاء')}</button></form>}
        </>}
      </>}</>}
    </>}
  </section>
}

export function LearningAccessNotice({ role, mode, decision, t = en => en }) {
  const authorised = ['teacher', 'institution_admin', 'platform_admin'].includes(role)
  const reasons = {
    not_configured: ['Teaching & Learning access has not been configured for this institution.', 'لم يتم إعداد الوصول إلى التدريس والتعلم لهذه المؤسسة.'],
    plan_restricted: ['Teaching & Learning is not included in this institution’s current access.', 'التدريس والتعلم غير مشمولين في الوصول الحالي لهذه المؤسسة.'],
    subscription_inactive: ['Teaching & Learning is unavailable because institution subscription access is inactive.', 'التدريس والتعلم غير متاحين لأن وصول اشتراك المؤسسة غير نشط.'],
    activation_required: ['Institution access must be activated before Teaching & Learning can be used.', 'يجب تفعيل وصول المؤسسة قبل استخدام التدريس والتعلم.'],
    access_suspended: ['Institution access is suspended. Teaching & Learning is unavailable.', 'وصول المؤسسة معلق. التدريس والتعلم غير متاحين.'],
    existing_access: ['Teaching & Learning is not enabled under this institution’s existing access configuration.', 'التدريس والتعلم غير مفعلين ضمن إعداد الوصول الحالي للمؤسسة.'],
  }
  return <section className="learning-workspace"><h1>{t('Teaching & Learning', 'التدريس والتعلم')}</h1><div role="alert">
    {!authorised ? <p>{t('Your current workspace role does not permit Teaching & Learning access.', 'دورك الحالي لا يسمح بالوصول إلى التدريس والتعلم.')}</p>
      : mode === 'managed_exam' ? <p>{t('Teaching & Learning is unavailable in managed examination workspaces.', 'التدريس والتعلم غير متاحين في مساحات الاختبارات المدارة.')}</p>
        : <><p>{t(...(reasons[decision?.reason] || ['Teaching & Learning access is not confirmed for this institution.', 'لم يتم تأكيد وصول هذه المؤسسة إلى التدريس والتعلم.']))}</p>
          <p>{t('Ask your institution administrator or platform operator to review the existing access configuration. A teaching assignment alone does not enable this module.', 'اطلب من مسؤول المؤسسة أو مشغل المنصة مراجعة إعداد الوصول الحالي. التكليف بالتدريس وحده لا يفعل هذه الوحدة.')}</p>
          <p>{t('This access restriction is separate from academic context, teaching assignments and published curriculum allocations. Those are checked after access is enabled.', 'هذا القيد منفصل عن السياق الدراسي وتكليفات التدريس وتخصيصات المنهج المنشور. يتم فحصها بعد تفعيل الوصول.')}</p></>}
  </div></section>
}

export default function LearningPage({ section = 'plans' }) {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t } = useLanguageMode()
  const institution = currentWorkspace.institution
  const decision = institution.access?.capabilities?.curriculum
  if (!['teacher', 'institution_admin', 'platform_admin'].includes(currentRole) || institution.workspace_mode === 'managed_exam' || decision?.allowed !== true) return <LearningAccessNotice role={currentRole} mode={institution.workspace_mode} decision={decision} t={t} />
  return <LearningWorkspace key={`${institution.id}:${currentRole}:${section}`} section={section} institution={institution.id} />
}

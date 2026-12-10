import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { staffApiFetch } from '../../services/api.js'
import { InstitutionSetup } from '../../components/staff/InstitutionSetup.jsx'
import './institution-core.css'
import { PlanDetails } from '../../components/staff/InstitutionAccess.jsx'

const root = 'institution-core/'
export const coreScreens = {
  sessions: ['Academic sessions', 'الجلسات الأكاديمية', 'Give each academic year or programme a clear home.', 'نظّم كل عام أو برنامج أكاديمي في جلسة واضحة.'],
  periods: ['Terms & periods', 'الفترات والفصول الدراسية', 'Organise the teaching periods within each session.', 'نظّم فترات التدريس داخل كل جلسة.'],
  classes: ['Classes & cohorts', 'الفصول والمجموعات', 'Flexible groups for your school, programme or learning community.', 'مجموعات مرنة لمدرستك أو برنامجك أو مجتمع التعلم.'],
  staff: ['Teachers & staff', 'المعلمون والموظفون', 'Create teacher accounts directly, connect existing staff accounts, and assign responsibilities.', 'أنشئ حسابات المعلمين مباشرة، واربط حسابات الموظفين الحالية، وحدد المسؤوليات.'],
  assignments: ['Teacher assignments', 'تكليفات المعلمين', 'Connect a teacher, subject and class for an academic session.', 'اربط المعلم بالمادة والفصل خلال جلسة أكاديمية.'],
  enrolments: ['Learner enrolment & history', 'تسجيل المتعلمين وسجلهم', 'Record each placement without overwriting the learner’s past.', 'سجّل كل انتقال مع الحفاظ على تاريخ المتعلم.'],
  settings: ['Institution settings', 'إعدادات المؤسسة', 'A clear starting point for your institution’s academic setup.', 'نقطة انطلاق واضحة للإعداد الأكاديمي لمؤسستك.'],
}
const paths = { sessions: 'academic', periods: 'academic-periods', classes: 'classes', subjects: 'subjects', staff: 'staff', assignments: 'teacher-assignments', enrolments: 'enrolments' }
const createCopy = { sessions: ['Create session', 'إنشاء جلسة'], periods: ['Add period', 'إضافة فترة'], classes: ['Create class', 'إنشاء فصل'], staff: ['Connect existing staff account', 'ربط حساب موظف حالي'], assignments: ['Assign teacher', 'تكليف معلم'], enrolments: ['Enrol student', 'تسجيل طالب'] }
const emptyCopy = { sessions: ['No academic sessions yet', 'لا توجد جلسات أكاديمية بعد'], periods: ['No periods yet', 'لا توجد فترات بعد'], classes: ['No classes yet', 'لا توجد فصول بعد'], staff: ['Build your teaching team', 'كوّن فريق التدريس'], assignments: ['Connect your teaching team', 'اربط فريق التدريس'], enrolments: ['Start a learner’s academic history', 'ابدأ السجل الأكاديمي للمتعلم'] }
const emptyGuidance = {
  sessions: { copy: ['Create the academic calendar that periods and enrolments belong to.', 'أنشئ التقويم الأكاديمي الذي ترتبط به الفترات والتسجيلات.'], result: ['A consistent calendar for your institution’s academic history.', 'تقويم موحّد للسجل الأكاديمي لمؤسستك.'], links: [] },
  periods: { copy: ['Divide a session into terms, semesters or other teaching periods.', 'قسّم الجلسة إلى فصول أو فترات تدريس تناسب مؤسستك.'], result: ['Keep each teaching period within its parent session.', 'حافظ على ارتباط كل فترة تدريس بجلستها.'], links: [['academic', 'Academic sessions', 'الجلسات الأكاديمية']] },
  classes: { copy: ['Organise learners into teaching groups and connect subjects and staff.', 'نظّم المتعلمين في مجموعات تدريس واربط المواد والموظفين.'], result: ['Use each class across enrolments and teaching assignments.', 'استخدم الفصل في التسجيلات وتكليفات التدريس.'], links: [['subjects', 'Subjects', 'المواد'], ['staff', 'Staff', 'الموظفون']] },
  assignments: { copy: ['Connect staff to the classes and subjects they teach for a session.', 'اربط الموظفين بالفصول والمواد التي يدرّسونها خلال جلسة.'], result: ['Make teaching responsibilities clear without changing access roles.', 'وضّح مسؤوليات التدريس دون تغيير أدوار الوصول.'], links: [['staff', 'Staff', 'الموظفون'], ['classes', 'Classes / cohorts', 'الفصول والمجموعات'], ['subjects', 'Subjects', 'المواد'], ['academic', 'Academic sessions', 'الجلسات الأكاديمية']] },
  enrolments: { copy: ['Place learners into classes for a session while preserving their academic history.', 'سجّل المتعلمين في فصول جلسة محددة مع الحفاظ على تاريخهم الأكاديمي.'], result: ['Record future placements without overwriting earlier ones.', 'سجّل الانتقالات المستقبلية دون استبدال السجلات السابقة.'], links: [['students', 'Students', 'الطلاب'], ['classes', 'Classes / cohorts', 'الفصول والمجموعات'], ['academic', 'Academic sessions', 'الجلسات الأكاديمية']] },
}
const lifecycleGuidance = {
  sessions: ['Sessions are retained to preserve academic history. Close a finished session instead of deleting it.', 'يُحتفظ بالجلسات لحماية السجل الأكاديمي. أغلق الجلسة المنتهية بدلًا من حذفها.'],
  periods: ['Periods are retained with their session and linked records; update them only while the server allows it.', 'يُحتفظ بالفترات مع جلستها وسجلاتها المرتبطة؛ حدّثها فقط عندما يسمح النظام بذلك.'],
  classes: ['Classes with learners, assignments, schedules, attendance or assessments cannot be deleted. Deactivate them instead.', 'لا يمكن حذف الفصول المرتبطة بمتعلمين أو تكليفات أو جداول أو حضور أو تقييمات. أوقف تفعيلها بدلًا من ذلك.'],
  staff: ['Staff membership history is retained. Turn off Active to deactivate workspace access.', 'يُحتفظ بسجل عضوية الموظفين. أوقف خيار «نشط» لتعطيل الوصول إلى مساحة العمل.'],
  assignments: ['Assignments are retained for teaching and attendance context. Turn off Active when a responsibility ends.', 'يُحتفظ بالتكليفات لسياق التدريس والحضور. أوقف خيار «نشط» عند انتهاء المسؤولية.'],
  enrolments: ['Enrolments are academic history. Use the status to record completion, transfer, graduation or withdrawal.', 'التسجيلات جزء من السجل الأكاديمي. استخدم الحالة لتسجيل الإكمال أو النقل أو التخرج أو الانسحاب.'],
}

export function AcademicEmptyState({ type, canManage, busy, onNew, onNewTeacher, t = text => text }) {
  const guide = emptyGuidance[type]
  return <section className="ic-empty academic-empty-state"><span className="workspace-empty-mark" aria-hidden="true">{type === 'classes' ? '▦' : type === 'staff' ? '◎' : '↗'}</span><div className="academic-empty-copy"><h2>{t(...emptyCopy[type])}</h2><p>{guide ? t(...guide.copy) : t(...coreScreens[type].slice(2))}</p>{guide && <small>{t(...guide.result)}</small>}
    {canManage && !!guide?.links.length && <nav className="academic-empty-related" aria-label={t('Related setup', 'إعدادات مرتبطة')}><span>{t('Related setup', 'إعدادات مرتبطة')}</span>{guide.links.map(([path, en, ar]) => <Link className="workspace-action" key={path} to={`/app/${path}`}>{t(en, ar)}</Link>)}</nav>}
    </div>{canManage ? <button disabled={busy} onClick={type === 'staff' ? onNewTeacher : onNew}>{t(...(type === 'staff' ? ['Add Teacher', 'إضافة معلم'] : createCopy[type]))}</button> : <p>{t('Your institution administrator can configure these records.', 'يمكن لمدير مؤسستك إعداد هذه السجلات.')}</p>}</section>
}
const statusCopy = {
  active: ['Active', 'نشط'], inactive: ['Inactive', 'غير نشط'], planned: ['Planned', 'مخطط'], closed: ['Closed', 'مغلق'],
  completed: ['Completed', 'مكتمل'], transferred: ['Transferred', 'منتقل'], graduated: ['Graduated', 'متخرج'], withdrawn: ['Withdrawn', 'منسحب'],
  teacher: ['Teacher', 'معلم'], examiner: ['Examiner', 'ممتحن'], institution_admin: ['Institution administrator', 'مدير المؤسسة'], platform_admin: ['Platform administrator', 'مدير المنصة'],
}

export function coreError(error, fallback = 'Unable to save. Check the fields and try again.') {
  const details = error?.data
  if (typeof details === 'string') return details
  if (Array.isArray(details)) return details.join(' ')
  if (details && typeof details === 'object') return Object.entries(details).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(' ') : value}`).join(' · ')
  return error?.message || fallback
}

export async function loadCoreScreen(type, institutionId, request = staffApiFetch, signal, includeContext = false) {
  const read = async path => {
    const data = await request(`${path}${path.includes('?') ? '&' : '?'}institution=${institutionId}`, { signal })
    const rows = Array.isArray(data) ? data : data.results
    if (rows) {
      if (!Array.isArray(rows) || rows.some(row => String(row.institution) !== String(institutionId))) throw new Error('Workspace context changed.')
      return rows
    }
    if (String(data.institution ?? data.id) !== String(institutionId)) throw new Error('Workspace context changed.')
    return data
  }
  if (type === 'settings') {
    const [setup, profile] = await Promise.all([read(`${root}setup/`), read(`institutions/${institutionId}/`)])
    return { setup, profile, rows: [] }
  }
  const keys = type === 'periods' ? ['sessions'] : ['assignments', 'enrolments'].includes(type) ? ['sessions', 'periods', 'classes'] : type === 'staff' ? ['sessions', 'classes'] : []
  const [rows, ...refs] = await Promise.all([
    read(`${root}${type}/`),
    ...keys.map(key => read(`${root}${key}/`)),
    ...(['assignments', 'enrolments', 'staff'].includes(type) ? [read(`${root}setup/options_data/`)] : []),
  ])
  const optionsIndex = keys.length
  let academicContext
  if (includeContext && ['classes', 'staff'].includes(type)) {
    try {
      const [setup, enrolments, assignments] = await Promise.all([read(`${root}setup/`), read(`${root}enrolments/`), read(`${root}assignments/`)])
      academicContext = { setup, enrolments, assignments }
    } catch { academicContext = { unavailable: true } }
  }
  return {
    rows,
    references: Object.fromEntries(keys.map((key, index) => [key, refs[index]])),
    options: refs[optionsIndex] || {},
    academicContext,
  }
}

export function corePayload(type, fields, editing = false) {
  const payload = { ...fields }
  for (const key of ['session', 'period', 'candidate', 'group', 'subject', 'teacher', 'position', 'assignment_session', 'assignment_group', 'assignment_subject']) if (key in payload) payload[key] = payload[key] === '' ? null : Number(payload[key])
  if ('end_date' in payload && payload.end_date === '') payload.end_date = null
  if (editing && type === 'staff') delete payload.email
  return payload
}

function defaults(type) {
  return {
    sessions: { name: '', start_date: '', end_date: '', status: 'planned' },
    periods: { session: '', name: '', position: 1, start_date: '', end_date: '' },
    classes: { name: '', code: '', group_type: '', is_active: true },
    staff: { email: '', role: 'teacher', job_title: '', department: '', is_active: true },
    teacher: { full_name: '', email: '', initial_password: '', job_title: '', department: '', assignment_session: '', assignment_group: '', assignment_subject: '' },
    assignments: { teacher: '', subject: '', group: '', session: '', period: '', is_active: true },
    enrolments: { candidate: '', group: '', session: '', period: '', start_date: '', end_date: '', status: 'active' },
    settings: { name: '', email: '', phone: '', address: '', timezone: '' },
  }[type]
}

function StaffAccountDetails({ staff, editing = false, t }) {
  const state = active => active === true ? t('Active', 'نشط') : active === false ? t('Inactive', 'غير نشط') : t('Unavailable', 'غير متاح')
  return <div className="ic-lifecycle-guidance">
    {editing ? <label>{t('Login email (read-only)', 'بريد الدخول (للقراءة فقط)')}<input type="email" value={staff?.user_email || ''} readOnly autoComplete="off" dir="ltr" /></label>
      : <p>{t('Login email', 'بريد الدخول')}: <bdi>{staff?.user_email || t('Unavailable', 'غير متاح')}</bdi></p>}
    <p>{t('Account status', 'حالة الحساب')}: {state(staff?.user_active)}</p>
    <p>{t('Membership status', 'حالة العضوية')}: {state(staff?.is_active)}</p>
  </div>
}

export function CoreForm({ type, fields, setFields, data = {}, editing, staffAccount, teacherProvisioning = false, busy, error, onSubmit, onCancel, t = text => text }) {
  const refs = data.references || {}
  const options = data.options || {}
  const select = (key, en, ar, rows, getName = row => row.name, optional = false) => <label key={key}>{t(en, ar)}<select required={!optional} value={fields[key] ?? ''} onChange={event => setFields({ ...fields, [key]: event.target.value, ...(key === 'session' ? { period: '' } : {}) })}><option value="">{optional ? t('Whole session', 'الجلسة كاملة') : t('Choose…', 'اختر…')}</option>{rows.map(row => <option value={row.id} key={row.id}>{getName(row)}</option>)}</select></label>
  const input = (key, en, ar, inputType = 'text', required = true, maxLength = 100) => <label key={key}>{t(en, ar)}<input type={inputType} required={required} maxLength={maxLength} autoComplete={inputType === 'password' ? 'new-password' : undefined} value={fields[key] ?? ''} dir={inputType === 'date' ? undefined : 'auto'} onChange={event => setFields({ ...fields, [key]: event.target.value })} /></label>
  const status = values => select('status', 'Status', 'الحالة', values.map(id => ({ id, name: t(...statusCopy[id]) })))
  const relationshipLocked = !!editing && ['enrolments', 'assignments'].includes(type)
  return <form className="ic-form" onSubmit={onSubmit}>
    {error && <div className="ic-error" role="alert">{error}</div>}
    {type === 'staff' && editing && !teacherProvisioning && <>
      <StaffAccountDetails staff={staffAccount} editing t={t} />
      <p>{t('The Active checkbox controls this institution membership. Turning it off preserves the account and history and removes access through this membership.', 'يتحكم خيار نشط في عضوية هذه المؤسسة. إيقافه يحفظ الحساب والسجل ويوقف الوصول من خلال هذه العضوية.')}</p>
    </>}
    <fieldset disabled={busy}><legend>{teacherProvisioning ? t('Create teacher account', 'إنشاء حساب معلم') : editing ? t('Update record', 'تحديث السجل') : t('Create record', 'إنشاء سجل')}</legend><div className="ic-fields">
      {type === 'sessions' && <>{input('name', 'Session name', 'اسم الجلسة')}{input('start_date', 'Start date', 'تاريخ البداية', 'date')}{input('end_date', 'End date', 'تاريخ النهاية', 'date')}{status(['planned', 'active', 'closed'])}</>}
      {type === 'periods' && <>{!editing && select('session', 'Academic session', 'الجلسة الأكاديمية', refs.sessions || [])}{input('name', 'Period name', 'اسم الفترة')}{input('position', 'Order', 'الترتيب', 'number')}{input('start_date', 'Start date', 'تاريخ البداية', 'date')}{input('end_date', 'End date', 'تاريخ النهاية', 'date')}</>}
      {type === 'classes' && <>{input('name', 'Class / cohort name', 'اسم الفصل أو المجموعة')}{input('code', 'Group code', 'رمز المجموعة', 'text', true, 64)}{input('group_type', 'Group type (optional)', 'نوع المجموعة (اختياري)', 'text', false, 64)}</>}
      {teacherProvisioning && <>{input('full_name', 'Teacher full name', 'الاسم الكامل للمعلم', 'text', true, 301)}{input('email', 'Teacher email address', 'البريد الإلكتروني للمعلم', 'email', true, 254)}{input('initial_password', 'Initial password (optional)', 'كلمة المرور الأولية (اختياري)', 'password', false, 128)}{input('job_title', 'Job title (optional)', 'المسمى الوظيفي (اختياري)', 'text', false)}{input('department', 'Department (optional)', 'القسم (اختياري)', 'text', false)}</>}
      {type === 'staff' && !teacherProvisioning && <>{!editing && input('email', 'Existing account email', 'بريد الحساب الحالي', 'email')}{select('role', 'Access role', 'دور الوصول', ['teacher', 'examiner'].map(id => ({ id, name: t(...statusCopy[id]) })))}{input('job_title', 'Job title (optional)', 'المسمى الوظيفي (اختياري)', 'text', false)}{input('department', 'Department (optional)', 'القسم (اختياري)', 'text', false)}</>}
      {teacherProvisioning && <fieldset className="ic-fields__group"><legend>{t('Initial teaching assignment (optional)', 'التكليف التدريسي الأولي (اختياري)')}</legend>{select('assignment_session', 'Academic session', 'الجلسة الأكاديمية', (refs.sessions || []).filter(row => row.status !== 'closed'), row => row.name, true)}{select('assignment_group', 'Class / cohort', 'الفصل أو المجموعة', (refs.classes || []).filter(row => row.is_active), row => row.name, true)}{select('assignment_subject', 'Subject', 'المادة', options.subjects || [], row => row.name, true)}</fieldset>}
      {['assignments', 'enrolments'].includes(type) && !relationshipLocked && <>
        {select('session', 'Academic session', 'الجلسة الأكاديمية', refs.sessions || [])}
        {select('period', 'Academic period (optional)', 'الفترة الأكاديمية (اختياري)', (refs.periods || []).filter(row => String(row.session) === String(fields.session)), row => row.name, true)}
        {select('group', 'Class / cohort', 'الفصل أو المجموعة', refs.classes || [])}
        {type === 'assignments' ? <>{select('teacher', 'Teacher', 'المعلم', options.teachers || [], row => row.user__email)}{select('subject', 'Subject', 'المادة', options.subjects || [])}</> : select('candidate', 'Learner', 'المتعلم', options.candidates || [], row => `${row.candidate_id} · ${row.first_name} ${row.last_name}`)}
      </>}
      {type === 'enrolments' && <>{!editing && input('start_date', 'Placement start date', 'تاريخ بدء التسجيل', 'date')}{input('end_date', 'Placement end date', 'تاريخ انتهاء التسجيل', 'date', false)}{status(['active', 'completed', 'transferred', 'graduated', 'withdrawn'])}</>}
      {['classes', 'staff', 'assignments'].includes(type) && !teacherProvisioning && <label className="ic-checkbox"><input type="checkbox" checked={fields.is_active} onChange={event => setFields({ ...fields, is_active: event.target.checked })} />{t('Active', 'نشط')}</label>}
      {type === 'settings' && <>{input('name', 'Institution name', 'اسم المؤسسة', 'text', true, 200)}{input('email', 'Contact email', 'بريد التواصل', 'email', false)}{input('phone', 'Phone', 'الهاتف', 'tel', false, 32)}{input('address', 'Address', 'العنوان', 'text', false, 500)}{input('timezone', 'Timezone', 'المنطقة الزمنية', 'text', true, 64)}</>}
    </div></fieldset>
    {relationshipLocked && <p>{t('Historical relationships stay fixed. Close this record and create another placement or assignment when they change.', 'تبقى العلاقات التاريخية ثابتة. أغلق السجل وأنشئ تسجيلًا أو تكليفًا جديدًا عند تغييرها.')}</p>}
    {type === 'staff' && !teacherProvisioning && <p>{t('Connect an existing Madaar account. Job titles describe duties and do not grant administrator access.', 'اربط حساب مدار حاليًا. تصف المسميات الوظيفية المهام ولا تمنح صلاحيات الإدارة.')}</p>}
    {teacherProvisioning && <p>{t('The account and teacher membership are active immediately. If no password is supplied, Madaar generates one. Credentials are shown once after creation; share them securely with the teacher.', 'يُفعّل الحساب وعضوية المعلم فورًا. إذا لم تُدخل كلمة مرور، ينشئ مدار كلمة مرور آمنة. ستظهر بيانات الدخول مرة واحدة بعد الإنشاء؛ شاركها بأمان مع المعلم.')}</p>}
    <div className="ic-actions"><button type="submit" disabled={busy}>{busy ? t('Saving…', 'جار الحفظ…') : t('Save changes', 'حفظ التغييرات')}</button><button type="button" className="ic-secondary" onClick={onCancel} disabled={busy}>{t('Cancel', 'إلغاء')}</button></div>
  </form>
}

export function CoreScreen({ type, data, loading, error, canManage, editing, credentials, fields, setFields, busy, formError, onNew, onNewTeacher, onEdit, onCurrent, onDelete, onResetPassword, onDismissCredentials, onSubmit, onCancel, retry, query = '', onQuery, t = text => text }) {
  if (type === 'staff' && !canManage) return <div className="ic-empty" role="status">{t('Staff account details require administrator access.', 'تتطلب تفاصيل حسابات الموظفين صلاحية المسؤول.')}</div>
  const title = coreScreens[type]
  const allRows = data?.rows || []
  const rows = allRows.filter(row => Object.values(row).some(value => value != null && String(value).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())))
  return <div className="institution-core">
    <header className="ic-heading"><div><p className="ic-kicker">{t('Your institution', 'مؤسستك')}</p><h1>{t(title[0], title[1])}</h1><p>{t(title[2], title[3])}</p></div>{canManage && !loading && !error && editing === null && <div className="ic-actions">{type === 'staff' ? <><button disabled={busy} onClick={onNewTeacher}>{t('Add Teacher', 'إضافة معلم')}</button><button className="ic-secondary" disabled={busy} onClick={onNew}>{t(...createCopy[type])}</button></> : <button disabled={busy} onClick={onNew}>{type === 'settings' ? t('Edit profile', 'تعديل الملف') : t(...createCopy[type])}</button>}</div>}</header>
    <nav className="ic-breadcrumbs" aria-label={t('Academic setup', '\u0627\u0644\u0625\u0639\u062f\u0627\u062f \u0627\u0644\u0623\u0643\u0627\u062f\u064a\u0645\u064a')}><Link to="/app">{t('Institution', '\u0627\u0644\u0645\u0624\u0633\u0633\u0629')}</Link><span aria-hidden="true">/</span>{canManage && type !== 'settings' && <><Link to="/app/settings">{t('Setup overview', '\u0646\u0638\u0631\u0629 \u0639\u0644\u0649 \u0627\u0644\u0625\u0639\u062f\u0627\u062f')}</Link><span aria-hidden="true">/</span></>}<span aria-current="page">{t(title[0], title[1])}</span></nav>
    {loading ? <div className="ic-empty" role="status">{t('Loading institution records…', 'جار تحميل سجلات المؤسسة…')}</div> : error ? <div className="ic-error" role="alert"><p>{t('We could not load these records.', 'تعذر تحميل هذه السجلات.')}</p><button onClick={retry}>{t('Try again', 'إعادة المحاولة')}</button></div> : <>
      {editing !== null && canManage && <CoreForm {...{ type: editing === 'teacher' ? 'staff' : type, data, fields, setFields, busy, error: formError, onSubmit, onCancel, t }} staffAccount={data?.rows?.find(row => row.id === editing)} editing={editing !== 'new' && editing !== 'teacher'} teacherProvisioning={editing === 'teacher'} />}
      {credentials && <section className="ic-lifecycle-guidance" aria-label={t('Teacher login credentials', 'بيانات دخول المعلم')}><h2>{t(credentials.kind === 'initial' ? 'Teacher account created' : 'Teacher password updated', credentials.kind === 'initial' ? 'تم إنشاء حساب المعلم' : 'تم تحديث كلمة مرور المعلم')}</h2><p>{t('Share these credentials securely with the teacher. This password is shown only once and cannot be retrieved later.', 'شارك بيانات الدخول هذه بأمان مع المعلم. ستظهر كلمة المرور مرة واحدة فقط ولا يمكن استرجاعها لاحقًا.')}</p><dl><div><dt>{t('Login email', 'بريد تسجيل الدخول')}</dt><dd><bdi>{credentials.email}</bdi></dd></div><div><dt>{t(credentials.kind === 'initial' ? 'Initial password' : 'Temporary password', credentials.kind === 'initial' ? 'كلمة المرور الأولية' : 'كلمة المرور المؤقتة')}</dt><dd><code dir="ltr">{credentials.password}</code></dd></div></dl>{credentials.password_generated && <p>{t('Madaar generated this secure initial password.', 'أنشأ مدار كلمة المرور الأولية الآمنة.')}</p>}<button className="ic-secondary" onClick={onDismissCredentials}>{t('Hide credentials', 'إخفاء بيانات الدخول')}</button></section>}
      {formError && editing === null && <p className="ic-error" role="alert">{formError}</p>}
      {lifecycleGuidance[type] && <p className="ic-lifecycle-guidance">{t(...lifecycleGuidance[type])}</p>}
      {type !== 'settings' && allRows.length > 0 && <label className="ic-search">{t('Find a record', 'البحث عن سجل')}<input type="search" value={query} onChange={event => onQuery?.(event.target.value)} placeholder={t('Name, code, session or status', 'الاسم أو الرمز أو الجلسة أو الحالة')} /></label>}
      {allRows.length > 0 && rows.length === 0 && <p role="status">{t('No matching records. Try another name or code.', 'لا توجد سجلات مطابقة. جرّب اسمًا أو رمزًا آخر.')}</p>}
        {data?.profile?.access && <PlanDetails access={data.profile.access} institutionId={data.profile.id} canManage={canManage} t={t} />}
        {data?.setup && <InstitutionSetup data={data.setup} t={t} />}
      {data?.profile && <section className="ic-profile"><h2>{data.profile.name}</h2><p>{data.profile.email || t('Add contact details for your institution.', 'أضف بيانات التواصل لمؤسستك.')}</p><p><bdi>{data.profile.timezone}</bdi></p><p>{data.profile.address}</p></section>}
      {type !== 'settings' && allRows.length === 0 && <AcademicEmptyState {...{ type, canManage, busy, onNew, onNewTeacher, t }} />}
      <div className="ic-records">{rows.map(row => {
        const status = row.status || (row.is_active === false ? 'inactive' : 'active')
        const historyClosed = type === 'enrolments' && row.status !== 'active'
        const staffProtected = type === 'staff' && !['teacher', 'examiner'].includes(row.role)
        const academic = data.academicContext
        const currentSession = academic?.setup?.current_session
        const placements = academic?.enrolments?.filter(item => item.session === currentSession && item.group === row.id && item.status === 'active') || []
        const assignments = academic?.assignments?.filter(item => item.session === currentSession && item.is_active && (type === 'classes' ? item.group === row.id : item.teacher === row.id)) || []
        return <article className={`ic-record ic-record--${type}`} key={row.id}><div className="ic-record-heading">{type === 'staff' && <span className="workspace-avatar" aria-hidden="true">{(row.user_email || '').slice(0, 2).toUpperCase()}</span>}<h2><bdi>{row.name || row.candidate_name || row.teacher_email || [row.user_first_name, row.user_last_name].filter(Boolean).join(' ') || row.user_email}</bdi></h2><span className="ic-chip">{row.is_current ? t('Current', 'الحالي') : t(...(statusCopy[status] || [status, status]))}</span></div>
          {type === 'staff' && canManage && <StaffAccountDetails staff={row} t={t} />}
          {row.role && <p>{t(...(statusCopy[row.role] || [row.role, row.role]))}{row.job_title && <> · <bdi>{row.job_title}</bdi></>}{row.department && <> · <bdi>{row.department}</bdi></>}</p>}
          {row.code && <p><bdi>{row.code}</bdi>{row.group_type && <> · <bdi>{row.group_type}</bdi></>}</p>}
          {row.session_name && <p><bdi>{row.session_name}</bdi>{row.group_name && <> · <bdi>{row.group_name}</bdi></>}{row.period_name && <> · <bdi>{row.period_name}</bdi></>}</p>}
          {row.session && !row.session_name && <p>{t('Session', 'الجلسة')} #{row.session}</p>}
          {row.subject_name && <p><bdi>{row.subject_name}</bdi></p>}
          {row.start_date && <p className="ic-dates"><bdi>{row.start_date}</bdi><span> — </span><bdi>{row.end_date || t('Ongoing', 'مستمر')}</bdi></p>}
          {academic && !academic.unavailable && currentSession && <dl className="ic-academic-context">{type === 'classes' && <div><dt>{t('Students enrolled', 'الطلاب المسجلون')}</dt><dd>{new Set(placements.map(item => item.candidate)).size}</dd></div>}<div><dt>{t('Teaching assignments', 'تكليفات التدريس')}</dt><dd>{assignments.length}</dd></div>{type === 'classes' && <div><dt>{t('Subjects', 'المواد')}</dt><dd>{new Set(assignments.map(item => item.subject)).size}</dd></div>}</dl>}
          {academic?.unavailable && <small>{t('Academic context is temporarily unavailable.', 'السياق الأكاديمي غير متاح مؤقتًا.')}</small>}
          {canManage && !staffProtected && !historyClosed && <div className="ic-actions"><button disabled={busy} className="ic-secondary" onClick={() => onEdit(row)}>{type === 'enrolments' ? t('Close / update placement', 'إنهاء أو تحديث التسجيل') : t('Edit', 'تعديل')}</button>{['sessions', 'periods'].includes(type) && !row.is_current && row.status !== 'closed' && <button disabled={busy} onClick={() => onCurrent(row)}>{t('Make current', 'تعيين كحالي')}</button>}{type === 'classes' && <button disabled={busy} className="ic-secondary" onClick={() => onDelete(row)}>{t('Delete class', 'حذف الفصل')}</button>}{type === 'staff' && row.role === 'teacher' && <button disabled={busy} className="ic-secondary" onClick={() => onResetPassword(row)}>{row.is_active && row.user_active ? t('Reset password', 'إعادة تعيين كلمة المرور') : t('Reactivate and issue password', 'إعادة التفعيل وإصدار كلمة مرور')}</button>}</div>}
          {historyClosed && <p className="ic-lifecycle-guidance">{t('This placement is part of learner history and cannot be changed here.', 'هذا التسجيل جزء من سجل المتعلم ولا يمكن تغييره من هنا.')}</p>}
        </article>
      })}</div>
    </>}
  </div>
}

export default function InstitutionCorePage({ type }) {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t, direction } = useLanguageMode()
  return <div dir={direction}><CoreController key={`${currentWorkspace.institution.id}:${type}:${currentRole}`} {...{ type, t }} institutionId={currentWorkspace.institution.id} canManage={['platform_admin', 'institution_admin'].includes(currentRole)} /></div>
}

function CoreController({ type, institutionId, canManage, t }) {
  const [state, setState] = useState({ loading: true })
  const [version, setVersion] = useState(0)
  const [editing, setEditing] = useState(null)
  const [fields, setFields] = useState(defaults(type))
  const [credentials, setCredentials] = useState(null)
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState('')
  const [query, setQuery] = useState('')
  const mounted = useRef(true)
  const pending = useRef(false)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false
    setState({ loading: true })
    loadCoreScreen(type, institutionId, staffApiFetch, controller.signal, canManage).then(data => { if (!cancelled) setState({ data, loading: false }) }).catch(error => { if (!cancelled) setState({ error, loading: false }) })
    return () => { cancelled = true; controller.abort() }
  }, [type, institutionId, version])
  const reload = () => { setEditing(null); setFormError(''); setVersion(value => value + 1) }
  const edit = row => { setFields(Object.fromEntries(Object.keys(defaults(type)).map(key => [key, row[key] ?? defaults(type)[key]]))); setEditing(row.id); setFormError('') }
  const mutation = async (path, options) => {
    if (pending.current || !canManage) return
    pending.current = true; setBusy(true); setFormError('')
    try { const result = await staffApiFetch(path, options); if (mounted.current) reload(); return result }
    catch (error) { if (mounted.current) setFormError(error.data?.code === 'group_has_academic_history'
      ? t('This class is linked to learners or academic records and cannot be deleted. Deactivate it instead.', 'هذا الفصل مرتبط بمتعلمين أو بسجلات أكاديمية ولا يمكن حذفه. أوقف تفعيله بدلًا من ذلك.')
      : coreError(error, t('Unable to save. Check the fields and try again.', 'تعذر الحفظ. راجع الحقول وحاول مجددًا.'))); return null }
    finally { pending.current = false; if (mounted.current) setBusy(false) }
  }
  const deleteClass = row => {
    if (type !== 'classes' || !window.confirm(t(
      `Delete ${row.name}? Classes with learners or academic history cannot be deleted; deactivate them instead.`,
      `هل تريد حذف ${row.name}؟ لا يمكن حذف الفصول المرتبطة بمتعلمين أو بسجل أكاديمي؛ أوقف تفعيلها بدلًا من ذلك.`,
    ))) return
    return mutation(`groups/${row.id}/?institution=${institutionId}`, { method: 'DELETE' })
  }
  const submit = async event => {
    event.preventDefault()
    if (editing === 'teacher') {
      const result = await mutation(`${root}staff/teachers/?institution=${institutionId}`, { method: 'POST', body: corePayload('teacher', fields) })
      if (result?.initial_password && result?.user?.email) setCredentials({ kind: 'initial', email: result.user.email, password: result.initial_password, password_generated: result.password_generated })
      return
    }
    const path = type === 'settings' ? `institutions/${institutionId}/` : `${root}${type}/${editing === 'new' ? '' : `${editing}/`}`
    await mutation(path, { method: editing === 'new' ? 'POST' : 'PATCH', body: corePayload(type, fields, editing !== 'new') })
  }
  const resetPassword = async row => {
    const reactivating = !row.is_active || !row.user_active
    const prompt = reactivating
      ? t(`Issue a new password and reactivate ${row.user_email}'s teacher access?`, `هل تريد إصدار كلمة مرور جديدة وإعادة تفعيل وصول المعلم ${row.user_email}؟`)
      : t(`Issue a new temporary password for ${row.user_email}? The current password will stop working.`, `هل تريد إصدار كلمة مرور مؤقتة جديدة لـ ${row.user_email}؟ ستتوقف كلمة المرور الحالية عن العمل.`)
    if (!window.confirm(prompt)) return
    const result = await mutation(`${root}staff/${row.id}/reset-password/?institution=${institutionId}`, {
      method: 'POST',
      body: reactivating ? { reactivate: true } : {},
    })
    if (result?.temporary_password && result?.email) setCredentials({ kind: 'reset', email: result.email, password: result.temporary_password })
  }
  return <CoreScreen {...state} {...{ type, canManage, editing, credentials, fields, setFields, busy, formError, query, t }} onQuery={setQuery} retry={reload}
    onNew={() => { setCredentials(null); setEditing(type === 'settings' ? institutionId : 'new'); setFields(type === 'settings' ? Object.fromEntries(Object.keys(defaults(type)).map(key => [key, state.data.profile[key] || ''])) : defaults(type)); setFormError('') }}
    onNewTeacher={() => { setCredentials(null); setEditing('teacher'); setFields(defaults('teacher')); setFormError('') }}
    onEdit={edit} onCurrent={row => mutation(`${root}${type}/${row.id}/set-current/`, { method: 'POST', body: {} })} onDelete={deleteClass}
    onResetPassword={resetPassword} onDismissCredentials={() => setCredentials(null)} onSubmit={submit} onCancel={() => { setEditing(null); setFormError('') }} />
}

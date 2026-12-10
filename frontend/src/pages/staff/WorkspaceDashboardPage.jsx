import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { staffApiFetch } from '../../services/api.js'
import Button from '../../components/common/Button.jsx'
import Icon from '../../components/common/Icon.jsx'
import { canAccessWorkspaceCapability, canPrepareWorkspace } from '../../utils/staffCapabilities.js'
import { InstitutionSetup, useInstitutionContext } from '../../components/staff/InstitutionSetup.jsx'
import './workspace-dashboard.css'

const statuses = {
  draft: ['Draft', 'مسودة'], review: ['In review', 'قيد المراجعة'],
  approved: ['Approved', 'معتمد'], scheduled: ['Scheduled', 'مجدول'],
  archived: ['Archived', 'مؤرشف'], provisional: ['Provisional', 'أولية'],
  published: ['Published', 'منشورة'], withheld: ['Withheld', 'محجوبة'],
}

function useDashboardSection(workspaceId, role, section) {
  const [state, setState] = useState(null)
  const [retryKey, setRetryKey] = useState(0)
  const key = `${workspaceId}:${role}`
  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false
    setState({ key, loading: true })
    staffApiFetch(`institution/dashboard/${section ? `?section=${section}` : ''}`, { signal: controller.signal })
      .then(data => {
        const returnedId = data.institution?.id ?? data.institution_id
        if (returnedId !== workspaceId) throw new Error('Workspace context changed.')
        if (!cancelled) setState({ key, data, loading: false })
      })
      .catch(error => { if (!cancelled) setState({ key, error, loading: false }) })
    return () => { cancelled = true; controller.abort() }
  }, [workspaceId, role, section, retryKey, key])
  // A selection/role change hides old values before effects run, including retries.
  const visible = state?.key === key ? state : { loading: true }
  return { ...visible, retry: () => { setState({ key, loading: true }); setRetryKey(value => value + 1) } }
}

export function WorkspaceDashboardView({ currentWorkspace, currentRole, t, languageMode, summary, assessments, results, institutionContext = {}, now = new Date() }) {
  const locale = languageMode === 'arabic' ? 'ar' : 'en'
  const number = value => new Intl.NumberFormat(locale).format(value)
  const date = value => value ? new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium', timeStyle: 'short', timeZone: summary.data?.institution?.timezone || assessments.data?.timezone || results.data?.timezone || 'UTC',
  }).format(new Date(value)) : t('Not scheduled', 'لم يحدد الموعد')
  const badge = status => <span className={`wd-badge wd-badge--${status}`}>{t(...(statuses[status] || [status, status]))}</span>
  const retry = (state, message) => <div className="wd-error" role="alert"><p>{message}</p><Button variant="outline" size="small" onClick={state.retry}>{t('Try again', 'إعادة المحاولة')}</Button></div>
  const skeleton = () => <div className="wd-skeleton" role="status" aria-label={t('Loading workspace', 'جار تحميل مساحة العمل')}><span /><span /><span /></div>
  const empty = (heading, copy) => <div className="wd-empty"><span className="wd-icon"><Icon name="clipboard" /></span><h3>{heading}</h3><p>{copy}</p></div>
  const counts = summary.data?.counts
  const isNew = counts && ['active_candidates', 'questions', 'assessments', 'results'].every(key => counts[key] === 0)
  const mode = currentWorkspace.institution.workspace_mode
  const can = capability => canAccessWorkspaceCapability(currentRole, capability, mode)
  const prepare = canPrepareWorkspace(currentRole, mode)
  const actions = [
    ...(can('memberships') ? [['/app/staff', 'Add staff member', '\u0625\u0636\u0627\u0641\u0629 \u0645\u0648\u0638\u0641', 'staff'], ['/app/classes', 'Create class', '\u0625\u0646\u0634\u0627\u0621 \u0641\u0635\u0644', 'layers']] : []),
    ...(can('assessments') && prepare ? [['/app/exams/new', 'Create assessment', 'إنشاء اختبار', 'clipboard']] : []),
    ...(can('questions') && prepare ? [['/app/questions', 'Question bank', 'بنك الأسئلة', 'book']] : []),
    ...(can('candidates') ? [['/app/students', 'Add student', 'إضافة طالب', 'users']] : []),
    ...(can('reports') ? [['/app/reports', 'View reports', 'عرض التقارير', 'chart']] : []),
  ]
  const hour = now.getHours()
  const greeting = hour < 12 ? ['Good morning', 'صباح الخير'] : hour < 17 ? ['Good afternoon', 'طاب يومك'] : ['Good evening', 'مساء الخير']
  const metrics = [
    ['active_subjects', 'Subjects', '\u0627\u0644\u0645\u0648\u0627\u062f', 'Active learning areas', '\u0645\u062c\u0627\u0644\u0627\u062a \u0627\u0644\u062a\u0639\u0644\u0645 \u0627\u0644\u0646\u0634\u0637\u0629', 'book'],
    ['active_candidates', 'Students', 'الطلاب', 'Active students', 'الطلاب النشطون', 'users'],
    ['active_groups', 'Classes', 'الفصول', 'Active classes and cohorts', 'الفصول والمجموعات النشطة', 'layers'],
    ...(can('memberships') ? [['active_members', 'Staff & members', 'الموظفون والأعضاء', 'Active workspace memberships', 'عضويات المؤسسة النشطة', 'staff']] : []),
    ['assessments', 'Assessments', 'الاختبارات', 'Across all statuses', 'في جميع الحالات', 'clipboard'],
    ['results', 'Results', 'النتائج', 'Marked result records', 'سجلات النتائج المصححة', 'chart'],
  ]
  const statusCounts = Object.entries(summary.data?.assessment_status_counts || {})
  const statusTotal = statusCounts.reduce((total, [, count]) => total + count, 0)
  function assessmentList(rows, recent = false) {
    return <ul className={`wd-list${recent ? ' wd-list--recent' : ''}`}>{rows.map(row => <li key={row.id} className="wd-assessment">
      <div className="wd-row-heading"><h3><bdi>{row.title}</bdi></h3>{badge(row.status)}</div>
      <p className="wd-assessment-context"><Icon name="book" size={16} /><bdi>{row.subject}</bdi>{row.group && <><span aria-hidden="true">·</span><bdi>{row.group}</bdi></>}</p>
      {recent ? <p className="wd-recent-context">{row.start_at ? date(row.start_at) : t('Not scheduled', 'لم يحدد الموعد')}<span aria-hidden="true"> · </span>{number(row.duration_minutes)} {t('minutes', 'دقيقة')}</p> : <dl className="wd-dates"><div><dt>{t('Starts', 'البداية')}</dt><dd>{date(row.start_at)}</dd></div>
        <div><dt>{t('Ends', 'النهاية')}</dt><dd>{date(row.end_at)}</dd></div>
        <div><dt>{t('Duration', 'المدة')}</dt><dd>{number(row.duration_minutes)} {t('minutes', 'دقيقة')}</dd></div></dl>}
      {can('assessments') && <Link className="wd-text-link" to={`/app/exams/${row.id}`} aria-label={`${t('View assessment', 'عرض الاختبار')}: ${row.title}`}>{t('View assessment', 'عرض الاختبار')}<Icon name="arrow" size={16} /></Link>}
    </li>)}</ul>
  }
  return <div className="workspace-dashboard">
    <header className="wd-header"><div className="wd-welcome"><span className="wd-eyebrow">{t(...greeting)}</span>
      <h1><bdi>{currentWorkspace.institution.name}</bdi></h1><p>{t('Your institution, connected. Your learners, at the centre.', 'مؤسستك مترابطة، ومتعلموك في الصميم.')}</p>
      {institutionContext.data && <p className="wd-calendar"><bdi>{institutionContext.data.sessions.find(row => row.is_current)?.name || t('Academic session not selected', 'لم تُحدد الجلسة الأكاديمية')}</bdi>{institutionContext.data.periods.find(row => row.is_current) && <> · <bdi>{institutionContext.data.periods.find(row => row.is_current).name}</bdi></>}</p>}</div>
      <div className="wd-hero-actions">{actions.filter(([,en])=>!['Question bank','View reports'].includes(en)).map(([to,en,ar,icon])=><Link className="workspace-action" key={to} to={to}><Icon name={icon} size={16}/>{t(en,ar)}</Link>)}</div>
    </header>
    {institutionContext.loading && <p role="status">{t('Checking academic setup…', 'جار التحقق من الإعداد الأكاديمي…')}</p>}
    {institutionContext.error && <div className="wd-error" role="alert"><p>{t('Academic setup is unavailable. Your other records are still available below.', 'الإعداد الأكاديمي غير متاح. سجلاتك الأخرى متاحة أدناه.')}</p><Button variant="outline" onClick={institutionContext.retry}>{t('Try again', 'إعادة المحاولة')}</Button></div>}
    {institutionContext.data?.setup && <InstitutionSetup data={institutionContext.data.setup} compact t={t} />}
    {summary.error ? retry(summary, t('We could not load this workspace dashboard.', 'تعذر تحميل لوحة مساحة العمل.')) : <>
      <section className="wd-metrics" aria-label={t('Workspace summary', 'ملخص مساحة العمل')} aria-busy={summary.loading}>
        {metrics.map(([key, en, ar, detailEn, detailAr, icon]) => <article className={`wd-metric wd-metric--${key}`} key={key}>
          <div className="wd-metric-top"><h2>{t(en, ar)}</h2><span className="wd-icon"><Icon name={icon} /></span></div>
          {summary.loading ? <span className="wd-number-placeholder" /> : <strong>{counts?.[key] === undefined ? '—' : number(counts[key])}</strong>}
          <p>{t(detailEn, detailAr)}</p>
        </article>)}
      </section>
      {summary.loading && <p className="wd-loading-label" role="status">{t('Loading workspace summary…', 'جار تحميل ملخص مساحة العمل…')}</p>}
      {isNew && !institutionContext.data?.setup && <section className="wd-journey"><h2>{t('Start with your institution', '\u0627\u0628\u062f\u0623 \u0628\u0645\u0624\u0633\u0633\u062a\u0643')}</h2><p>{t('Organise students, classes, subjects and your teaching team before preparing assessments.', '\u0646\u0638\u0651\u0645 \u0627\u0644\u0637\u0644\u0627\u0628 \u0648\u0627\u0644\u0641\u0635\u0648\u0644 \u0648\u0627\u0644\u0645\u0648\u0627\u062f \u0648\u0641\u0631\u064a\u0642 \u0627\u0644\u062a\u062f\u0631\u064a\u0633 \u0642\u0628\u0644 \u0625\u0639\u062f\u0627\u062f \u0627\u0644\u062a\u0642\u064a\u064a\u0645\u0627\u062a.')}</p>{can('institution_settings') && <Link className="workspace-action" to="/app/settings">{t('Continue setup', '\u0645\u062a\u0627\u0628\u0639\u0629 \u0627\u0644\u0625\u0639\u062f\u0627\u062f')}</Link>}</section>}

    </>}
    <section className="wd-panel wd-pulse"><header><span className="wd-icon"><Icon name="chart" /></span><div><span className="wd-eyebrow">{t('Learner-first direction', 'المتعلم أولًا')}</span><h2>{t('Academic Pulse', 'النبض الأكاديمي')}</h2></div></header><p>{t('Begin with the evidence in your released results. Topic-level intelligence and learner-support signals are planned.', 'ابدأ بالأدلة في نتائجك المنشورة. فهم الموضوعات ومؤشرات دعم المتعلمين مخطط لهما.')}</p>{can('results') && <Link className="workspace-action" to="/app/results">{t('Review result records', 'مراجعة سجلات النتائج')}</Link>}</section>
    <section className="wd-panel wd-upcoming"><header><span className="wd-icon"><Icon name="clock" /></span><div><span className="wd-eyebrow">{t('Your next assessments', 'اختباراتك القادمة')}</span><h2>{t('Upcoming & active assessments', 'الاختبارات القادمة والجارية')}</h2><p>{t('Scheduled assessments whose availability has not ended.', 'الاختبارات المجدولة التي لم تنته فترة إتاحتها.')}</p></div>
      {can('assessments') && <Link className="wd-text-link wd-header-link" to="/app/exams">{t('All assessments', 'جميع الاختبارات')}<Icon name="arrow" size={16} /></Link>}</header>
      {assessments.loading ? skeleton() : assessments.error ? retry(assessments, t('Assessment information is unavailable.', 'معلومات الاختبارات غير متاحة.')) : <>
        {assessments.data.upcoming_assessments.length ? assessmentList(assessments.data.upcoming_assessments) : empty(t('No scheduled assessments yet', 'لا توجد اختبارات مجدولة بعد'), t('Scheduled assessments will appear here when their availability is set.', 'ستظهر هنا الاختبارات المجدولة عند تحديد فترة إتاحتها.'))}
        <footer>{t('Up to five records. Times follow the workspace time zone.', 'حتى خمسة سجلات. الأوقات حسب المنطقة الزمنية لمساحة العمل.')}</footer>
      </>}
    </section>
    <div className="wd-panels">
      <section className="wd-panel wd-status-panel"><header><span className="wd-icon"><Icon name="layers" /></span><div><h2>{t('Assessment pipeline', 'مسار الاختبارات')}</h2><p>{t('Assessments by their current status.', 'الاختبارات حسب حالتها الحالية.')}</p></div></header>
        {summary.loading ? skeleton() : summary.error ? retry(summary, t('We could not load this workspace dashboard.', 'تعذر تحميل لوحة مساحة العمل.')) : <div className="wd-pipeline">
          <div className="wd-distribution" aria-hidden="true">{statusCounts.map(([status, count]) => <span key={status} className={`wd-segment wd-segment--${status}`} style={{ flexGrow: count, display: count ? undefined : 'none' }} />)}</div>
          <dl>{statusCounts.map(([status, count]) => <div key={status}><dt><span className={`wd-status-dot wd-segment--${status}`} />{t(...(statuses[status] || [status, status]))}</dt><dd>{number(count)}</dd></div>)}</dl>
          {statusTotal === 0 && <p>{t('Your assessment pipeline is ready for its first assessment.', 'مسار الاختبارات جاهز لاختبارك الأول.')}</p>}
        </div>}
      </section>
      <section className="wd-panel"><header><span className="wd-icon"><Icon name="chart" /></span><div><h2>{t('Recent results', 'النتائج الأخيرة')}</h2><p>{t('The five most recently marked results.', 'آخر خمس نتائج تم تصحيحها.')}</p></div>
        {can('results') && <Link className="wd-text-link wd-header-link" to="/app/results">{t('View results', 'عرض النتائج')}<Icon name="arrow" size={16} /></Link>}</header>
        {results.loading ? skeleton() : results.error ? retry(results, t('Result information is unavailable.', 'معلومات النتائج غير متاحة.')) : results.data.recent_results.length ? <ul className="wd-list wd-results">{results.data.recent_results.map(row => <li key={row.id}>
          <div className="wd-row-heading"><h3><bdi>{row.assessment_title}</bdi></h3>{badge(row.status)}</div>
          <p>{t('Candidate ID', 'معرف المترشح')}: <bdi>{row.candidate_id}</bdi></p>
          <div className="wd-result-meta"><span>{t('Score', 'الدرجة')}: <strong><bdi>{number(Number(row.marks_obtained))} / {number(Number(row.total_marks))}</bdi></strong></span><time dateTime={row.marked_at}>{date(row.marked_at)}</time></div>
        </li>)}</ul> : empty(t('No results yet', 'لا توجد نتائج بعد'), t('Results will appear here after candidate attempts are marked.', 'ستظهر النتائج هنا بعد تصحيح محاولات المترشحين.'))}
        {counts && <footer className="wd-secondary">{counts.published_results !== undefined && <span>{t('Published results', 'النتائج المنشورة')}: <strong>{number(counts.published_results)}</strong></span>}{counts.submitted_attempts !== undefined && <span>{t('Submitted attempts', 'المحاولات المسلمة')}: <strong>{number(counts.submitted_attempts)}</strong></span>}</footer>}
      </section>
    </div>
    {!assessments.loading && !assessments.error && !!assessments.data.recent_assessments.length && <section className="wd-panel wd-recent"><header><div><h2>{t('Recently created assessments', 'الاختبارات المنشأة مؤخرا')}</h2><p>{t('Your latest assessment preparation.', 'أحدث الاختبارات قيد الإعداد.')}</p></div>{can('assessments') && <Link className="wd-text-link wd-header-link" to="/app/exams">{t('View all assessments', 'عرض جميع الاختبارات')}<Icon name="arrow" size={16} /></Link>}</header>{assessmentList(assessments.data.recent_assessments.slice(0, 3), true)}</section>}
    {!!actions.length && <section className="wd-quick-actions" aria-labelledby="wd-actions-heading"><h2 id="wd-actions-heading">{t('Quick actions', 'إجراءات سريعة')}</h2><nav aria-label={t('Workspace quick actions', 'إجراءات مساحة العمل السريعة')}>{actions.map(([to, en, ar, icon]) => <Link key={to} to={to}><Icon name={icon} size={18} />{t(en, ar)}<Icon name="arrow" size={16} /></Link>)}</nav></section>}
  </div>
}

export default function WorkspaceDashboardPage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t, languageMode } = useLanguageMode()
  const workspaceId = currentWorkspace.institution.id
  const institutionContext = useInstitutionContext(workspaceId, currentRole)
  const summary = useDashboardSection(workspaceId, currentRole, '')
  const assessments = useDashboardSection(workspaceId, currentRole, 'assessments')
  const results = useDashboardSection(workspaceId, currentRole, 'results')
  return <WorkspaceDashboardView {...{ currentWorkspace, currentRole, t, languageMode, summary, assessments, results, institutionContext }} />
}

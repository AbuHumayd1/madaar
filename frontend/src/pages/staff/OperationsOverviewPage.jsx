import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { loadOperationsDashboard } from '../../services/academicOperations.js'
import { coreError } from './InstitutionCorePage.jsx'
import './academic-operations.css'
import { TeacherDay } from './TeacherDay.jsx'

export default function OperationsOverviewPage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t, languageMode } = useLanguageMode()
  const isTeacher = currentRole === 'teacher'
  const institutionId = currentWorkspace?.institution.id
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    if (!institutionId) return undefined
    const controller = new AbortController()
    let active = true
    setLoading(true)
    setError('')
    loadOperationsDashboard(institutionId, undefined, controller.signal).then(result => {
      if (active) setData(result)
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setError(coreError(loadError, 'Unable to load the operations overview.'))
    }).finally(() => {
      if (active) setLoading(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [institutionId, refreshKey])

  const date = data?.today ? new Date(`${data.today}T12:00:00Z`) : null
  const locale = languageMode === 'arabic' ? 'ar' : 'en'
  const attendance = data?.attendance?.totals
  const formatAssessmentTime = value => {
    const formatter = new Intl.DateTimeFormat(locale, {
      dateStyle: 'medium', timeStyle: 'short', timeZone: data?.timezone || undefined,
    })
    return formatter.format(new Date(value))
  }

  if (isTeacher) return <TeacherDay {...{ data, loading, error, t, locale }} capabilities={currentWorkspace?.institution.access?.capabilities} retry={() => setRefreshKey(value => value + 1)} />

  return <section className="academic-operations">
    <header className="workspace-page-heading academic-operations__heading academic-operations__overview-heading">
      <div><span className="workspace-overline">{t(isTeacher ? 'TEACHING WORKSPACE' : 'INSTITUTION OVERVIEW', isTeacher ? 'مساحة عمل المعلم' : 'نظرة عامة على المؤسسة')}</span><h1>{t(isTeacher ? 'My teaching day' : 'Daily operations', isTeacher ? 'يوم التدريس' : 'العمليات اليومية')}</h1>
        <p>{t(
          isTeacher ? 'See your assigned classes, today’s lessons and the attendance registers you are responsible for.' : 'A real-time view of today’s learning activity, attendance and upcoming assessments.',
          isTeacher ? 'اطّلع على فصولك المكلف بها وحصص اليوم وسجلات الحضور المسؤولة عنها.' : 'عرض مباشر لأنشطة التعلم والحضور والتقييمات القادمة اليوم.',
        )}</p></div>
      {date && data && <div className="academic-operations__date"><strong>{new Intl.DateTimeFormat(locale, { dateStyle: 'full', timeZone: 'UTC' }).format(date)}</strong><span>{data.academic_session?.name || t('No active academic session', 'لا توجد جلسة أكاديمية نشطة')}{data.academic_period ? ` · ${data.academic_period.name}` : ''}</span></div>}
    </header>
    {error && <div className="academic-operations__message is-error" role="alert">{error}<button className="workspace-action" type="button" onClick={() => setRefreshKey(value => value + 1)}>{t('Try again', 'حاول مجددًا')}</button></div>}
    {loading && <p className="academic-operations__message" role="status">{t('Loading today’s operations…', 'جارٍ تحميل عمليات اليوم…')}</p>}
    {!loading && !error && data && <>
      <div className="academic-operations__metrics">
        <article><span>{t('Active learners', 'المتعلمون النشطون')}</span><strong>{data.active_students ?? '—'}</strong><small>{data.academic_session ? t('Currently enrolled this session', 'مسجلون حاليًا في هذه الجلسة') : t('Academic session not configured', 'لم تُعدّ جلسة أكاديمية')}</small></article>
        <article><span>{t('Active staff', 'الموظفون النشطون')}</span><strong>{data.active_staff ?? '—'}</strong><small>{data.active_staff == null ? t('Staff summary is not available for this role', 'ملخص الموظفين غير متاح لهذا الدور') : t('Teachers and examiners', 'المعلمون والممتحنون')}</small></article>
        <article><span>{t('Classes in view', 'الفصول المعروضة')}</span><strong>{data.active_classes}</strong><small>{t('Active classes for your workspace access', 'الفصول النشطة ضمن صلاحية مساحة العمل')}</small></article>
        <article><span>{t('Today’s attendance', 'حضور اليوم')}</span><strong>{attendance?.attendance_rate == null ? '—' : `${attendance.attendance_rate}%`}</strong><small>{attendance ? `${attendance.recorded} / ${attendance.enrolled} ${t('learners recorded', 'متعلم مسجل')}` : t('No active academic session', 'لا توجد جلسة أكاديمية نشطة')}</small></article>
      </div>

      <div className="academic-operations__overview-grid">
        <section className="academic-operations__panel" aria-labelledby="today-lessons">
          <header><div><h2 id="today-lessons">{t('Today’s lessons', 'حصص اليوم')}</h2><p>{t('Scheduled for classes you can access.', 'الحصص المجدولة للفصول المتاحة لك.')}</p></div><Link className="workspace-action" to="/app/timetable">{t('View timetable', 'عرض الجدول')}</Link></header>
          {!data.lessons.length ? <div className="academic-operations__empty"><p>{t('No lessons are scheduled for today.', 'لا توجد حصص مجدولة اليوم.')}</p></div> : <ul className="academic-operations__lesson-list">{data.lessons.map(lesson => <li key={lesson.id}><time>{lesson.start_time.slice(0, 5)}–{lesson.end_time.slice(0, 5)}</time><div><strong>{lesson.subject}</strong><span>{lesson.group} · {lesson.teacher}{lesson.room ? ` · ${lesson.room}` : ''}</span></div></li>)}</ul>}
        </section>

        <section className="academic-operations__panel" aria-labelledby="today-attendance">
          <header><div><h2 id="today-attendance">{t('Attendance', 'الحضور')}</h2><p>{t(
            isTeacher ? 'Record attendance for your assigned classes.' : 'A class-by-class view of today’s register.',
            isTeacher ? 'سجّل حضور الفصول المكلف بها.' : 'عرض سجل اليوم حسب الفصل.',
          )}</p></div><Link className="workspace-action" to="/app/attendance">{t(isTeacher ? 'Record attendance' : 'Review registers', isTeacher ? 'تسجيل الحضور' : 'مراجعة السجلات')}</Link></header>
          {!data.attendance ? <div className="academic-operations__empty"><p>{t('Attendance is available after an academic session is active.', 'يتاح الحضور بعد تفعيل جلسة أكاديمية.')}</p></div>
            : !data.attendance.groups.length ? <div className="academic-operations__empty"><p>{t('No assigned classes are available for today.', 'لا توجد فصول مكلف بها اليوم.')}</p></div>
              : <ul className="academic-operations__attendance-list">{data.attendance.groups.map(group => <li key={group.group}><strong>{group.group_name}</strong><span>{group.recorded} / {group.enrolled} {t('recorded', 'مسجل')}</span><span>{group.absent} {t('absent', 'غائب')}</span><span>{group.unrecorded ? t('Incomplete', 'غير مكتمل') : t('Complete', 'مكتمل')}</span><span>{group.attendance_rate == null ? '—' : `${group.attendance_rate}%`}</span></li>)}</ul>}
        </section>

        <section className="academic-operations__panel academic-operations__assessments" aria-labelledby="upcoming-assessments">
          <header><div><h2 id="upcoming-assessments">{t('Upcoming assessments', 'التقييمات القادمة')}</h2><p>{t('Scheduled assessments in your accessible classes.', 'التقييمات المجدولة في الفصول المتاحة لك.')}</p></div><Link className="workspace-action" to="/app/exams">{t('View assessments', 'عرض التقييمات')}</Link></header>
          {!data.upcoming_assessments.length ? <div className="academic-operations__empty"><p>{t('No upcoming assessments are scheduled.', 'لا توجد تقييمات قادمة مجدولة.')}</p></div>
            : <ul className="academic-operations__assessment-list">{data.upcoming_assessments.map(assessment => <li key={assessment.id}><div><strong>{assessment.title}</strong><span>{[assessment.group, assessment.subject].filter(Boolean).join(' · ')}</span></div><time dateTime={assessment.start_at}>{formatAssessmentTime(assessment.start_at)}</time></li>)}</ul>}
        </section>
      </div>
    </>}
  </section>
}

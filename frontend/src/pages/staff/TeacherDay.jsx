import { Link } from 'react-router-dom'
import Button from '../../components/common/Button.jsx'
import './teacher-day.css'

export function TeacherDay({ data, loading, error, retry, capabilities, locale = 'en', t = en => en }) {
  const allowed = capability => capabilities?.[capability]?.allowed === true
  const lessons = [...(data?.lessons || [])].sort((a, b) => a.start_time.localeCompare(b.start_time) || a.id - b.id)
  const groups = data?.attendance?.groups || []
  const upcoming = [...(data?.upcoming_assessments || [])].sort((a, b) => new Date(a.start_at) - new Date(b.start_at))
  const ready = !loading && !error && data
  const date = ready && data.today ? new Intl.DateTimeFormat(locale, { dateStyle: 'full', timeZone: 'UTC' }).format(new Date(`${data.today}T12:00:00Z`)) : null
  const formatTime = value => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: data.timezone || 'UTC' }).format(new Date(value))
  return <section className="teacher-day" aria-labelledby="teacher-day-title" aria-busy={loading || undefined}>
    <header className="teacher-day__heading">
      <div><h1 id="teacher-day-title">{t('My teaching day', 'يوم التدريس')}</h1><p>{t('Your schedule, attendance and upcoming assessments.', 'جدولك وحضور طلابك والتقييمات القادمة.')}</p></div>
      {date && <div className="teacher-day__context"><time dateTime={data.today}>{date}</time><span>{data.academic_session?.name || t('No current academic session', 'لا توجد جلسة دراسية حالية')}{data.academic_period ? ` · ${data.academic_period.name}` : ''}</span></div>}
    </header>
    {loading ? <p className="teacher-day__state" role="status">{t('Loading your teaching day…', 'جارٍ تحميل يوم التدريس…')}</p>
      : error ? <div className="teacher-day__state teacher-day__state--error" role="alert"><p>{error}</p><Button variant="outline" onClick={retry}>{t('Try again', 'حاول مجددًا')}</Button></div>
        : !data ? <p className="teacher-day__state" role="status">{t('Your teaching day is unavailable. Please try again.', 'يوم التدريس غير متاح. حاول مجددًا.')}</p> : <>
          <div className="teacher-day__main">
            <section className="teacher-day__section teacher-day__lessons" aria-labelledby="teacher-lessons-title">
              <header><div><p className="teacher-day__eyebrow">{t('Your schedule', 'جدولك')}</p><h2 id="teacher-lessons-title">{t('Today’s lessons', 'حصص اليوم')}</h2></div>{allowed('timetable') && <Link className="work-action-link" to="/app/timetable">{t('View timetable', 'عرض الجدول')}</Link>}</header>
              {lessons.length ? <ol className="teacher-day__list">{lessons.map(lesson => <li key={lesson.id} className="teacher-day__lesson"><div className="teacher-day__time"><time dateTime={`${data.today}T${lesson.start_time}`}>{lesson.start_time.slice(0, 5)}</time><span>{lesson.end_time.slice(0, 5)}</span></div><div><h3><bdi>{lesson.subject}</bdi></h3><p><bdi>{lesson.group}</bdi>{lesson.room && <> · <bdi>{lesson.room}</bdi></>}</p></div></li>)}</ol>
                : <div className="teacher-day__empty"><h3>{t('No scheduled lessons today', 'لا توجد حصص مجدولة اليوم')}</h3><p>{t('Check your timetable or take attendance for an assigned class.', 'ستظهر الحصص عند جدولتها. يمكنك تسجيل حضور فصل مكلف به.')}</p></div>}
            </section>
            <aside className="teacher-day__actions" aria-labelledby="teacher-actions-title"><h2 id="teacher-actions-title">{t('Quick actions', 'إجراءات سريعة')}</h2><p>{t('Continue with your daily work.', 'تابع عملك اليومي.')}</p>
              {allowed('attendance') && <Button as={Link} to="/app/attendance">{t('Take attendance', 'تسجيل الحضور')}</Button>}
              {allowed('timetable') && <Button as={Link} to="/app/timetable" variant="outline">{t('View timetable', 'عرض الجدول')}</Button>}
              <Button as={Link} to="/app/exams" variant="outline">{t('View assessments', 'عرض التقييمات')}</Button>
            </aside>
          </div>
          <section className="teacher-day__section" aria-labelledby="teacher-attention-title"><header><div><h2 id="teacher-attention-title">{t('Needs attention', 'يحتاج إلى متابعة')}</h2><p>{t('Check attendance and upcoming assessment dates.', 'راجع الحضور ومواعيد التقييمات القادمة.')}</p></div></header>
            <div className="teacher-day__attention">
              <div><h3>{t('Today’s attendance', 'حضور اليوم')}</h3>{!data.attendance ? <p className="teacher-day__empty-copy">{t('Attendance is unavailable until an academic session is active.', 'يتاح الحضور بعد تفعيل جلسة دراسية.')}</p> : !groups.length ? <p className="teacher-day__empty-copy">{t('No assigned class registers are available today.', 'لا توجد سجلات حضور لفصول مكلف بها اليوم.')}</p>
                : <ul className="teacher-day__list">{groups.map(group => <li className="teacher-day__register" key={group.group}><div><strong><bdi>{group.group_name}</bdi></strong><p>{group.recorded} / {group.enrolled} {t('learners recorded', 'طلاب تم تسجيل حضورهم')}</p></div><span className={`teacher-day__status${group.unrecorded ? ' teacher-day__status--attention' : ''}`}>{!group.enrolled ? t('No enrolled learners', 'لا يوجد طلاب مسجلون') : group.unrecorded ? t('Incomplete', 'غير مكتمل') : t('Complete', 'مكتمل')}</span><small>{group.absent} {t('absent', 'غائب')}{group.attendance_rate != null ? ` · ${group.attendance_rate}%` : ''}</small></li>)}</ul>}</div>
              <div><h3>{t('Upcoming assessments', 'التقييمات القادمة')}</h3>{upcoming.length ? <ul className="teacher-day__list">{upcoming.map(assessment => <li className="teacher-day__assessment" key={assessment.id}><Link to={`/app/exams/${assessment.id}`}><bdi>{assessment.title}</bdi></Link><p>{[assessment.group, assessment.subject].filter(Boolean).join(' · ')}</p><time dateTime={assessment.start_at}>{formatTime(assessment.start_at)}</time></li>)}</ul> : <p className="teacher-day__empty-copy">{t('No upcoming assessments are scheduled.', 'لا توجد تقييمات قادمة مجدولة.')}</p>}</div>
            </div>
          </section>
          <section className="teacher-day__overview" aria-labelledby="teacher-overview-title"><h2 id="teacher-overview-title">{t('At a glance', 'لمحة سريعة')}</h2><dl><div><dt>{t('Assigned classes this session', 'الفصول المكلف بها في هذه الجلسة')}</dt><dd>{data.active_classes ?? '—'}</dd></div><div><dt>{t('Active learners this session', 'الطلاب النشطون في هذه الجلسة')}</dt><dd>{data.active_students ?? '—'}</dd></div><div><dt>{t('Attendance recorded today', 'الحضور المسجل اليوم')}</dt><dd>{data.attendance?.totals ? `${data.attendance.totals.recorded} / ${data.attendance.totals.enrolled}` : '—'}</dd></div></dl></section>
        </>}
  </section>
}

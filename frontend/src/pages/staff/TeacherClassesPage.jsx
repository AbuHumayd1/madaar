import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { loadTeacherClasses } from '../../services/teacherClasses.js'
import Button from '../../components/common/Button.jsx'
import './teacher-classes.css'

export function TeacherClassesView({ rows = [], loading, error, retry, capabilities, t = en => en }) {
  return <section className="teacher-classes"><header><h1>{t('My Classes', 'فصولي')}</h1><p>{t('Your assigned classes and subjects, grouped by academic session.', 'فصولك وموادك المكلف بها حسب الجلسة الدراسية.')}</p></header>
    {loading ? <p role="status">{t('Loading your classes…', 'جارٍ تحميل فصولك…')}</p> : error ? <div role="alert"><p>{t('Your classes could not be loaded. Please try again.', 'تعذر تحميل فصولك. حاول مجددًا.')}</p><Button onClick={retry}>{t('Try again', 'حاول مجددًا')}</Button></div>
      : !rows.length ? <p>{t('No active classes are assigned to you. Ask your institution administrator to review your teaching assignments.', 'لا توجد فصول نشطة مكلف بها. اطلب من مسؤول مؤسستك مراجعة تكليفاتك.')}</p>
        : <ul>{rows.map(({ group, session, assignments, learnerCount }) => <li key={`${group.id}:${session.id}`}><h2><bdi>{group.name}</bdi></h2><p><bdi>{session.name}</bdi> · <bdi>{group.code}</bdi></p><p>{[...new Set(assignments.map(row => row.subject_name))].join(' · ')}</p><p>{learnerCount} {t('learners in your authorised active enrolments', 'طلاب في تسجيلاتك النشطة المصرح بها')}</p><div className="teacher-classes__links">
          {capabilities?.attendance?.allowed && <Link className="work-action-link" to={`/app/attendance?session=${session.id}&group=${group.id}`}>{t('Take attendance', 'تسجيل الحضور')}</Link>}
          {capabilities?.timetable?.allowed && <Link className="work-action-link" to="/app/timetable">{t('View timetable', 'عرض الجدول')}</Link>}
          <Link className="work-action-link" to="/app/exams">{t('View assessments', 'عرض التقييمات')}</Link>
        </div></li>)}</ul>}
  </section>
}

export default function TeacherClassesPage() {
  const { currentWorkspace } = useWorkspace()
  const { label: t } = useLanguageMode()
  const institutionId = currentWorkspace.institution.id
  const [state, setState] = useState({ loading: true })
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let active = true
    setState({ loading: true })
    loadTeacherClasses(institutionId, undefined, controller.signal).then(rows => { if (active) setState({ rows }) }).catch(error => { if (active) setState({ error }) })
    return () => { active = false; controller.abort() }
  }, [institutionId, version])
  return <TeacherClassesView {...state} t={t} capabilities={currentWorkspace.institution.access?.capabilities} retry={() => setVersion(value => value + 1)} />
}

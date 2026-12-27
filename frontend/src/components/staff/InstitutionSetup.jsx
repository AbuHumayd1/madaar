import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { staffApiFetch } from '../../services/api.js'

export const setupSteps = [
  ['sessions', '/app/academic', 'Academic session', 'الجلسة الأكاديمية', 'Set the academic calendar', 'حدد التقويم الأكاديمي'],
  ['periods', '/app/academic-periods', 'Terms / periods', 'الفترات الدراسية', 'Organise the session into periods', 'نظّم فترات الجلسة'],
  ['classes', '/app/classes', 'Classes / cohorts', 'الفصول والمجموعات', 'Create your learning groups', 'أنشئ مجموعات التعلم'],
  ['subjects', '/app/subjects', 'Subjects', 'المواد', 'Define the learning areas', 'حدد المجالات التعليمية'],
  ['staff', '/app/staff', 'Teachers & staff', 'المعلمون والموظفون', 'Connect your teaching team', 'اربط فريق التدريس'],
  ['assignments', '/app/teacher-assignments', 'Teacher assignments', 'تكليفات المعلمين', 'Connect teachers, subjects and classes', 'اربط المعلمين والمواد والفصول'],
  ['enrolments', '/app/enrolments', 'Student enrolment', 'تسجيل الطلاب', 'Place learners in their academic session', 'سجّل الطلاب في جلستهم الأكاديمية'],
]

export function InstitutionSetup({ data, compact = false, t = text => text }) {
  const completed = setupSteps.filter(([key]) => data.checks[key]).length
  const next = setupSteps.find(([key]) => !data.checks[key])
  if (compact && !next) return <div className="institution-setup-ready"><span aria-hidden="true">✓</span>{t('Institution setup complete', 'اكتمل إعداد المؤسسة')}<Link className="work-action-link" to="/app/settings">{t('Review setup', 'مراجعة الإعداد')}</Link></div>
  return <section className={`institution-setup${compact ? ' institution-setup--compact' : ''}`} aria-label={t('Institution setup', 'إعداد المؤسسة')}>
    <div className="institution-setup-intro"><span className="workspace-overline">{t('Institution setup', 'إعداد المؤسسة')}</span><h2>{next ? t('Build your institution’s foundation', 'ابنِ أساس مؤسستك') : t('Your essentials are ready', 'الأساسيات جاهزة')}</h2><p>{completed} / 7 {t('completed', 'مكتمل')}</p><progress max="7" value={completed} aria-label={t('Setup progress', 'تقدم الإعداد')} />{next && <Link className="workspace-action" to={compact ? '/app/settings' : next[1]}>{compact ? t('Continue setup', 'متابعة الإعداد') : `${t('Next', 'التالي')}: ${t(next[2], next[3])}`}<span aria-hidden="true">↗</span></Link>}</div>
    {!compact && <ol className="institution-setup-steps">{setupSteps.map(([key, path, en, ar, detail, detailAr], index) => <li key={key} className={data.checks[key] ? 'is-complete' : next?.[0] === key ? 'is-next' : ''}><span className="setup-step-number" aria-hidden="true">{data.checks[key] ? '✓' : index + 1}</span><div><Link className="work-action-link" to={path} aria-current={next?.[0] === key ? 'step' : undefined}>{t(en, ar)}</Link><small>{t(detail, detailAr)}</small></div><span className="ic-chip">{data.checks[key] ? t('Ready', 'جاهز') : next?.[0] === key ? t('Next', 'التالي') : t('To do', 'لإكماله')}</span></li>)}</ol>}
  </section>
}

export async function readInstitutionContext(id, role, request = staffApiFetch, signal) {
  const read = async path => {
    const value = await request(`${path}?institution=${id}`, { signal })
    if (Array.isArray(value)) {
      if (value.some(row => String(row.institution) !== String(id))) throw new Error('Workspace context changed.')
    } else if (String(value.institution) !== String(id)) throw new Error('Workspace context changed.')
    return value
  }
  const admin = ['platform_admin', 'institution_admin'].includes(role)
  const [sessions, periods, setup] = await Promise.all([read('institution-core/sessions/'), read('institution-core/periods/'), admin ? read('institution-core/setup/') : null])
  return { sessions, periods, setup }
}

export function useInstitutionContext(id, role) {
  const [state, setState] = useState(null)
  const [version, setVersion] = useState(0)
  const key = `${id}:${role}`
  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false
    setState({ key, loading: true })
    readInstitutionContext(id, role, staffApiFetch, controller.signal).then(data => { if (!cancelled) setState({ key, data }) }).catch(error => { if (!cancelled) setState({ key, error }) })
    return () => { cancelled = true; controller.abort() }
  }, [key, id, role, version])
  return { ...(state?.key === key ? state : { loading: true }), retry: () => setVersion(v => v + 1) }
}

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { staffApiFetch } from '../../services/api.js'

export async function readStudentHistory(institutionId, candidateId, request = staffApiFetch, signal) {
  const rows = await request(`institution-core/enrolments/?institution=${institutionId}&candidate=${candidateId}`, { signal })
  if (!Array.isArray(rows) || rows.some(row => String(row.institution) !== String(institutionId) || String(row.candidate) !== String(candidateId))) throw new Error('Workspace context changed.')
  return rows
}

export default function StudentAcademicContext({ institutionId, candidateId, label: t, canManage }) {
  const [state, setState] = useState(null)
  const [version, setVersion] = useState(0)
  const key = `${institutionId}:${candidateId}`
  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false
    readStudentHistory(institutionId, candidateId, staffApiFetch, controller.signal).then(rows => { if (!cancelled) setState({ key, rows }) }).catch(() => { if (!cancelled) setState({ key, error: true }) })
    return () => { cancelled = true; controller.abort() }
  }, [key, institutionId, candidateId, version])
  const visible = state?.key === key ? state : null
  const statuses = { active: ['Active', 'نشط'], completed: ['Completed', 'مكتمل'], transferred: ['Transferred', 'منتقل'], graduated: ['Graduated', 'متخرج'], withdrawn: ['Withdrawn', 'منسحب'] }
  return <section className="student-academic-context"><h3>{t('Academic placement', 'التسجيل الأكاديمي')}</h3>{!visible ? <p role="status">{t('Loading academic history…', 'جار تحميل السجل الأكاديمي…')}</p> : visible.error ? <p>{t('Academic history is temporarily unavailable.', 'السجل الأكاديمي غير متاح مؤقتًا.')} <button type="button" className="workspace-action" onClick={() => setVersion(v => v + 1)}>{t('Try again', 'إعادة المحاولة')}</button></p> : visible.rows.length ? <ul>{visible.rows.map(row => <li key={row.id}><strong><bdi>{row.group_name}</bdi></strong><span><bdi>{row.session_name}</bdi>{row.period_name && <> · <bdi>{row.period_name}</bdi></>}</span><span className="ic-chip">{t(...(statuses[row.status] || [row.status,row.status]))}</span></li>)}</ul> : <p>{t('No academic placement yet. Enrol this learner to preserve their class history.', 'لا يوجد تسجيل أكاديمي بعد. سجّل المتعلم للحفاظ على تاريخ فصوله.')}</p>}{canManage && <Link className="workspace-action" to="/app/enrolments">{t('Manage enrolment', 'إدارة التسجيل')}</Link>}</section>
}

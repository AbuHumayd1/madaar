import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { attendanceClass } from '../../utils/attendanceSelection.js'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import {
  loadAttendanceHistory,
  loadAttendanceOverview,
  loadAttendanceRegister,
  loadOperationsOptions,
  saveAttendanceRegister,
} from '../../services/academicOperations.js'
import { coreError } from './InstitutionCorePage.jsx'
import './academic-operations.css'

const statuses = [
  ['present', 'Present', 'حاضر'], ['late', 'Late', 'متأخر'],
  ['absent', 'Absent', 'غائب'], ['excused', 'Excused', 'بعذر'],
]

export default function AttendancePage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t } = useLanguageMode()
  const isAdministrator = ['institution_admin', 'platform_admin'].includes(currentRole)
  const institutionId = currentWorkspace?.institution.id
  const { search } = useLocation()
  const requestedContext = new URLSearchParams(search)
  const requestedSession = requestedContext.get('session') || ''
  const requestedGroup = requestedContext.get('group') || ''
  const [options, setOptions] = useState(null)
  const [selectedSession, setSelectedSession] = useState('')
  const [selectedPeriod, setSelectedPeriod] = useState('')
  const [selectedGroup, setSelectedGroup] = useState('')
  const [selectedTeacher, setSelectedTeacher] = useState('')
  const [selectedSubject, setSelectedSubject] = useState('')
  const [attendanceDate, setAttendanceDate] = useState('')
  const [register, setRegister] = useState(null)
  const [history, setHistory] = useState(null)
  const [overview, setOverview] = useState(null)
  const [loadingOverview, setLoadingOverview] = useState(false)
  const [historyPage, setHistoryPage] = useState(1)
  const [historyReload, setHistoryReload] = useState(0)
  const [loadingOptions, setLoadingOptions] = useState(true)
  const [loadingRegister, setLoadingRegister] = useState(false)
  const [loadingHistory, setLoadingHistory] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!institutionId) return undefined
    const controller = new AbortController()
    let active = true
    setLoadingOptions(true)
    setError('')
    loadOperationsOptions(institutionId, 'attendance', selectedSession || null, undefined, controller.signal).then(data => {
      if (!active) return
      setOptions(data)
      const validRequestedSession = data.sessions.some(session => String(session.id) === requestedSession) ? requestedSession : ''
      const sessionId = selectedSession || validRequestedSession || data.session || ''
      setSelectedSession(String(sessionId))
      setSelectedPeriod(previous => (
        data.periods.some(period => String(period.id) === previous) ? previous : String(data.period || '')
      ))
      const loadedSession = String(data.session || '')
      setSelectedGroup(previous => loadedSession !== String(sessionId) ? '' : attendanceClass(
        data.groups, previous, loadedSession === requestedSession ? requestedGroup : '', isAdministrator,
      ))
      setSelectedTeacher(previous => (
        data.assignments.some(assignment => String(assignment.teacher) === previous) ? previous : ''
      ))
      setSelectedSubject(previous => (
        data.assignments.some(assignment => String(assignment.subject) === previous) ? previous : ''
      ))
      setAttendanceDate(previous => previous || data.today)
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setError(coreError(loadError, 'Unable to load attendance options.'))
    }).finally(() => {
      if (active) setLoadingOptions(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [institutionId, selectedSession, isAdministrator, requestedSession, requestedGroup])

  useEffect(() => {
    if (!isAdministrator || !institutionId || !selectedSession || !attendanceDate) {
      setOverview(null)
      return undefined
    }
    const controller = new AbortController()
    let active = true
    setLoadingOverview(true)
    loadAttendanceOverview(institutionId, {
      session: selectedSession,
      date: attendanceDate,
      group: selectedGroup || null,
      teacher: selectedTeacher || null,
      subject: selectedSubject || null,
    }, undefined, controller.signal).then(data => {
      if (active) setOverview(data)
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setSaveError(coreError(loadError, 'Unable to load attendance oversight.'))
    }).finally(() => {
      if (active) setLoadingOverview(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [isAdministrator, institutionId, selectedSession, attendanceDate, selectedGroup, selectedTeacher, selectedSubject])

  useEffect(() => {
    if (!institutionId || !selectedSession || !selectedGroup || !attendanceDate) {
      setRegister(null)
      return undefined
    }
    const controller = new AbortController()
    let active = true
    setLoadingRegister(true)
    setRegister(null)
    setSaveError('')
    loadAttendanceRegister(institutionId, {
      group: selectedGroup, session: selectedSession, period: selectedPeriod || null, date: attendanceDate,
    }, undefined, controller.signal).then(data => {
      if (active) setRegister(data)
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setSaveError(coreError(loadError, 'Unable to load the attendance register.'))
    }).finally(() => {
      if (active) setLoadingRegister(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [institutionId, selectedSession, selectedPeriod, selectedGroup, attendanceDate])

  useEffect(() => {
    if (!institutionId || !selectedGroup) {
      setHistory(null)
      return undefined
    }
    const controller = new AbortController()
    let active = true
    setLoadingHistory(true)
    setHistory(null)
    loadAttendanceHistory(institutionId, { group: selectedGroup, page: historyPage }, undefined, controller.signal).then(data => {
      if (active) setHistory(data)
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setSaveError(coreError(loadError, 'Unable to load attendance history.'))
    }).finally(() => {
      if (active) setLoadingHistory(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [institutionId, selectedGroup, historyPage, historyReload])

  function updateLearner(candidateId, update) {
    setRegister(previous => previous ? {
      ...previous,
      learners: previous.learners.map(learner => learner.candidate === candidateId ? { ...learner, ...update } : learner),
    } : previous)
  }

  async function submitRegister(event) {
    event.preventDefault()
    if (!register || isAdministrator) return
    const records = register.learners.filter(learner => learner.status).map(learner => ({
      candidate: learner.candidate,
      status: learner.status,
      note: learner.note || '',
    }))
    if (!records.length) {
      setSaveError(t('Choose a status for at least one learner before saving.', 'اختر حالة لمتعلم واحد على الأقل قبل الحفظ.'))
      return
    }
    setBusy(true)
    setSaveError('')
    setNotice('')
    try {
      const updated = await saveAttendanceRegister(institutionId, {
        group: selectedGroup,
        session: selectedSession,
        period: selectedPeriod || null,
        attendance_date: attendanceDate,
        records,
      })
      setRegister(updated)
      setNotice(t('Attendance register saved.', 'تم حفظ سجل الحضور.'))
      setHistoryPage(1)
      setHistoryReload(value => value + 1)
    } catch (saveFailure) {
      setSaveError(coreError(saveFailure))
    } finally {
      setBusy(false)
    }
  }

  const filteredPeriods = options?.periods || []
  const totalPages = history ? Math.max(1, Math.ceil(history.count / history.page_size)) : 1
  const summary = register?.summary
  const teacherOptions = [...new Map((options?.assignments || []).map(item => [item.teacher, item.teacher_name])).entries()]
  const subjectOptions = [...new Map((options?.assignments || []).map(item => [item.subject, item.subject_name])).entries()]
  const statusLabel = status => ({
    not_started: t('Not recorded', 'غير مسجل'),
    incomplete: t('Incomplete', 'غير مكتمل'),
    saved: t('Complete', 'مكتمل'),
    no_learners: t('No enrolled learners', 'لا يوجد متعلمون مسجلون'),
  })[status] || status
  const learnersTable = editable => <div className="academic-operations__table-wrap"><table className="academic-operations__table"><thead><tr><th>{t('Learner', 'المتعلم')}</th><th>{t('Status', 'الحالة')}</th><th>{t('Note (optional)', 'ملاحظة (اختياري)')}</th></tr></thead><tbody>
    {register.learners.map(learner => <tr key={learner.candidate}><th scope="row"><bdi>{learner.candidate_id}</bdi><span>{learner.name}</span></th><td>
      {editable
        ? <select aria-label={`${t('Attendance status for', 'حالة حضور')} ${learner.name}`} value={learner.status || ''} onChange={event => updateLearner(learner.candidate, { status: event.target.value || null })}>{!learner.record_id && <option value="">{t('Not recorded', 'غير مسجل')}</option>}{statuses.map(([value, en, ar]) => <option key={value} value={value}>{t(en, ar)}</option>)}</select>
        : <span>{learner.status ? t(...(statuses.find(([value]) => value === learner.status)?.slice(1) || [learner.status, learner.status])) : t('Not recorded', 'غير مسجل')}</span>}
    </td><td>{editable
      ? <input aria-label={`${t('Note for', 'ملاحظة لـ')} ${learner.name}`} maxLength={500} value={learner.note || ''} onChange={event => updateLearner(learner.candidate, { note: event.target.value })} />
      : learner.note || '—'}
    </td></tr>)}
  </tbody></table></div>

  return <section className={`academic-operations${!isAdministrator ? ' teacher-mobile-operations' : ''}`}>
    <header className="workspace-page-heading academic-operations__heading">
      <div><span className="workspace-overline">{t('ACADEMIC OPERATIONS', 'العمليات الأكاديمية')}</span><h1>{t('Attendance', 'الحضور')}</h1>
        <p>{isAdministrator
          ? t('Review institution-wide register completion and attendance. Teachers remain responsible for recording class registers.', 'راجع اكتمال السجلات والحضور على مستوى المؤسسة. يتولى المعلمون تسجيل حضور فصولهم.')
          : t('Record attendance for currently enrolled learners and review your assigned classes’ attendance history.', 'سجّل حضور المتعلمين المسجلين وراجع سجل الحضور للفصول المكلف بها.')}</p>
      </div>
      <label>{t('Academic session', 'الجلسة الأكاديمية')}<select value={selectedSession} onChange={event => { setSelectedSession(event.target.value); setSelectedPeriod('') }} disabled={loadingOptions || !options?.sessions.length}>
        <option value="">{t('Choose a session', 'اختر جلسة')}</option>{options?.sessions.map(session => <option key={session.id} value={session.id}>{session.name}</option>)}
      </select></label>
      <label>{t('Academic period', 'الفترة الأكاديمية')}<select value={selectedPeriod} onChange={event => setSelectedPeriod(event.target.value)} disabled={!filteredPeriods.length}>
        <option value="">{t('Whole session', 'الجلسة كاملة')}</option>{filteredPeriods.map(period => <option key={period.id} value={period.id}>{period.name}</option>)}
      </select></label>
      <label>{t('Class / cohort', 'الفصل أو المجموعة')}<select value={selectedGroup} onChange={event => { setSelectedGroup(event.target.value); setHistoryPage(1) }} disabled={loadingOptions || !options?.groups.length}>
        <option value="">{isAdministrator ? t('All classes', 'كل الفصول') : t('Choose a class', 'اختر فصلًا')}</option>{options?.groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
      </select></label>
      <label>{t('Attendance date', 'تاريخ الحضور')}<input type="date" value={attendanceDate} onChange={event => setAttendanceDate(event.target.value)} disabled={!attendanceDate} /></label>
      {isAdministrator && <>
        <label>{t('Assigned teacher', 'المعلم المكلف')}<select value={selectedTeacher} onChange={event => setSelectedTeacher(event.target.value)} disabled={!teacherOptions.length}>
          <option value="">{t('All teachers', 'كل المعلمين')}</option>{teacherOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></label>
        <label>{t('Subject assignment', 'تكليف المادة')}<select value={selectedSubject} onChange={event => setSelectedSubject(event.target.value)} disabled={!subjectOptions.length}>
          <option value="">{t('All subjects', 'كل المواد')}</option>{subjectOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></label>
      </>}
    </header>
    <p className="academic-operations__message">{isAdministrator
      ? t('Attendance is historical data and is not deletable from this oversight view. Teachers maintain the authoritative class registers.', 'الحضور بيانات تاريخية ولا يمكن حذفها من شاشة المتابعة. يتولى المعلمون إدارة سجلات الفصول المعتمدة.')
      : t('Attendance records are retained as academic history. Correct an existing register by saving its updated statuses; deletion is not available.', 'يُحتفظ بسجلات الحضور ضمن التاريخ الأكاديمي. صحح السجل بحفظ الحالات المحدّثة؛ ولا يتاح حذف السجلات.')}</p>

    {error && <div className="academic-operations__message is-error" role="alert">{error}</div>}
    {saveError && <div className="academic-operations__message is-error" role="alert">{saveError}</div>}
    {notice && <div className="academic-operations__message is-success" role="status">{notice}</div>}
    {loadingOptions && <p className="academic-operations__message" role="status">{t('Loading attendance options…', 'جارٍ تحميل خيارات الحضور…')}</p>}
    {!loadingOptions && !error && !selectedSession && <section className="academic-operations__empty"><h2>{t('Set up an academic session first', 'أعدّ جلسة أكاديمية أولًا')}</h2><p>{t('Attendance records belong to an academic session. Create or activate one in Academic Sessions to begin.', 'ترتبط سجلات الحضور بجلسة أكاديمية. أنشئ جلسة أو فعّلها من صفحة الجلسات الأكاديمية للبدء.')}</p></section>}
    {!loadingOptions && !error && selectedSession && !selectedGroup && !isAdministrator && !options?.groups.length && <section className="academic-operations__empty"><h2>{t('No classes are available', 'لا توجد فصول متاحة')}</h2><p>{t('Your account has no assigned classes for attendance. Ask your institution administrator to review your teaching assignments.', 'لا توجد فصول مكلف بها حسابك لتسجيل الحضور. اطلب من مدير المؤسسة مراجعة تكليفاتك.')}</p></section>}

    {!loadingOptions && !error && selectedSession && !selectedGroup && !isAdministrator && !!options?.groups.length && <p role="status">{t('Choose a class to open its attendance register.', 'اختر فصلًا لفتح سجل حضوره.')}</p>}
    {isAdministrator && <section className="academic-operations__history" aria-labelledby="attendance-oversight-heading">
      <header><div><h2 id="attendance-oversight-heading">{t('Institution attendance oversight', 'متابعة حضور المؤسسة')}</h2>
        <p>{t('Register completion for the selected date. Teacher and subject filters scope classes by current assignment; attendance remains recorded per class and date.', 'اكتمال السجلات في التاريخ المحدد. تحدد مرشحات المعلم والمادة الفصول حسب التكليف الحالي؛ ويظل الحضور مسجلًا حسب الفصل والتاريخ.')}</p></div></header>
      {loadingOverview && <p role="status">{t('Loading institution attendance…', 'جارٍ تحميل حضور المؤسسة…')}</p>}
      {!loadingOverview && overview && !overview.groups.length && <div className="academic-operations__empty"><p>{t('No classes match these attendance filters.', 'لا توجد فصول تطابق مرشحات الحضور.')}</p></div>}
      {!loadingOverview && !!overview?.groups.length && <div className="academic-operations__table-wrap"><table className="academic-operations__table"><thead><tr>
        <th>{t('Class', 'الفصل')}</th><th>{t('Register', 'السجل')}</th><th>{t('Enrolled', 'المسجلون')}</th><th>{t('Recorded', 'المسجل')}</th><th>{t('Absent', 'غائب')}</th><th>{t('Unrecorded', 'غير مسجل')}</th><th>{t('Attendance rate', 'نسبة الحضور')}</th>
      </tr></thead><tbody>{overview.groups.map(group => <tr key={group.group}>
        <th scope="row"><button type="button" className="workspace-text-button" onClick={() => setSelectedGroup(String(group.group))}>{group.group_name}</button></th>
        <td>{statusLabel(group.register_status)}</td><td>{group.enrolled}</td><td>{group.recorded}</td><td>{group.absent}</td><td>{group.unrecorded}</td><td>{group.attendance_rate == null ? '—' : `${group.attendance_rate}%`}</td>
      </tr>)}</tbody></table></div>}
      {overview?.summary && <p className="academic-operations__message" role="status">{t('Institution total', 'إجمالي المؤسسة')}: {overview.summary.recorded} / {overview.summary.enrolled} {t('recorded', 'مسجل')} · {overview.summary.absent} {t('absent', 'غائب')} · {overview.summary.unrecorded} {t('unrecorded', 'غير مسجل')}</p>}
    </section>}

    {selectedGroup && selectedSession && <section className="academic-operations__register" aria-labelledby="attendance-register-heading">
      <header><div><h2 id="attendance-register-heading">{t('Daily register', 'سجل اليوم')}</h2><p>{register?.group_name} · {attendanceDate}</p></div>
        {summary && <div className="academic-operations__summary" aria-label={t('Attendance summary', 'ملخص الحضور')}>
          <span>{t('Present', 'حاضر')} <strong>{summary.present}</strong></span>
          <span>{t('Late', 'متأخر')} <strong>{summary.late}</strong></span>
          <span>{t('Absent', 'غائب')} <strong>{summary.absent}</strong></span>
          <span>{t('Unrecorded', 'غير مسجل')} <strong>{summary.unrecorded}</strong></span>
          <span>{t('Rate', 'النسبة')} <strong>{summary.attendance_rate == null ? '—' : `${summary.attendance_rate}%`}</strong></span>
        </div>}
      </header>
      {loadingRegister && <p role="status">{t('Loading register…', 'جارٍ تحميل السجل…')}</p>}
      {!loadingRegister && register && (isAdministrator ? <div>
        {!register.learners.length ? <div className="academic-operations__empty"><h3>{t('No eligible learners for this date', 'لا يوجد متعلمون مؤهلون لهذا التاريخ')}</h3></div> : learnersTable(false)}
      </div> : <form onSubmit={submitRegister}>
        {!register.learners.length ? <div className="academic-operations__empty"><h3>{t('No eligible learners for this date', 'لا يوجد متعلمون مؤهلون لهذا التاريخ')}</h3><p>{t('Check the class enrolments and academic period before recording attendance.', 'تحقق من تسجيلات الفصل والفترة الأكاديمية قبل تسجيل الحضور.')}</p></div>
          : learnersTable(true)}
        <div className="academic-operations__actions"><button type="submit" disabled={busy || loadingRegister || !register.learners.some(learner => learner.status)}>{busy ? t('Saving…', 'جارٍ الحفظ…') : t('Save attendance', 'حفظ الحضور')}</button></div>
      </form>)}
    </section>}

    {selectedGroup && <section className="academic-operations__history" aria-labelledby="attendance-history-heading">
      <header><div><h2 id="attendance-history-heading">{t('Attendance history', 'سجل الحضور')}</h2><p>{t('Saved records for the selected class.', 'السجلات المحفوظة للفصل المحدد.')}</p></div></header>
      {loadingHistory && <p role="status">{t('Loading history…', 'جارٍ تحميل السجل…')}</p>}
      {!loadingHistory && history && !history.results.length && <div className="academic-operations__empty"><p>{t('No attendance history for this class yet.', 'لا يوجد سجل حضور لهذا الفصل بعد.')}</p></div>}
      {!loadingHistory && !!history?.results.length && <>
        <div className="academic-operations__table-wrap"><table className="academic-operations__table"><thead><tr><th>{t('Date', 'التاريخ')}</th><th>{t('Learner', 'المتعلم')}</th><th>{t('Status', 'الحالة')}</th><th>{t('Period', 'الفترة')}</th><th>{t('Note', 'ملاحظة')}</th></tr></thead><tbody>
          {history.results.map(record => <tr key={record.id}><td>{record.attendance_date}</td><th scope="row"><bdi>{record.candidate_id}</bdi><span>{record.learner_name}</span></th><td><span className={`academic-operations__status academic-operations__status--${record.status}`}>{t(...(statuses.find(([key]) => key === record.status)?.slice(1) || [record.status, record.status]))}</span></td><td>{record.period_name || t('Whole session', 'الجلسة كاملة')}</td><td>{record.note || '—'}</td></tr>)}
        </tbody></table></div>
        <div className="academic-operations__pagination"><span>{history.count} {t('records', 'سجلات')}</span><button className="workspace-action" type="button" disabled={historyPage <= 1 || loadingHistory} onClick={() => setHistoryPage(value => value - 1)}>{t('Previous', 'السابق')}</button><span>{historyPage} / {totalPages}</span><button className="workspace-action" type="button" disabled={historyPage >= totalPages || loadingHistory} onClick={() => setHistoryPage(value => value + 1)}>{t('Next', 'التالي')}</button></div>
      </>}
    </section>}
  </section>
}

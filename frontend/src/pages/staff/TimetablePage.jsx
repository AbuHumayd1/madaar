import { useEffect, useMemo, useState } from 'react'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import {
  cancelTimetableSlot,
  createTimetable,
  createTimetableSlot,
  loadTimetableData,
  updateTimetable,
  updateTimetableSlot,
} from '../../services/academicOperations.js'
import { coreError } from './InstitutionCorePage.jsx'
import './academic-operations.css'

const days = [
  ['Monday', 'الاثنين'], ['Tuesday', 'الثلاثاء'], ['Wednesday', 'الأربعاء'], ['Thursday', 'الخميس'],
  ['Friday', 'الجمعة'], ['Saturday', 'السبت'], ['Sunday', 'الأحد'],
]

export default function TimetablePage() {
  const { currentWorkspace, currentRole } = useWorkspace()
  const { label: t } = useLanguageMode()
  const institutionId = currentWorkspace?.institution.id
  const canManage = ['platform_admin', 'institution_admin'].includes(currentRole)
  const [options, setOptions] = useState(null)
  const [timetables, setTimetables] = useState([])
  const [slots, setSlots] = useState([])
  const [selectedSession, setSelectedSession] = useState('')
  const [selectedPeriod, setSelectedPeriod] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [tableName, setTableName] = useState('')
  const [tableGroup, setTableGroup] = useState('')
  const [editingTimetable, setEditingTimetable] = useState(null)
  const [editingTimetableName, setEditingTimetableName] = useState('')
  const [editingSlot, setEditingSlot] = useState(null)
  const [slotForm, setSlotForm] = useState({
    timetable: '', assignment: '', day_of_week: '0', start_time: '', end_time: '', room: '',
  })

  useEffect(() => {
    if (!institutionId) return undefined
    const controller = new AbortController()
    let active = true
    setLoading(true)
    setError('')
    loadTimetableData(institutionId, selectedSession || null, undefined, controller.signal).then(data => {
      if (!active) return
      setOptions(data.options)
      setTimetables(data.timetables)
      setSlots(data.slots)
      const sessionId = selectedSession || data.options.session || ''
      setSelectedSession(String(sessionId))
      setSelectedPeriod(previous => {
        const valid = data.options.periods.some(period => String(period.id) === previous)
        return valid ? previous : String(data.options.period || '')
      })
      setTableGroup(previous => data.options.groups.some(group => String(group.id) === previous)
        ? previous : String(data.options.groups[0]?.id || ''))
      setSlotForm(previous => ({
        ...previous,
        timetable: data.timetables.some(item => String(item.id) === previous.timetable)
          ? previous.timetable : String(data.timetables[0]?.id || ''),
      }))
    }).catch(loadError => {
      if (active && loadError.name !== 'AbortError') setError(coreError(loadError, 'Unable to load the timetable.'))
    }).finally(() => {
      if (active) setLoading(false)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [institutionId, selectedSession, refreshKey])

  const visibleTimetables = useMemo(
    () => timetables.filter(item => {
      const periodId = String(item.period ?? '')
      return selectedPeriod ? !periodId || periodId === selectedPeriod : !periodId
    }),
    [timetables, selectedPeriod],
  )
  const visibleIds = new Set(visibleTimetables.map(item => String(item.id)))
  const visibleSlots = slots.filter(slot => visibleIds.has(String(slot.timetable)))
  const selectedTable = visibleTimetables.find(item => String(item.id) === slotForm.timetable)
  const applicableAssignments = (options?.assignments || []).filter(assignment => (
    selectedTable && String(assignment.group) === String(selectedTable.group) &&
    String(assignment.period ?? '') === String(selectedTable.period ?? '')
  ))

  useEffect(() => {
    if (!visibleTimetables.some(item => String(item.id) === slotForm.timetable)) {
      setSlotForm(previous => ({ ...previous, timetable: String(visibleTimetables[0]?.id || ''), assignment: '' }))
    }
  }, [visibleTimetables, slotForm.timetable])

  async function submitTable(event) {
    event.preventDefault()
    setBusy(true)
    setActionError('')
    try {
      const created = await createTimetable(institutionId, {
        name: tableName.trim(), session: selectedSession, period: selectedPeriod || null, group: tableGroup,
      })
      setTableName('')
      setSlotForm(previous => ({ ...previous, timetable: String(created.id) }))
      setRefreshKey(value => value + 1)
    } catch (saveError) {
      setActionError(coreError(saveError))
    } finally {
      setBusy(false)
    }
  }

  async function submitSlot(event) {
    event.preventDefault()
    const assignment = applicableAssignments.find(item => String(item.id) === slotForm.assignment)
    if (!assignment) {
      setActionError(t('Choose a teacher assignment for this class.', 'اختر تكليف معلم لهذا الفصل.'))
      return
    }
    setBusy(true)
    setActionError('')
    try {
      const values = {
        timetable: slotForm.timetable,
        subject: assignment.subject,
        teacher: assignment.teacher,
        day_of_week: slotForm.day_of_week,
        start_time: slotForm.start_time,
        end_time: slotForm.end_time,
        room: slotForm.room.trim(),
      }
      if (editingSlot) await updateTimetableSlot(institutionId, editingSlot.id, values)
      else await createTimetableSlot(institutionId, values)
      setEditingSlot(null)
      setSlotForm(previous => ({ ...previous, assignment: '', start_time: '', end_time: '', room: '' }))
      setRefreshKey(value => value + 1)
    } catch (saveError) {
      setActionError(coreError(saveError))
    } finally {
      setBusy(false)
    }
  }

  async function saveTimetable(event) {
    event.preventDefault()
    if (!editingTimetable) return
    setBusy(true)
    setActionError('')
    try {
      await updateTimetable(institutionId, editingTimetable.id, { name: editingTimetableName.trim() })
      setEditingTimetable(null)
      setRefreshKey(value => value + 1)
    } catch (saveError) {
      setActionError(coreError(saveError))
    } finally {
      setBusy(false)
    }
  }

  async function toggleTimetable(item) {
    setBusy(true)
    setActionError('')
    try {
      await updateTimetable(institutionId, item.id, { is_active: !item.is_active })
      setRefreshKey(value => value + 1)
    } catch (saveError) {
      setActionError(coreError(saveError))
    } finally {
      setBusy(false)
    }
  }

  function startEditSlot(slot) {
    const timetable = timetables.find(item => String(item.id) === String(slot.timetable))
    const assignment = options?.assignments.find(item => (
      timetable &&
      String(item.group) === String(timetable.group) &&
      String(item.period ?? '') === String(timetable.period ?? '') &&
      String(item.teacher) === String(slot.teacher) &&
      String(item.subject) === String(slot.subject)
    ))
    if (!assignment) {
      setActionError(t('The original teacher assignment is no longer active. Cancel this lesson and create a replacement from a current assignment.', 'لم يعد تكليف المعلم الأصلي نشطًا. ألغِ هذه الحصة وأنشئ بديلًا من تكليف حالي.'))
      return
    }
    setEditingSlot(slot)
    setSlotForm({
      timetable: String(slot.timetable),
      assignment: String(assignment.id),
      day_of_week: String(slot.day_of_week),
      start_time: slot.start_time,
      end_time: slot.end_time,
      room: slot.room || '',
    })
  }

  async function cancelSlot(slotId) {
    if (!window.confirm(t('Cancel this lesson? The cancelled record will remain in timetable history.', 'هل تريد إلغاء هذه الحصة؟ سيبقى سجل الحصة الملغاة ضمن تاريخ الجدول.'))) return
    setBusy(true)
    setActionError('')
    try {
      await cancelTimetableSlot(institutionId, slotId)
      setRefreshKey(value => value + 1)
    } catch (saveError) {
      setActionError(coreError(saveError))
    } finally {
      setBusy(false)
    }
  }

  return <section className={`academic-operations${currentRole === 'teacher' ? ' teacher-mobile-operations' : ''}`}>
    <header className="workspace-page-heading academic-operations__heading">
      <div><span className="workspace-overline">{t('ACADEMIC OPERATIONS', 'العمليات الأكاديمية')}</span><h1>{t('Timetable', 'الجدول الدراسي')}</h1>
        <p>{t('Build a reliable weekly schedule from your academic sessions, classes, subjects and teacher assignments.', 'أنشئ جدولًا أسبوعيًا موثوقًا بالاستناد إلى الجلسات الأكاديمية والفصول والمواد وتكليفات المعلمين.')}</p>
      </div>
      <label>{t('Academic session', 'الجلسة الأكاديمية')}<select value={selectedSession} onChange={event => setSelectedSession(event.target.value)} disabled={loading || !options?.sessions.length}>
        <option value="">{t('Choose a session', 'اختر جلسة')}</option>{options?.sessions.map(session => <option key={session.id} value={session.id}>{session.name}</option>)}
      </select></label>
      <label>{t('Academic period', 'الفترة الأكاديمية')}<select value={selectedPeriod} onChange={event => setSelectedPeriod(event.target.value)} disabled={!options?.periods.length}>
        <option value="">{t('Whole session', 'الجلسة كاملة')}</option>{options?.periods.map(period => <option key={period.id} value={period.id}>{period.name}</option>)}
      </select></label>
    </header>

    {error && <div className="academic-operations__message is-error" role="alert">{error}<button className="workspace-action" type="button" onClick={() => setRefreshKey(value => value + 1)}>{t('Try again', 'حاول مجددًا')}</button></div>}
    {actionError && <div className="academic-operations__message is-error" role="alert">{actionError}</div>}
    <p className="academic-operations__message">{t('Timetables and cancelled lessons are retained for academic history. Edit or deactivate schedules; cancel individual lessons instead of deleting records.', 'يُحتفظ بالجداول والحصص الملغاة للسجل الأكاديمي. عدّل الجداول أو أوقف تفعيلها، وألغِ الحصص بدلًا من حذف السجلات.')}</p>
    {loading && <p className="academic-operations__message" role="status">{t('Loading timetable…', 'جارٍ تحميل الجدول…')}</p>}
    {!loading && !error && !selectedSession && <section className="academic-operations__empty"><h2>{t('Set up an academic session first', 'أعدّ جلسة أكاديمية أولًا')}</h2><p>{t('Timetables are attached to a session. Create or activate one in Academic Sessions to begin.', 'ترتبط الجداول بجلسة أكاديمية. أنشئ جلسة أو فعّلها من صفحة الجلسات الأكاديمية للبدء.')}</p></section>}

    {!loading && !error && !!selectedSession && <>
      {canManage && <div className="academic-operations__forms">
        <form className="academic-operations__form" onSubmit={submitTable}>
          <h2>{t('Create a class timetable', 'إنشاء جدول للفصل')}</h2>
          <label>{t('Timetable name', 'اسم الجدول')}<input required maxLength={160} value={tableName} onChange={event => setTableName(event.target.value)} /></label>
          <label>{t('Class / cohort', 'الفصل أو المجموعة')}<select required value={tableGroup} onChange={event => setTableGroup(event.target.value)}><option value="">{t('Choose a class', 'اختر فصلًا')}</option>{options?.groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}</select></label>
          <button type="submit" disabled={busy || !tableGroup}>{t('Create timetable', 'إنشاء الجدول')}</button>
        </form>

        <form className="academic-operations__form" onSubmit={submitSlot}>
          <h2>{editingSlot ? t('Edit lesson', 'تعديل الحصة') : t('Add a lesson', 'إضافة حصة')}</h2>
          <label>{t('Class timetable', 'جدول الفصل')}<select required value={slotForm.timetable} onChange={event => setSlotForm({ ...slotForm, timetable: event.target.value, assignment: '' })}><option value="">{t('Choose a timetable', 'اختر جدولًا')}</option>{visibleTimetables.map(item => <option value={item.id} key={item.id}>{item.group_name} · {item.name}</option>)}</select></label>
          <label>{t('Teacher assignment', 'تكليف المعلم')}<select required value={slotForm.assignment} onChange={event => setSlotForm({ ...slotForm, assignment: event.target.value })}><option value="">{t('Choose an assignment', 'اختر تكليفًا')}</option>{applicableAssignments.map(item => <option value={item.id} key={item.id}>{item.subject_name} · {item.teacher_name}</option>)}</select></label>
          <label>{t('Day', 'اليوم')}<select value={slotForm.day_of_week} onChange={event => setSlotForm({ ...slotForm, day_of_week: event.target.value })}>{days.map(([en, ar], index) => <option key={en} value={index}>{t(en, ar)}</option>)}</select></label>
          <label>{t('Start time', 'وقت البداية')}<input type="time" required value={slotForm.start_time} onChange={event => setSlotForm({ ...slotForm, start_time: event.target.value })} /></label>
          <label>{t('End time', 'وقت النهاية')}<input type="time" required value={slotForm.end_time} onChange={event => setSlotForm({ ...slotForm, end_time: event.target.value })} /></label>
          <label>{t('Room (optional)', 'القاعة (اختياري)')}<input maxLength={100} value={slotForm.room} onChange={event => setSlotForm({ ...slotForm, room: event.target.value })} /></label>
          <button type="submit" disabled={busy || !selectedTable?.is_active || !applicableAssignments.length}>{editingSlot ? t('Save changes', 'حفظ التغييرات') : t('Add lesson', 'إضافة الحصة')}</button>
          {editingSlot && <button className="workspace-action" type="button" disabled={busy} onClick={() => setEditingSlot(null)}>{t('Cancel edit', 'إلغاء التعديل')}</button>}
          {selectedTable && !selectedTable.is_active && <p>{t('Reactivate this timetable before adding lessons.', 'أعد تفعيل هذا الجدول قبل إضافة حصص.')}</p>}
          {selectedTable && !applicableAssignments.length && <p>{t('No active teacher assignment matches this class and period.', 'لا يوجد تكليف معلم نشط يطابق هذا الفصل والفترة.')}</p>}
        </form>
      </div>}

      <section className="academic-operations__schedule" aria-labelledby="schedule-heading">
        <header><div><h2 id="schedule-heading">{t('Weekly schedule', 'الجدول الأسبوعي')}</h2><p>{t('Scheduled lessons are checked against teacher and room conflicts.', 'يُتحقق من تعارضات المعلمين والقاعات عند جدولة الحصص.')}</p></div></header>
        {!visibleTimetables.length
          ? <div className="academic-operations__empty"><h3>{t('No timetables for this period yet', 'لا توجد جداول لهذه الفترة بعد')} </h3><p>{canManage ? t('Create a class timetable, then add lessons from verified teacher assignments.', 'أنشئ جدولًا للفصل ثم أضف الحصص من تكليفات المعلمين المعتمدة.') : t('Your institution administrator can create class timetables.', 'يمكن لمدير المؤسسة إنشاء جداول الفصول.')}</p></div>
          : <div className="academic-operations__records">{visibleTimetables.map(item => {
            const rows = visibleSlots.filter(slot => String(slot.timetable) === String(item.id))
            return <article className="academic-operations__record" key={item.id}>
              <header><div><h3>{item.group_name}</h3><p>{item.name}{item.period_name ? ` · ${item.period_name}` : ''}{!item.is_active && ` · ${t('Inactive', 'غير نشط')}`}</p></div><span className="academic-operations__badge">{rows.length} {t('lessons', 'حصص')}</span></header>
              {canManage && <div className="academic-operations__actions">
                <button className="workspace-action" type="button" disabled={busy} onClick={() => { setEditingTimetable(item); setEditingTimetableName(item.name) }}>{t('Edit timetable', 'تعديل الجدول')}</button>
                <button className="workspace-action" type="button" disabled={busy} onClick={() => toggleTimetable(item)}>{item.is_active ? t('Deactivate timetable', 'إيقاف الجدول') : t('Reactivate timetable', 'إعادة تفعيل الجدول')}</button>
              </div>}
              {editingTimetable?.id === item.id && <form className="academic-operations__actions" onSubmit={saveTimetable}>
                <label>{t('Timetable name', 'اسم الجدول')}<input required maxLength={160} value={editingTimetableName} onChange={event => setEditingTimetableName(event.target.value)} /></label>
                <button type="submit" disabled={busy}>{t('Save changes', 'حفظ التغييرات')}</button>
                <button type="button" className="workspace-action" disabled={busy} onClick={() => setEditingTimetable(null)}>{t('Cancel', 'إلغاء')}</button>
              </form>}
              {!rows.length ? <p>{t('No lessons have been added to this timetable.', 'لم تُضف حصص إلى هذا الجدول.')}</p>
                : <ul>{rows.map(slot => <li key={slot.id}><div><strong>{t(...days[slot.day_of_week])} · {slot.start_time.slice(0, 5)}–{slot.end_time.slice(0, 5)}</strong><span>{slot.subject_name} · {slot.teacher_name}{slot.room ? ` · ${slot.room}` : ''}</span></div>{canManage && <div className="academic-operations__actions"><button className="workspace-action" type="button" disabled={busy} onClick={() => startEditSlot(slot)}>{t('Edit lesson', 'تعديل الحصة')}</button><button className="workspace-action" type="button" disabled={busy} onClick={() => cancelSlot(slot.id)}>{t('Cancel lesson', 'إلغاء الحصة')}</button></div>}</li>)}</ul>}
            </article>
          })}</div>}
      </section>
    </>}
  </section>
}

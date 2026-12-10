import { staffApiFetch } from './api.js'

const root = 'academic-operations/'

function scopedQuery(institutionId, values = {}) {
  const query = new URLSearchParams({ institution: String(institutionId) })
  for (const [key, value] of Object.entries(values)) {
    if (value !== '' && value != null) query.set(key, String(value))
  }
  return query.toString()
}

function assertTenant(row, institutionId) {
  if (String(row?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  return row
}

async function listAll(path, institutionId, filters, request, signal) {
  const rows = []
  let page = 1
  while (true) {
    const data = await request(`${root}${path}?${scopedQuery(institutionId, { ...filters, page })}`, { signal })
    const pageRows = Array.isArray(data) ? data : data?.results
    if (!Array.isArray(pageRows)) throw new Error('Academic operations could not be confirmed.')
    rows.push(...pageRows.map(row => assertTenant(row, institutionId)))
    if (!data?.next) return rows
    const nextPage = new URL(data.next, 'http://localhost').searchParams.get('page')
    if (!nextPage || !/^\d+$/.test(nextPage) || Number(nextPage) <= page) {
      throw new Error('Academic operations returned an invalid page link.')
    }
    page = Number(nextPage)
  }
}

export async function loadOperationsOptions(institutionId, module, sessionId, request = staffApiFetch, signal) {
  const data = await request(`${root}options/?${scopedQuery(institutionId, { module, session: sessionId })}`, { signal })
  if (String(data?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  if (!Array.isArray(data.sessions) || !Array.isArray(data.periods) ||
      !Array.isArray(data.groups) || !Array.isArray(data.assignments)) {
    throw new Error('Academic operations options could not be confirmed.')
  }
  return data
}

export async function loadTimetableData(institutionId, sessionId, request = staffApiFetch, signal) {
  const options = await loadOperationsOptions(institutionId, 'timetable', sessionId, request, signal)
  const activeSession = sessionId || options.session
  if (!activeSession) return { options, timetables: [], slots: [] }
  const filters = { session: activeSession }
  const [timetables, slots] = await Promise.all([
    listAll('timetables/', institutionId, filters, request, signal),
    listAll('slots/', institutionId, filters, request, signal),
  ])
  return { options, timetables, slots }
}

export function createTimetable(institutionId, values, request = staffApiFetch) {
  return request(`${root}timetables/?institution=${institutionId}`, {
    method: 'POST',
    body: { ...values, session: Number(values.session), group: Number(values.group), period: values.period ? Number(values.period) : null },
  }).then(data => assertTenant(data, institutionId))
}

export function updateTimetable(institutionId, timetableId, values, request = staffApiFetch) {
  return request(`${root}timetables/${timetableId}/?institution=${institutionId}`, {
    method: 'PATCH',
    body: values,
  })
}

export function createTimetableSlot(institutionId, values, request = staffApiFetch) {
  return request(`${root}slots/?institution=${institutionId}`, {
    method: 'POST',
    body: {
      ...values,
      timetable: Number(values.timetable),
      subject: Number(values.subject),
      teacher: Number(values.teacher),
      day_of_week: Number(values.day_of_week),
    },
  }).then(data => assertTenant(data, institutionId))
}

export function updateTimetableSlot(institutionId, slotId, values, request = staffApiFetch) {
  return request(`${root}slots/${slotId}/?institution=${institutionId}`, {
    method: 'PATCH',
    body: values,
  })
}

export function cancelTimetableSlot(institutionId, slotId, request = staffApiFetch) {
  return request(`${root}slots/${slotId}/?institution=${institutionId}`, {
    method: 'PATCH',
    body: { status: 'cancelled' },
  }).then(data => assertTenant(data, institutionId))
}

export async function loadAttendanceRegister(institutionId, filters, request = staffApiFetch, signal) {
  const data = await request(`${root}attendance/register/?${scopedQuery(institutionId, filters)}`, { signal })
  if (String(data?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  if (!Array.isArray(data.learners)) {
    throw new Error('Attendance register could not be confirmed.')
  }
  return data
}

export async function saveAttendanceRegister(institutionId, values, request = staffApiFetch) {
  const data = await request(`${root}attendance/register/?institution=${institutionId}`, {
    method: 'POST',
    body: {
      ...values,
      group: Number(values.group),
      session: Number(values.session),
      period: values.period ? Number(values.period) : null,
    },
  })
  if (String(data?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  if (!Array.isArray(data.learners)) {
    throw new Error('Saved attendance could not be confirmed.')
  }
  return data
}

export async function loadAttendanceHistory(institutionId, filters, request = staffApiFetch, signal) {
  const data = await request(`${root}attendance/history/?${scopedQuery(institutionId, filters)}`, { signal })
  if (!Array.isArray(data?.results) || !Number.isInteger(data.count)) {
    throw new Error('Attendance history could not be confirmed.')
  }
  return data
}

export async function loadAttendanceOverview(institutionId, filters, request = staffApiFetch, signal) {
  const data = await request(`${root}attendance/overview/?${scopedQuery(institutionId, filters)}`, { signal })
  if (String(data?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  if (!Array.isArray(data.groups) || (data.summary != null && typeof data.summary !== 'object')) {
    throw new Error('Attendance overview could not be confirmed.')
  }
  return data
}

export async function loadOperationsDashboard(institutionId, request = staffApiFetch, signal) {
  const data = await request(`${root}dashboard/?${scopedQuery(institutionId)}`, { signal })
  if (String(data?.institution) !== String(institutionId)) throw new Error('Workspace context changed.')
  if (!Array.isArray(data.lessons) || !Array.isArray(data.upcoming_assessments)) {
    throw new Error('Operations overview could not be confirmed.')
  }
  return data
}

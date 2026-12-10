import { staffApiFetch } from './api.js'

async function rows(path, institutionId, request, signal) {
  const data = await request(`institution-core/${path}/?institution=${institutionId}`, { signal })
  if (!Array.isArray(data) || data.some(row => String(row.institution) !== String(institutionId))) throw new Error('Class context could not be confirmed.')
  return data
}

export async function loadTeacherClasses(institutionId, request = staffApiFetch, signal) {
  const [classes, assignments, sessions, enrolments] = await Promise.all(
    ['classes', 'assignments', 'sessions', 'enrolments'].map(path => rows(path, institutionId, request, signal)),
  )
  const openSessions = new Map(sessions.filter(row => row.status !== 'closed').map(row => [row.id, row]))
  return classes.filter(group => group.is_active).flatMap(group => {
    const responsibilities = assignments.filter(row => row.is_active && row.group === group.id && openSessions.has(row.session))
    return [...new Set(responsibilities.map(row => row.session))].map(sessionId => {
      const matching = responsibilities.filter(row => row.session === sessionId)
      const learners = enrolments.filter(row => row.group === group.id && row.session === sessionId && row.status === 'active' && matching.some(assignment => assignment.period == null || assignment.period === row.period))
      return { group, session: openSessions.get(sessionId), assignments: matching, learnerCount: new Set(learners.map(row => row.candidate)).size }
    })
  })
}

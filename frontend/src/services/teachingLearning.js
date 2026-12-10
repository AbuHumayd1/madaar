import { staffApiFetch } from './api.js'

export function learningPath(institution, path, filters = {}) {
  const [pathname, search = ''] = path.split('?')
  const query = new URLSearchParams(search)
  query.set('institution', String(institution))
  for (const [key, value] of Object.entries(filters)) if (value !== '' && value != null) query.set(key, String(value))
  return `teaching-learning/${pathname}?${query}`
}

export async function learningList(institution, kind, allocation, request = staffApiFetch, signal) {
  const rows = []
  for (let page = 1; ; page++) {
    const data = await request(learningPath(institution, `${kind}/`, { allocation, page }), { signal })
    if (!Array.isArray(data.results)) throw new Error('Learning records could not be confirmed.')
    for (const row of data.results) {
      if (String(row.institution) !== String(institution) || String(row.allocation) !== String(allocation)) throw new Error('Workspace context changed.')
      rows.push(row)
    }
    if (!data.next) return rows
    if (page > 1000) throw new Error('Too many learning records. Refine the context.')
  }
}

export function learningRequest(institution, path, body, method = 'POST', request = staffApiFetch, signal) {
  return request(learningPath(institution, path), { method, ...(body === undefined ? {} : { body }), signal })
}

export function eligibleContexts(rows, filters) {
  return rows.filter(row => ['session', 'period', 'group', 'subject'].every(key =>
    !filters[key] || String(row[key] ?? 'session') === String(filters[key])))
}

export function learningError(error) {
  if (error.status === 409) return 'This record changed. Reload the records before editing again.'
  if (error.data && typeof error.data === 'object') return Object.entries(error.data).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(' ') : typeof value === 'object' ? JSON.stringify(value) : value}`).join(' ')
  return error.message || 'The request could not be completed.'
}

export function learningPayload(section, form, allocation, editing) {
  let body
  if (section === 'schemes') body = { title: form.title, items: form.items.map(item => ({
    ...(item.id ? { id: item.id } : {}), title: item.title, notes: item.notes || '',
    target_date: item.target_date || null, objectives: item.objectives,
  })) }
  else if (section === 'plans') body = {
    ...Object.fromEntries(['title', 'intended_date', 'learning_intentions', 'activities', 'resource_notes', 'assessment_approach', 'objectives'].map(key => [key, form[key]])),
    scheme_item: form.scheme_item ? Number(form.scheme_item) : null,
  }
  else if (section === 'deliveries') body = { delivery_date: form.delivery_date,
    start_time: form.start_time || null, end_time: form.end_time || null, notes: form.notes,
    reason: form.reason, objectives: form.objectives, plan: form.plan ? Number(form.plan) : null,
  }
  else throw new Error('Unknown learning workflow.')
  if (!editing) { body.allocation = allocation.id; if (form.teacher) body.teacher = Number(form.teacher) }
  else if (section !== 'deliveries') body.version = editing.version
  return body
}

export function learningActions(section, row) {
  if (!row.can_manage) return []
  if (section === 'deliveries') return row.effective ? ['correct', 'void'] : []
  if (row.status === 'draft') return ['edit', 'ready']
  return section === 'plans' && row.status === 'ready' && !row.has_next_revision ? ['revise'] : []
}

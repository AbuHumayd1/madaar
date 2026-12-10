export function attendanceClass(groups, previous, requested = '', administrator = false) {
  const valid = id => id && groups.some(group => String(group.id) === String(id))
  if (valid(previous)) return String(previous)
  if (valid(requested)) return String(requested)
  if (administrator) return ''
  return groups.length === 1 ? String(groups[0].id) : ''
}

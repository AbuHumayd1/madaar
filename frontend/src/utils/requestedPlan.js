export const workspacePlans = ['starter', 'growth', 'professional', 'enterprise']
export const planName = value => workspacePlans.includes(value) ? value[0].toUpperCase() + value.slice(1) : null
export function readRequestedPlan(search = '') {
  const values = new URLSearchParams(search).getAll('plan')
  return { plan: values.length === 1 && workspacePlans.includes(values[0]) ? values[0] : '', invalid: values.length > 0 && (values.length !== 1 || !workspacePlans.includes(values[0])) }
}
export function acquisitionSearch(search = '') {
  const { plan, invalid } = readRequestedPlan(search)
  return invalid ? '?plan=invalid' : plan ? `?plan=${plan}` : ''
}
export function planDestination(path, plan) {
  return `${path}${workspacePlans.includes(plan) ? `?plan=${plan}` : ''}`
}

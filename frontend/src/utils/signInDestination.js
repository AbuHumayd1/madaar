import { canAccessStaffCapability } from './staffCapabilities.js'
import { acquisitionSearch } from './requestedPlan.js'

// A persona is a destination preference, never an authorization grant.
export function preferredPortalDestination(persona, hasWorkspace, hasCandidate, isPlatformAdmin = false) {
  if (persona === 'platform') return isPlatformAdmin ? '/platform' : null
  if (persona === 'student' && hasCandidate) return '/student'
  if (persona === 'staff' && hasWorkspace) return isPlatformAdmin ? '/platform' : '/app'
  return null
}

const staffRoutes = { students: 'candidates', staff: 'memberships', classes: 'groups', subjects: 'subjects', questions: 'questions', exams: 'assessments', submissions: 'submissions', results: 'results', reports: 'reports', 'report-cards': 'report_cards', guardians: 'parent_portal', settings: 'institution_settings', academic: 'institution_settings', 'academic-periods': 'institution_settings', 'teacher-assignments': 'institution_settings', enrolments: 'institution_settings' }

export function signInDestination(user, workspaces, from, hasCandidateAccess = false, selectedRole = null, isPlatformAdmin = false) {
  const hasWorkspace = workspaces.length > 0
  const pathname = from?.pathname
  const safePath = typeof pathname === 'string' && !/[\\\s?#%]/.test(pathname)
    && !pathname.split('/').some(part => part === '.' || part === '..')
  if (user?.id && safePath && ['/guardian', '/guardian/join'].includes(pathname)) return pathname
  if (user?.is_guardian && !hasWorkspace && !isPlatformAdmin && !hasCandidateAccess) return '/guardian'
  if (user?.id && safePath && pathname === '/setup') return `/setup${acquisitionSearch(from?.search)}`
  if (user?.id && safePath && pathname === '/workspace') return '/workspace'
  if (user?.id && safePath && ['/checkout', '/checkout/return'].includes(pathname)) {
    const source = new URLSearchParams(from?.search)
    const query = new URLSearchParams()
    if (/^\d+$/.test(source.get('institution') || '')) query.set('institution', source.get('institution'))
    if (source.getAll('reference').length === 1 && /^[A-Za-z0-9_.:-]{1,100}$/.test(source.get('reference') || '')) query.set('reference', source.get('reference'))
    return `${pathname}${query.size ? `?${query}` : ''}`
  }
  if (isPlatformAdmin && safePath && /^\/platform(?:\/(?:clients(?:\/(?:new|\d+))?|exams|reports))?\/?$/.test(pathname)) return pathname
  if (isPlatformAdmin && !hasCandidateAccess && !pathname?.startsWith('/student') && !pathname?.startsWith('/app')) return '/platform'
  const staffMatch = safePath && pathname.match(/^\/app(?:\/([a-z-]+))?\/?$/)
  const role = selectedRole || (workspaces.length === 1 ? workspaces[0].role : null)
  const staffReturn = hasWorkspace && staffMatch && (!staffMatch[1] || canAccessStaffCapability(role, staffRoutes[staffMatch[1]]))
  const candidateReturn = safePath && hasCandidateAccess && /^\/student(?:\/(?:exams|results|report-cards|exam\/\d+))?\/?$/.test(pathname)
  const search = typeof from?.search === 'string' && from.search.startsWith('?') ? from.search : ''
  const hash = typeof from?.hash === 'string' && from.hash.startsWith('#') ? from.hash : ''
  if (staffReturn || candidateReturn) return `${pathname}${search}${hash}`
  if ((hasWorkspace || isPlatformAdmin) && hasCandidateAccess) return null
  return isPlatformAdmin ? '/platform' : hasWorkspace ? '/app' : hasCandidateAccess ? '/student' : null
}

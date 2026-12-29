const allWorkspaceRoles = new Set(['platform_admin', 'institution_admin', 'teacher', 'examiner'])
const administratorRoles = new Set(['platform_admin', 'institution_admin'])
const submissionRoles = new Set(['platform_admin', 'institution_admin', 'examiner'])
const operationsRoles = new Set([...administratorRoles, 'teacher'])

const capabilityRoles = {
  dashboard: allWorkspaceRoles,
  memberships: administratorRoles,
  institution_settings: administratorRoles,
  candidates: submissionRoles,
  groups: allWorkspaceRoles,
  subjects: allWorkspaceRoles,
  questions: allWorkspaceRoles,
  assessments: allWorkspaceRoles,
  submissions: submissionRoles,
  results: allWorkspaceRoles,
  reports: allWorkspaceRoles,
  report_cards: administratorRoles,
  parent_portal: operationsRoles,
  learner_intelligence: administratorRoles,
  timetable: operationsRoles,
  attendance: operationsRoles,
  operations: operationsRoles,
}

export function canAccessStaffCapability(role, capability) {
  return capabilityRoles[capability]?.has(role) ?? false
}

export function examWorkflowActions(role, exam) {
  if (!allWorkspaceRoles.has(role)) return []
  const admin = administratorRoles.has(role)
  if (exam.status === 'draft' && !exam.has_attempt_history) return ['edit', 'delete', ...(exam.question_count > 0 ? ['submit-review'] : [])]
  if (exam.status === 'review') return [...(submissionRoles.has(role) ? ['request-changes'] : []), ...(admin ? ['approve'] : [])]
  if (exam.status === 'approved' && admin) return [...(exam.start_at && exam.end_at && (exam.candidate_access !== 'assigned_group' || exam.group) ? ['schedule'] : []), ...(!exam.has_attempt_history ? ['reopen'] : []), 'archive']
  if (exam.status === 'scheduled' && admin) return ['archive']
  return []
}
export function canManageQuickAccess(role) { return administratorRoles.has(role) }

export const managedCapabilities = new Set(['dashboard', 'assessments', 'candidates', 'submissions', 'results', 'reports'])
export function canAccessWorkspaceCapability(role, capability, workspaceMode) {
  if (role === 'platform_admin' && capability === 'subjects') return true
  return canAccessStaffCapability(role, capability) && (workspaceMode !== 'managed_exam' || managedCapabilities.has(capability))
}
export function canPrepareWorkspace(role, workspaceMode) {
  return role === 'platform_admin' || workspaceMode !== 'managed_exam'
}

export function questionWorkflowActions({role, userId, institutionId, workspaceMode}, question) {
  if (!allWorkspaceRoles.has(role) || !canPrepareWorkspace(role, workspaceMode) || !institutionId ||
      String(question.institution) !== String(institutionId)) return []
  const admin = administratorRoles.has(role)
  if (question.status === 'draft') return admin || (userId != null && String(question.created_by) === String(userId)) ? ['submit-for-review'] : []
  if (question.status === 'review') return [...(submissionRoles.has(role) ? ['request-changes'] : []), ...(admin ? ['approve'] : [])]
  if (question.status === 'approved' && admin) return ['archive']
  return []
}

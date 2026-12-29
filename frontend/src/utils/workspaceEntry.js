import { subscriptionPath } from '../services/subscriptions.js'

const pendingSubscriptionStatuses = ['pending_checkout', 'payment_pending']

export function workspaceEntryDestination(user, workspace) {
  if (!user) return '/signin'
  if (workspace.isPlatformAdmin) return '/platform'
  if (workspace.workspaces.length === 0) return user.is_guardian ? '/guardian' : '/setup'
  if (!workspace.currentWorkspace) return '/app'

  const { institution } = workspace.currentWorkspace
  const access = institution.access
  if (access?.capabilities?.institution_core?.allowed === true) return '/app'
  if (access?.state === 'pending' || pendingSubscriptionStatuses.includes(access?.subscription?.status)) {
    return subscriptionPath(institution.id)
  }
  return '/app'
}

import { Navigate, useLocation } from 'react-router-dom'
import LoadingState from './LoadingState.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { workspaceEntryDestination } from '../../utils/workspaceEntry.js'

export default function WorkspaceEntry() {
  const { user, loading: authLoading } = useAuth()
  const workspace = useWorkspace()
  const location = useLocation()

  if (authLoading) return <LoadingState label="Checking your session" />
  if (!user) return <Navigate to="/signin" replace state={{ from: location }} />
  if (workspace.loading) return <LoadingState label="Checking your workspace access" />
  if (workspace.error || workspace.accessState === 'error') {
    return <main className="workspace-access"><section className="workspace-access__card" role="alert">
      <h1>Workspace access could not be checked</h1>
      <p>Check your connection, then try again.</p>
      <button className="button button--primary" type="button" onClick={workspace.retry}>Try again</button>
    </section></main>
  }

  return <Navigate to={workspaceEntryDestination(user, workspace)} replace />
}

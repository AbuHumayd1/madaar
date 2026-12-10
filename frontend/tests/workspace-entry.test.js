import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
import { workspaceEntryDestination } from '../src/utils/workspaceEntry.js'
import { signInDestination } from '../src/utils/signInDestination.js'

const user = { id: 8, email: 'workspace@example.test' }
const institutionWorkspace = access => ({
  institution: { id: 6, access },
  role: 'institution_admin',
})
const workspaceState = (workspaces, currentWorkspace = workspaces[0] || null, extra = {}) => ({
  workspaces,
  currentWorkspace,
  isPlatformAdmin: false,
  ...extra,
})

test('workspace entry sends anonymous visitors to sign-in and preserves the return through authentication', () => {
  assert.equal(workspaceEntryDestination(null, workspaceState([])), '/signin')
  assert.equal(signInDestination(user, [], { pathname: '/workspace' }), '/workspace')
})

test('authenticated users without a workspace continue to institution setup', () => {
  assert.equal(workspaceEntryDestination(user, workspaceState([])), '/setup')
})

test('pending or unpaid access goes to institution checkout, not based on requested_plan', () => {
  const pending = institutionWorkspace({
    state: 'pending',
    requested_plan: 'growth',
    capabilities: { institution_core: { allowed: false } },
    subscription: { status: 'pending_checkout' },
  })
  assert.equal(workspaceEntryDestination(user, workspaceState([pending])), '/checkout?institution=6')

  const unpaid = institutionWorkspace({
    state: 'active',
    requested_plan: 'growth',
    capabilities: { institution_core: { allowed: false } },
    subscription: { status: 'payment_pending' },
  })
  assert.equal(workspaceEntryDestination(user, workspaceState([unpaid])), '/checkout?institution=6')
})

test('only an explicitly allowed institution_core entitlement enters the workspace', () => {
  const active = institutionWorkspace({
    state: 'active',
    requested_plan: 'growth',
    capabilities: { institution_core: { allowed: true } },
    subscription: { status: 'active', active_plan: 'growth' },
  })
  assert.equal(workspaceEntryDestination(user, workspaceState([active])), '/app')

  const requestedPlanOnly = institutionWorkspace({
    state: 'pending',
    requested_plan: 'growth',
    capabilities: { institution_core: { allowed: false } },
  })
  assert.equal(workspaceEntryDestination(user, workspaceState([requestedPlanOnly])), '/checkout?institution=6')
})

test('multiple workspaces preserve explicit selection and platform-admin routing', () => {
  const active = institutionWorkspace({ capabilities: { institution_core: { allowed: true } } })
  const pending = institutionWorkspace({ state: 'pending', capabilities: { institution_core: { allowed: false } } })
  assert.equal(workspaceEntryDestination(user, workspaceState([active, pending], null)), '/app')
  assert.equal(workspaceEntryDestination(user, workspaceState([], null, { isPlatformAdmin: true })), '/platform')
})

test('public account actions distinguish anonymous and authenticated users for desktop and drawer reuse', async () => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true, include: [] },
  })
  try {
    const { PublicAccountActions } = await server.ssrLoadModule('/src/layouts/PublicLayout.jsx')
    const render = authenticated => renderToStaticMarkup(
      React.createElement(MemoryRouter, null, React.createElement(PublicAccountActions, { authenticated })),
    )
    const anonymous = render(false)
    assert.match(anonymous, /href="\/signin"[^>]*>Sign In/)
    assert.match(anonymous, /href="\/signup"[^>]*>Get Started/)
    const signedIn = render(true)
    assert.match(signedIn, /href="\/workspace"[^>]*>Continue to workspace/)
    assert.doesNotMatch(signedIn, /Sign In|Get Started/)

    const layout = await readFile(new URL('../src/layouts/PublicLayout.jsx', import.meta.url), 'utf8')
    assert.equal((layout.match(/<PublicAccountActions authenticated=/g) || []).length, 2)
    const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
    assert.match(app, /path="workspace" element=\{<WorkspaceEntry \/>/)
  } finally {
    await server.close()
  }
})

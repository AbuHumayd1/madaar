import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

const server = await createServer({
  configLoader: 'runner',
  server: { middlewareMode: true, hmr: false },
  appType: 'custom',
  optimizeDeps: { noDiscovery: true, include: [] },
})
const { CoreScreen } = await server.ssrLoadModule('/src/pages/staff/InstitutionCorePage.jsx')
await server.close()

const render = props => renderToStaticMarkup(React.createElement(
  MemoryRouter,
  null,
  React.createElement(CoreScreen, {
    type: 'classes',
    data: { rows: [{ id: 2, name: 'Year 1', code: 'Y1', is_active: true }] },
    loading: false,
    error: null,
    canManage: false,
    editing: null,
    busy: false,
    formError: '',
    onNew() {},
    onEdit() {},
    onCurrent() {},
    onDelete() {},
    onSubmit() {},
    onCancel() {},
    retry() {},
    t: text => text,
    ...props,
  }),
))

test('class lifecycle explains safe deactivation and exposes deletion only to managers', () => {
  const managed = render({ canManage: true })
  assert.match(managed, /Delete class/)
  assert.match(managed, /Classes with learners, assignments, schedules, attendance or assessments cannot be deleted/)
  const readOnly = render()
  assert.doesNotMatch(readOnly, /Delete class/)
  assert.match(readOnly, /Deactivate them instead/)
})

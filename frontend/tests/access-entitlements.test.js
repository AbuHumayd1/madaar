import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import { institutionCapability, planLabel } from '../src/utils/institutionAccess.js'
import { registerAccount } from '../src/services/onboarding.js'
import { preferredPortalDestination } from '../src/utils/signInDestination.js'
import postcss from 'postcss'

const server = await createServer({ cacheDir: 'node_modules/.vite-test-access-entitlements', configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
  name: 'access-fixtures', enforce: 'pre',
  resolveId(id) { if (id.endsWith('/context/AuthContext.jsx')) return '\0access-auth'; if (id.endsWith('/context/WorkspaceContext.jsx')) return '\0access-workspace' },
  load(id) { if (id === '\0access-auth') return 'export function useAuth(){return globalThis.__accessAuth} export function useOptionalAuth(){return globalThis.__accessAuth?.user}'; if (id === '\0access-workspace') return 'export function useWorkspace(){return globalThis.__accessWorkspace}' },
}] })
const { default: Setup } = await server.ssrLoadModule('/src/pages/public/OnboardingPage.jsx')
const { PublicLocaleProvider } = await server.ssrLoadModule('/src/context/PublicLocaleContext.jsx')
const { LanguageModeProvider } = await server.ssrLoadModule('/src/context/LanguageModeContext.jsx')
const { default: Gate, PlanDetails } = await server.ssrLoadModule('/src/components/staff/InstitutionAccess.jsx')
const { SignInPage } = await server.ssrLoadModule('/src/pages/public/PublicPages.jsx')
const { default: PublicLayout } = await server.ssrLoadModule('/src/layouts/PublicLayout.jsx')
const { startCandidateAccessCheck } = await server.ssrLoadModule('/src/components/common/AuthenticatedAccess.jsx')
await server.close()
const render = (component, props, Provider = PublicLocaleProvider) => renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: ['/signup'] }, React.createElement(Provider, null, React.createElement(component, props))))

test('signup renders only initial account fields in English and Arabic using existing setup', () => {
  globalThis.__accessAuth = { user: null, loading: false }
  globalThis.__accessWorkspace = { workspaces: [] }
  const old = globalThis.localStorage
  try {
    for (const language of ['en', 'ar']) {
      globalThis.localStorage = { getItem: () => language }
      const html = render(Setup, { registration: true })
      for (const field of ['first_name', 'last_name', 'email', 'password', 'password_confirmation']) assert.ok(html.includes(`name="${field}"`))
      assert.doesNotMatch(html, /name="institution_type"|name="plan"/)
      assert.equal((html.match(/type="password"/g) || []).length, 2)
      assert.equal((html.match(/autoComplete="new-password"/gi) || []).length, 2)
      assert.match(html, /<button type="button" aria-controls="setup-password"/)
      assert.match(html, /<button type="button" aria-controls="setup-password_confirmation"/)
      assert.equal((html.match(/class="icon--eye"/g) || []).length, 2)
      assert.ok(html.includes(language === 'ar' ? 'إظهار تأكيد كلمة المرور' : 'Show confirmation password'))

      assert.ok(html.includes(language === 'ar' ? 'dir="rtl"' : 'dir="ltr"'))
      assert.ok(html.includes(language === 'ar' ? 'إنشاء حسابك' : 'Create your account'))
    }
  } finally { if (old === undefined) delete globalThis.localStorage; else globalThis.localStorage = old }
})

test('registration confirms authenticated account and never assumes success from malformed response', async () => {
  const fields = { email: 'owner@example.test' }
  const user = await registerAccount(async (url, options) => { assert.equal(url, 'auth/register/'); assert.equal(options.body, fields); return { user: { id: 2, email: fields.email } } }, fields)
  assert.equal(user.id, 2)
  await assert.rejects(registerAccount(async () => ({}), fields), /could not be confirmed/)
  const source = await readFile(new URL('../src/pages/public/OnboardingPage.jsx', import.meta.url), 'utf8')
  assert.match(source, /await register\(fields\)[\s\S]*?navigate\(setupDestination/)
})

test('capability UX uses authoritative decisions independently of commercial plan names', () => {
  assert.equal(institutionCapability({ access: { plan: 'enterprise', capabilities: { student_portal_provisioning: { allowed: false } } } }, 'student_portal_provisioning').allowed, false)
  assert.equal(institutionCapability({ access: { plan: 'growth', capabilities: { student_portal_provisioning: { allowed: true } } } }, 'student_portal_provisioning').allowed, true)
  assert.equal(institutionCapability({}, 'unknown').allowed, false)
  assert.equal(planLabel({ plan: 'starter' }), 'Starter')
  assert.equal(planLabel({ managed_service: true }), 'Managed Examination')
})

test('pending institution shows saved setup and checkout guidance instead of operational children', () => {
  const access = { state: 'pending', capabilities: { institution_core: { allowed: false } } }
  globalThis.__accessWorkspace = { currentWorkspace: { institution: { access } } }
  const html = render(Gate, { children: 'PRIVATE OPERATIONAL SCREEN' }, LanguageModeProvider)
  assert.match(html, /Complete your workspace activation/)
  assert.doesNotMatch(html, /PRIVATE OPERATIONAL SCREEN/)
  assert.match(html, /Check access again/)
  access.capabilities.institution_core.allowed = true
  assert.match(render(Gate, { children: 'PRIVATE OPERATIONAL SCREEN' }, LanguageModeProvider), /PRIVATE OPERATIONAL SCREEN/)
})

test('settings exposes plan and unavailable portal access without billing or invented quotas', () => {
  const html = render(PlanDetails, { access: { plan: 'starter', state: 'active', capabilities: { institution_core: { allowed: true }, student_portal_provisioning: { allowed: false } } } })
  assert.match(html, /Starter/)
  assert.match(html, /Not available with current access/)
  assert.doesNotMatch(html, /Free|trial|checkout|invoice|\d+ credits/)
})

test('public acquisition and signup route remain separate from signin and managed examination', async () => {
  const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /path="signup" element=\{<OnboardingPage registration/)
  const layout = await readFile(new URL('../src/layouts/PublicLayout.jsx', import.meta.url), 'utf8')
  assert.match(layout, /to="\/signup"[^>]*>Get Started/)
  assert.match(layout, /to="\/signin"/)
  assert.match(layout, /ManagedExamCTA/)
  const css = await readFile(new URL('../src/pages/public/onboarding.css', import.meta.url), 'utf8')
  assert.match(css, /max-width: 480px/)
  assert.match(css, /minmax\(0, 1fr\)/)
})

test('staff and student preferences can only select destinations authorized by server context', () => {
  assert.equal(preferredPortalDestination('student', true, false), null)
  assert.equal(preferredPortalDestination('staff', false, true), null)
  assert.equal(preferredPortalDestination('student', true, true), '/student')
  assert.equal(preferredPortalDestination('staff', true, true), '/app')
  assert.equal(preferredPortalDestination('staff', true, false, true), '/platform')
  assert.equal(preferredPortalDestination('parent', true, true), null)
})

test('premium signin offers account personas, institution creation and separate Quick entry in both languages', () => {
  globalThis.__accessAuth = { user: null, loading: false }
  const old = globalThis.localStorage
  try {
    for (const language of ['en', 'ar']) {
      globalThis.localStorage = { getItem: () => language }
      const html = render(SignInPage)
      assert.match(html, /class="auth-brand"/)
      assert.match(html, /name="email"/)
      assert.match(html, /name="password"/)
      assert.match(html, /aria-pressed="true"/)
      assert.match(html, /href="\/signup"/)
      assert.match(html, /href="\/take-exam"/)
      assert.doesNotMatch(html, /Platform Administrator|مدير المنصة|platform\/signin/)
      assert.doesNotMatch(html, /name="(?:pin|exam_code|role|persona)"/)
      for (const copy of language === 'ar' ? ['موظف في المؤسسة', 'طالب', 'هل أنت جديد في مدار؟', 'أنشئ مؤسستك'] : ['Institution Staff', 'Student', 'New to Madaar?', 'Create your institution']) assert.ok(html.includes(copy), copy)
    }
  } finally { if (old === undefined) delete globalThis.localStorage; else globalThis.localStorage = old }
})

test('auth and access styling is scoped, form-first on tablet/mobile, semantic and keyboard accessible', async () => {
  const auth = await readFile(new URL('../src/pages/public/access-foundation.css', import.meta.url), 'utf8')
  const access = await readFile(new URL('../src/components/staff/institution-access.css', import.meta.url), 'utf8')
  postcss.parse(auth); postcss.parse(access)
  for (const value of ['max-width: 1000px', 'max-width: 480px', 'grid-row: 1', 'focus-visible', 'min-height: 46px', 'prefers-reduced-motion', '[data-theme="dark"]', '.public-locale--ar']) assert.ok(auth.includes(value), value)
  for (const value of ['--accent-amber', '--accent-teal', '--accent-emerald', 'data-access-state', 'border-inline-start']) assert.ok(access.includes(value), value)
  assert.doesNotMatch(auth + access, /@import|url\(https:|\.exam-runner|\.student-exam/)
})

 test('platform persona is a destination preference and never grants admin access', () => {
  assert.equal(preferredPortalDestination('platform', true, false, true), '/platform')
  assert.equal(preferredPortalDestination('platform', true, false, false), null)
  assert.equal(preferredPortalDestination('platform', false, true, false), null)
})

 test('dedicated administrator sign-in has credentials but no public personas or acquisition links', () => {
  globalThis.__accessAuth = { user: null, loading: true }
  const html = render(SignInPage, { platformOnly: true })
  assert.match(html, /Platform Administrator/)
  assert.match(html, /name="email"/)
  assert.match(html, /name="password"/)
  assert.doesNotMatch(html, /Institution Staff|aria-pressed=|href="\/signup"|href="\/take-exam"/)
  assert.match(html, /Checking your session/)
  assert.match(html, /class="platform-signin"/)
  assert.match(html, /href="\/"[^>]*>Back to website/)
  assert.doesNotMatch(html, /class="auth-brand"|Run your institution|Platform access/)
})

test('platform sign-in uses standalone shell and theme-safe accessible styling', async () => {
  const layout = await readFile(new URL('../src/layouts/PublicLayout.jsx', import.meta.url), 'utf8')
  const auth = await readFile(new URL('../src/pages/public/access-foundation.css', import.meta.url), 'utf8')
  const theme = await readFile(new URL('../src/styles/theme.css', import.meta.url), 'utf8')
  const publicCss = await readFile(new URL('../src/pages/public/public-pages.css', import.meta.url), 'utf8')
  postcss.parse(auth); postcss.parse(publicCss); postcss.parse(theme)
  assert.match(layout, /const standaloneRoute = platformSignIn \|\|/)
  assert.match(layout, /public-layout--platform-signin/)
  assert.match(auth, /\.platform-signin \.public-form \{[^}]*background: transparent/)
  assert.match(auth, /\.platform-signin \.form-control \{[^}]*font-size: 16px;[^}]*background: var\(--input-bg\)/)
  assert.match(publicCss, /\.public-form \{[^}]*background: var\(--color-surface\)/)
  assert.match(theme, /\[data-theme="dark"\] \.public-layout \.public-exam-cta \{[^}]*background: var\(--surface\)/)
})

test('dedicated administrator form keeps Arabic copy and RTL direction', () => {
  const old = globalThis.localStorage
  try {
    globalThis.localStorage = { getItem: () => 'ar' }
    globalThis.__accessAuth = { user: null, loading: false }
    const html = render(SignInPage, { platformOnly: true })
    assert.match(html, /dir="rtl"/)
    assert.match(html, /مدير المنصة/)
    assert.match(html, /name="email"/)
    assert.match(html, /name="password"/)
    assert.doesNotMatch(html, /class="auth-brand"|href="\/signup"|href="\/take-exam"/)
  } finally { if (old === undefined) delete globalThis.localStorage; else globalThis.localStorage = old }
})

test('platform sign-in layout omits marketing chrome but retains theme and language controls', () => {
  globalThis.__accessAuth = { user: null, loading: false }
  const renderLayout = path => renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: [path] }, React.createElement(PublicLayout)))
  for (const path of ['/platform/signin', '/platform/signin/']) {
    const html = renderLayout(path)
    assert.match(html, /public-layout--platform-signin/)
    assert.match(html, /class="theme-switch"/)
    assert.match(html, /class="public-language-switcher/)
    assert.doesNotMatch(html, /class="public-header|class="public-footer|class="public-mobile-drawer/)
  }
  const home = renderLayout('/')
  assert.match(home, /class="public-header/)
  assert.match(home, /class="public-footer/)
  assert.doesNotMatch(home, /public-layout--platform-signin/)
})

test('administrator access is discoverable only in the public footer, not the public account choices', () => {
  globalThis.__accessAuth = { user: null, loading: false }
  const old = globalThis.localStorage
  try {
    for (const language of ['en', 'ar']) {
      globalThis.localStorage = { getItem: () => language }
      const renderLayout = path => renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: [path] }, React.createElement(PublicLayout)))
      const html = renderLayout('/')
      const footer = html.slice(html.indexOf('<footer'))
      const label = language === 'ar' ? 'دخول مدير المنصة' : 'Administrator sign-in'
      assert.equal((html.match(/href="\/platform\/signin"/g) || []).length, 1)
      assert.match(footer, /href="\/platform\/signin"/)
      assert.ok(footer.includes(label))
      assert.doesNotMatch(html.slice(0, html.indexOf('<footer')), /href="\/platform\/signin"/)
      assert.doesNotMatch(renderLayout('/signin'), /href="\/platform\/signin"/)
    }
  } finally { if (old === undefined) delete globalThis.localStorage; else globalThis.localStorage = old }
})

test('post-login administrator access effect does not invoke candidate API or crash', async () => {
  const states = []
  let candidateCalls = 0
  let refreshCalls = 0
  const dispose = startCandidateAccessCheck({
    user: { id: 42 }, platformOnly: true,
    setCandidate: value => { states.push(value) },
    refreshUser: () => { refreshCalls++ },
    checkCandidateAccess: async () => { candidateCalls++; return true },
  })
  await Promise.resolve()
  assert.deepEqual(states, [null, { userId: 42, available: false }])
  assert.equal(candidateCalls, 0)
  assert.equal(refreshCalls, 0)
  dispose()
})

test('ordinary account access resolves the candidate check and ignores late results after cleanup', async () => {
  const states = []
  const dispose = startCandidateAccessCheck({
    user: { id: 7 }, platformOnly: false, setCandidate: value => { states.push(value) },
    refreshUser: () => assert.fail('unexpected session refresh'),
    checkCandidateAccess: async (_fetch, user, { signal }) => { assert.equal(user.id, 7); assert.equal(signal.aborted, false); return true },
  })
  await Promise.resolve()
  assert.deepEqual(states, [null, { userId: 7, available: true }])
  dispose()
  const late = []
  let resolve
  let capturedSignal
  const cleanup = startCandidateAccessCheck({
    user: { id: 8 }, platformOnly: false, setCandidate: value => { late.push(value) },
    refreshUser: () => assert.fail('unexpected session refresh'),
    checkCandidateAccess: (_fetch, _user, { signal }) => { capturedSignal = signal; return new Promise(done => { resolve = done }) },
  })
  cleanup()
  assert.equal(capturedSignal.aborted, true)
  resolve(true)
  await Promise.resolve()
  assert.deepEqual(late, [null])
})

test('post-login candidate check distinguishes expired sessions from other failures', async () => {
  for (const status of [401, 503]) {
    const states = []
    let refreshed = 0
    const dispose = startCandidateAccessCheck({
      user: { id: 9 }, platformOnly: false, setCandidate: value => { states.push(value) },
      refreshUser: () => { refreshed++ },
      checkCandidateAccess: async () => { throw Object.assign(new Error('test failure'), { status }) },
    })
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(refreshed, status === 401 ? 1 : 0)
    assert.deepEqual(states, status === 401 ? [null] : [null, { userId: 9, error: true }])
    dispose()
  }
})

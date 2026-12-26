import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'
import { workspacePlans, readRequestedPlan, planDestination, acquisitionSearch } from '../src/utils/requestedPlan.js'
import { signInDestination } from '../src/utils/signInDestination.js'
import { createWorkspace } from '../src/services/onboarding.js'

const server = await createServer({ cacheDir: 'node_modules/.vite-test-pricing-plans', configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, plugins: [{
  name: 'pricing-fixtures', enforce: 'pre',
  resolveId(id) { if (id === 'pricing-hooks') return '\0pricing-hooks'; if (id.endsWith('/context/AuthContext.jsx')) return '\0pricing-auth'; if (id.endsWith('/context/WorkspaceContext.jsx')) return '\0pricing-workspace'; if (id === 'pricing-router') return '\0pricing-router' },
  load(id) {
    if (id === '\0pricing-hooks') return `import {useState as state} from 'react'; export {useEffect,useRef} from 'react'; export function useState(initial){return state(globalThis.__pricingSelectedPlan ?? initial)}`
    if (id === '\0pricing-auth') return 'export function useAuth(){return globalThis.__pricingAuth}'
    if (id === '\0pricing-workspace') return 'export function useWorkspace(){return {workspaces:[],loading:false}}'
    if (id === '\0pricing-router') return `import React from 'react'; export {Link,useNavigate,useSearchParams} from 'react-router-dom'; export function Navigate({to,state}){return React.createElement('span',{'data-redirect':to,'data-search':state?.from?.search})}`
  },
  transform(source, id) { if (id.endsWith('/WorkspacePricing.jsx')) return source.replace("from 'react'", "from 'pricing-hooks'"); if (id.endsWith('/OnboardingPage.jsx')) return source.replace("from 'react-router-dom'", "from 'pricing-router'") },
}] })
const { PricingPage } = await server.ssrLoadModule('/src/pages/public/CommercialPages.jsx')
const { SignInPage } = await server.ssrLoadModule('/src/pages/public/PublicPages.jsx')
const { default: Setup } = await server.ssrLoadModule('/src/pages/public/OnboardingPage.jsx')
const { PublicLocaleProvider } = await server.ssrLoadModule('/src/context/PublicLocaleContext.jsx')
await server.close()
const render = (Component, path = '/pricing', props = {}) => renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: [path] }, React.createElement(PublicLocaleProvider, null, React.createElement(Component, props))))
const renderPlanDetails = plan => {
  globalThis.__pricingSelectedPlan = plan
  try { return render(PricingPage) } finally { delete globalThis.__pricingSelectedPlan }
}

test('four distinct workspace plans present management-first progression and validated selection links', () => {
  const html = render(PricingPage)
  assert.equal([...html.matchAll(/<article /g)].length, 4)
  for (const plan of workspacePlans) assert.ok(html.includes(`href="/signup?plan=${plan}"`), plan)
  for (const phrase of ['Manage the essentials', 'Run the institution', 'Understand and improve', 'Configure and scale', 'Manage', 'Teach', 'Assess', 'Understand', 'Improve']) assert.ok(html.includes(phrase), phrase)
  assert.doesNotMatch(html, /Most popular|Recommended|Planned plans|Free Trial|Free plan|\$\d|₦\d|\d+ credits|\d+ students/)
})

test('Managed Examination has a separate transactional section and keeps its request route', () => {
  const html = render(PricingPage)
  const managed = html.slice(html.indexOf('<section id="managed-examination"'), html.indexOf('</section>', html.indexOf('<section id="managed-examination"')))
  assert.match(managed, /Separate transactional service/)
  assert.match(managed, /Custom pricing/)
  assert.match(managed, /href="(?:\/contact|https:\/\/wa.me)/)
  assert.doesNotMatch(managed, /signup\?plan|<article/)
})

test('capability-family comparison distinguishes current core from future or unresolved allocations', () => {
  const html = render(PricingPage)
  for (const family of ['Institution Management','People &amp; Records','Academic Structure','Timetable','Attendance','Teaching &amp; Learning','Curriculum','Assignments &amp; Resources','Question Bank','Assessment','Results &amp; Reporting','Student Portal','Guardian / Parent Experience','Finance','Communication','Learner Intelligence','Intervention &amp; Remediation','Assessment Integrity','External Exam Readiness','Automation','Madaar Agent / AI','Scale / Integrations / Multi-campus']) assert.ok(html.includes(family), family)
  assert.match(html, /Planned · allocation under review/)
  assert.match(renderPlanDetails('professional'), /Camera\/microphone proctoring is not available/)
  assert.match(renderPlanDetails('starter'), /Existing candidate examination access is preserved/)
  assert.equal([...html.matchAll(/class="pricing-family"/g)].length, 22)
})

test('commercial cards separate current benefits from future capabilities without promising allocations', () => {
  const html = render(PricingPage)
  const cards = [...html.matchAll(/<article .*?<\/article>/g)].map(match => match[0])
  for (const card of cards) assert.match(card, /Included · available now/)
  assert.match(cards[0], /New student portal accounts are restricted/)
  assert.match(cards[1], /Starter’s core management and assessment tools/)
  assert.match(renderPlanDetails('professional'), /Build on Growth/)
  for (const card of cards.slice(1)) {
    assert.match(card, /Planned capabilities/)
    assert.match(card, /Not available yet\. Final plan availability will be confirmed before launch/)
    assert.doesNotMatch(card, /when released|broader operational direction/)
  }
  assert.match(html, /Choose the plan that fits your institution/)
  assert.doesNotMatch(html, /Choosing a plan records your preference/)
})

test('one shared labelled panel follows the cards and only its selected trigger is expanded', () => {
  const collapsed = render(PricingPage)
  assert.match(collapsed, /id="workspace-plan-details"[^>]*hidden=""/)
  assert.equal([...collapsed.matchAll(/aria-expanded="false"/g)].length, 4)
  for (const plan of workspacePlans) {
    const html = renderPlanDetails(plan)
    assert.equal([...html.matchAll(/id="workspace-plan-details"/g)].length, 1)
    assert.equal([...html.matchAll(/aria-expanded="true"/g)].length, 1)
    assert.equal([...html.matchAll(/aria-controls="workspace-plan-details"/g)].length, 4)
    const cards = [...html.matchAll(/<article .*?<\/article>/g)].map(match => match[0])
    for (const card of cards) assert.doesNotMatch(card, /<details|workspace-plan-detail-columns/)
    const selectedCard = cards[workspacePlans.indexOf(plan)]
    assert.match(selectedCard, /aria-expanded="true"/)
    assert.ok(html.indexOf('id="workspace-plan-details"') > html.lastIndexOf('</article>'))
    assert.match(html, /aria-labelledby="workspace-plan-detail-title"/)
    assert.match(html, new RegExp(`tabindex="-1">${plan[0].toUpperCase() + plan.slice(1)} plan details`))
    assert.match(html, /Close details/)
  }
})

test('invalid and duplicate acquisition plans fail safely rather than selecting commercial access', () => {
  for (const search of ['?plan=free','?plan=trial','?plan=managed_exam','?plan=Growth','?plan=','?plan=growth&plan=enterprise','?plan=https://evil.test']) {
    assert.deepEqual(readRequestedPlan(search), { plan: '', invalid: true })
    assert.equal(acquisitionSearch(search), '?plan=invalid')
  }
  assert.deepEqual(readRequestedPlan(''), { plan: '', invalid: false })
  assert.equal(planDestination('/signup', 'free'), '/signup')
})

test('selected plan persists through registration redirect and safe sign-in return', () => {
  for (const plan of workspacePlans) {
    const path = planDestination('/signup', plan)
    globalThis.__pricingAuth = { user: null, loading: false }
    const signup = render(Setup, path, { registration: true })
    assert.match(signup, new RegExp(`value="${plan}" selected=""`))
    assert.match(signup, /Workspace access starts after payment is verified/)
    assert.match(signup, /href="\/signin"/)
    globalThis.__pricingAuth = { user: { id: 7, email: 'owner@example.test' }, loading: false }
    const redirect = render(Setup, path, { registration: true })
    assert.ok(redirect.includes(`data-redirect="/setup?plan=${plan}"`))
    assert.equal(signInDestination({ id: 7 }, [], { pathname: '/setup', search: `?plan=${plan}&next=https://evil.test` }), `/setup?plan=${plan}`)
  }
  assert.equal(signInDestination({ id: 7 }, [], { pathname: '/setup', search: '?plan=enterprise&plan=starter' }), '/setup?plan=invalid')
})

test('setup exposes plan review/change with broad institution types and no checkout', () => {
  globalThis.__pricingAuth = { user: { id: 7, email: 'owner@example.test' }, loading: false }
  const html = render(Setup, '/setup?plan=growth')
  assert.match(html, /<label[^>]*for="requested-plan"[^>]*>Workspace plan<\/label>/)
  assert.match(html, /<select[^>]*id="requested-plan"[^>]*>/)
  assert.match(html, /<option value="growth" selected="">Growth<\/option>/)
  assert.match(html, /href="\/pricing"[^>]*>Compare workspace plans<\/a>/)
  assert.match(html, /Workspace access starts after payment is verified/)
  assert.doesNotMatch(html, /You selected/)
  for (const type of ['school','training','professional_exam','madrasah','cbt','competition','ngo','higher_education','other']) assert.ok(html.includes(`value="${type}"`), type)
  assert.doesNotMatch(html, /name="(?:card|price|payment|plan|capability_grants)"/)
  const invalid = render(Setup, '/setup?plan=free')
  assert.match(invalid, /role="alert">Choose a valid workspace plan/)
})

test('creation sends only a requested plan and leaves approval to the backend', async () => {
  const fields = { name: 'Example', requested_plan: 'enterprise' }
  assert.equal(await createWorkspace(async (url, options) => { assert.equal(url, 'institutions/create-workspace/'); assert.equal(options.body, fields); assert.doesNotMatch(JSON.stringify(options.body), /access_state|capability_grants/); return { id: 9 } }, fields), 9)
})

test('signin keeps a selected signup context while Quick entry remains independent', () => {
  globalThis.__pricingAuth = { user: null, loading: false }
  const html = render(SignInPage, { pathname: '/signin', state: { from: { pathname: '/setup', search: '?plan=professional' } } })
  assert.match(html, /href="\/signup\?plan=professional"/)
  assert.match(html, /href="\/take-exam"/)
  assert.doesNotMatch(html, /take-exam\?plan/)
})

test('Arabic pricing and plan review use RTL while responsive comparison avoids a wide forced table', async () => {
  const old = globalThis.localStorage
  try {
    globalThis.localStorage = { getItem: () => 'ar' }
    const html = render(PricingPage)
    for (const phrase of ['dir="rtl"','أدر الأساسيات','شغّل المؤسسة','افهم وحسّن','خصّص وتوسّع','التوزيع قيد المراجعة']) assert.ok(html.includes(phrase), phrase)
    globalThis.__pricingAuth = { user: { id: 7, email: 'owner@example.test' }, loading: false }
    assert.match(render(Setup, '/setup?plan=growth'), /<label[^>]*for="requested-plan"[^>]*>خطة مساحة العمل<\/label>/)
  } finally { if (old === undefined) delete globalThis.localStorage; else globalThis.localStorage = old }
  const css = await readFile(new URL('../src/pages/public/workspace-pricing.css', import.meta.url), 'utf8')
  postcss.parse(css)
  for (const rule of ['max-width: 1120px','max-width: 700px','max-width: 480px','minmax(0,1fr)','focus-visible','border-inline-start','prefers-reduced-motion','var(--surface)']) assert.ok(css.includes(rule), rule)
  assert.doesNotMatch(css, /min-width:\s*\d{3,}px|\.exam-runner|@import/)
})

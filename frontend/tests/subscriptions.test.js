import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import { billingRequest, checkoutState, paymentReturnReference, safePaymentUrl, subscriptionPath } from '../src/services/subscriptions.js'
import { signInDestination } from '../src/utils/signInDestination.js'

const server = await createServer({ configLoader: 'runner', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { CheckoutSummary } = await server.ssrLoadModule('/src/pages/public/CheckoutPage.jsx')
await server.close()
const data = { institution: { id: 7, name: 'Example Institution' }, selected_plan: 'growth', status: 'pending_checkout' }
const render = props => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(CheckoutSummary, { data, ...props })))

test('checkout review has institution, plan change and safe unconfigured pricing without an invented amount', () => {
  const html = render({})
  for (const text of ['Example Institution', 'Growth', 'Review or change plan', 'Checkout pricing is not yet available']) assert.ok(html.includes(text), text)
  assert.match(html, /checkout-layout/)
  assert.match(html, /activation-journey/)
  assert.match(html, /checkout-summary/)
  assert.match(html, /Your institution is ready for its next step/)
  assert.match(html, /Ask Madaar about activation/)
  assert.match(html, /COMMERCIAL CHECKOUT|BILLING CONFIGURATION/)
  assert.doesNotMatch(html, /Continue to payment|Activate test subscription|NGN|\$\d/)
  assert.match(render({ data: { ...data, checkout_available: true, billing: { amount: 12300, currency: 'NGN', interval: 'monthly' } } }), /NGN 123\.00/)
})
test('pending, failed, cancelled and active states have distinct actions without trusting a redirect', () => {
  assert.match(render({ data: { ...data, status: 'payment_pending', reference: 'ref-1' } }), /Payment pending.*Check payment status/)
  assert.match(render({ data: { ...data, payment_status: 'failed' } }), /Payment failed/)
  assert.match(render({ data: { ...data, payment_status: 'cancelled' } }), /cancelled/)
  assert.match(render({ data: { ...data, status: 'active', active_plan: 'growth' } }), /Enter workspace/)
  assert.match(render({ busy: true, returning: true }), /Verifying payment securely/)
  assert.match(render({ data: null }), /Confirming your subscription details/)
})
test('simulated activation is visible only with explicit backend availability', () => {
  for (const value of [undefined, false, 'true', 1]) assert.doesNotMatch(render({ data: { ...data, test_bypass_available: value } }), /Activate test subscription/)
  assert.match(render({ data: { ...data, test_bypass_available: true } }), /LOCAL TEST · DEVELOPMENT[\s\S]*Activate test subscription/)
  assert.match(render({ data: { ...data, simulated: true } }), /Simulated test subscription/)
})
test('requests carry explicit institution and no authoritative browser amount', async () => {
  const calls = []
  const request = async (...args) => { calls.push(args); return {} }
  await billingRequest(request, 7)
  await billingRequest(request, 7, '', { plan: 'starter' })
  await billingRequest(request, 7, 'initialize', {})
  await billingRequest(request, 7, 'verify', { reference: 'ref-1' })
  assert.match(calls[0][0], /subscription\/\?institution=7$/)
  assert.equal(calls[1][1].method, 'PATCH')
  assert.deepEqual(calls[2][1], { method: 'POST', body: {} })
  assert.deepEqual(calls[3][1].body, { reference: 'ref-1' })
  assert.equal(subscriptionPath(7), '/checkout?institution=7')
  assert.equal(checkoutState(null), 'loading')
})
test('return context and provider destination reject unsafe values', () => {
  for (const search of ['?success=true', '?reference=a&reference=b', '?reference=https://evil.test']) assert.equal(paymentReturnReference(search), null)
  assert.equal(paymentReturnReference('?reference=ref-1&success=true'), 'ref-1')
  for (const value of ['http://checkout.paystack.com/a', 'https://evil.test', 'https://checkout.paystack.com.evil.test', 'https://user:secret@checkout.paystack.com/a']) assert.equal(safePaymentUrl(value), null)
  assert.equal(safePaymentUrl('https://checkout.paystack.com/a'), 'https://checkout.paystack.com/a')
  assert.equal(signInDestination({ id: 1 }, [], { pathname: '/checkout/return', search: '?institution=7&reference=ref-1&next=https://evil.test' }), '/checkout/return?institution=7&reference=ref-1')
})
test('setup routes to checkout only after confirmed workspace creation and context refresh', async () => {
  const source = await readFile(new URL('../src/pages/public/OnboardingPage.jsx', import.meta.url), 'utf8')
  assert.ok(source.indexOf('await workspace.refreshAndSelect(confirmedId)') < source.indexOf('navigate(subscriptionPath(confirmedId)'))
  const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /path="checkout" element=\{<RequireAuth><CheckoutPage/)
  assert.match(app, /path="checkout\/return" element=\{<RequireAuth><CheckoutPage returning/)
})

test('checkout styling defines responsive, RTL and dark activation states', async () => {
  const css = await readFile(new URL('../src/pages/public/checkout.css', import.meta.url), 'utf8')
  const component = await readFile(new URL('../src/pages/public/CheckoutPage.jsx', import.meta.url), 'utf8')
  assert.match(css, /@media \(max-width: 680px\)/)
  assert.match(css, /\[dir="rtl"\]\.checkout-experience/)
  assert.match(css, /:root\[data-theme="dark"\] \.checkout-summary/)
  assert.match(css, /checkout-dev-panel/)
  for (const affordance of ['LogoWordmark', 'ThemeSwitch', 'PublicLanguageSwitcher']) assert.match(component, new RegExp(affordance))
  assert.doesNotMatch(component, /AccountMenu|checkout-header/)
  assert.match(component, /checkout-utilities/)
  assert.match(component, /checkout-primary__identity/)
})

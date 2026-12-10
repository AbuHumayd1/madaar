import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'
import { publicProductCapabilities, capabilityStatuses } from '../src/data/publicProductCapabilities.js'

const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] } })
const { default: Products } = await server.ssrLoadModule('/src/pages/public/ProductsPage.jsx')
const { default: Home } = await server.ssrLoadModule('/src/pages/public/LandingPage.jsx')
const { default: Preview } = await server.ssrLoadModule('/src/components/public/ProductPreview.jsx')
const { PublicLocaleProvider, translatePublicText } = await server.ssrLoadModule('/src/context/PublicLocaleContext.jsx')
const { PublicNavigation } = await server.ssrLoadModule('/src/layouts/PublicLayout.jsx')
await server.close()

function render(Component, locale = 'en', props = {}) {
  const previous = globalThis.localStorage
  globalThis.localStorage = { getItem: () => locale }
  try { return renderToStaticMarkup(React.createElement(MemoryRouter, { initialEntries: ['/products'] }, React.createElement(PublicLocaleProvider, null, React.createElement(Component, props)))) }
  finally { if (previous === undefined) delete globalThis.localStorage; else globalThis.localStorage = previous }
}

test('product route is additive and primary navigation resolves to Products', async () => {
  const app = await readFile(new URL('../src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /path="products" element={<ProductsPage/)
  for (const path of ['features', 'how-it-works', 'pricing', 'about', 'contact', 'signin', 'setup', 'take-exam']) assert.ok(app.includes(`path="${path}"`), path)
  const nav = render(PublicNavigation)
  assert.match(nav, /aria-current="page"[^>]*href="\/products"/)
  assert.match(render(PublicNavigation, 'ar'), /المنتجات/)
})

test('catalogue covers the ecosystem with controlled implementation states and truthful proctoring', () => {
  const html = render(Products)
  for (const [key, capability] of Object.entries(publicProductCapabilities)) {
    assert.ok(Object.hasOwn(capabilityStatuses, capability.status))
    assert.ok(html.includes(`data-capability="${key}" data-status="${capability.status}"`), key)
  }
  for (const key of ['camera', 'microphone', 'proctoring', 'intelligence', 'parent', 'finance', 'automation']) assert.equal(publicProductCapabilities[key].status, 'planned')
  assert.match(html, /browser and event based/)
  assert.match(html, /Institution Workspace is in pilot/)
  assert.match(html, /not validated measures of mastery/)
  for (const phrase of ['fullscreen enforcement', 'block screenshots', 'AI-generated intervention']) assert.ok(!html.includes(phrase))
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1])
  assert.equal(new Set(ids).size, ids.length)
  for (const [, id] of html.matchAll(/href="#([^"]+)"/g)) assert.ok(ids.includes(id))
})

test('homepage promotes operations, assessment, learner improvement and existing access destinations', () => {
  const html = render(Home)
  for (const phrase of ['Run your institution.', 'Understand your learners.', 'Help them improve.', 'Assessment is our foundation', 'Running the school is only half the job.', 'Managed Examination']) assert.ok(html.includes(phrase), phrase)
  for (const path of ['/products', '/features', '/contact?interest=institution-pilot', '/signup', '/signin', '/take-exam']) assert.ok(html.includes(`href="${path}"`), path)
  assert.match(html, /data-capability="assessment" data-status="available"/)
  assert.match(html, /data-capability="attendance" data-status="planned"/)
  assert.match(html, /data-capability="intelligence" data-status="planned"/)
  assert.match(html, /Illustrative workspace/)
  assert.match(html, /Across your institution/)
  assert.doesNotMatch(html, /Candidate foundations|includes planned capabilities|new tab|opens your email app/)
  for (const audience of ['Schools &amp; school groups', 'Madrasahs &amp; Islamic Educational Institutes', 'Training &amp; certification programmes', 'NGOs &amp; youth programmes', 'Competitions', 'Tutorial/CBT centres']) assert.ok(html.includes(audience), audience)
})

test('all previews are static, labelled and readable without authenticated data', async () => {
  const previous = globalThis.fetch
  globalThis.fetch = () => { throw new Error('Public previews must not fetch') }
  try {
    for (const variant of ['institution', 'assessment', 'integrity', 'intelligence', 'finance', 'student']) {
      const html = render(Preview, 'en', { variant })
      assert.match(html, /<figure/)
      assert.match(html, /<figcaption>/)
      assert.match(html, /Illustrative|Concept preview/)
      assert.doesNotMatch(html, /<button|<input|<a /, 'previews are noninteractive examples')
    }
    const source = await readFile(new URL('../src/components/public/ProductPreview.jsx', import.meta.url), 'utf8')
    assert.doesNotMatch(source, /fetch\(|axios|useEffect|AuthContext|apiClient|\/api\//)
  } finally { globalThis.fetch = previous }
})

test('all public capability names and descriptions have Arabic translations', () => {
  for (const capability of Object.values(publicProductCapabilities)) {
    for (const value of [capability.name, capability.description]) assert.notEqual(translatePublicText(value), value, value)
  }
  for (const Component of [Home, Products]) {
    const html = render(Component, 'ar')
    assert.match(html, /lang="ar" dir="rtl"/)
    for (const phrase of ['متاح', 'قيد التطوير', 'مخطط له']) assert.ok(html.includes(phrase), phrase)
    assert.doesNotMatch(html, />Run your institution\.|>Planned<|>Available<|>Developing</)
    const untranslated = [...new Set([...html.matchAll(/>([^<>]+)</g)].map(match => match[1]).filter(text => /[A-Za-z]/.test(text) && !/[\u0600-\u06ff]/.test(text)))]
    assert.deepEqual(untranslated.filter(text => !['m', 'CSV / PDF / DOCX', 'Quick Exam'].includes(text)), [], 'Arabic pages must not leave English marketing copy untranslated')
  }
})

test('product styles reuse shared dark-compatible tokens, restructure mobile previews and respect reduced motion', async () => {
  const [page, previews] = await Promise.all(['../src/pages/public/products.css', '../src/components/public/product-preview.css'].map(path => readFile(new URL(path, import.meta.url), 'utf8')))
  for (const css of [page, previews]) {
    const parsed = postcss.parse(css)
    assert.ok(parsed.nodes.some(node => node.type === 'atrule' && node.params === '(prefers-reduced-motion: reduce)'))
    assert.match(css, /var\(--surface\)/)
    assert.match(css, /var\(--text/)
    assert.doesNotMatch(css, /min-width:\s*\d{3,}px|transform:\s*scale\(/)
  }
  assert.match(page, /grid-template-columns: minmax\(0,1fr\)/)
  assert.match(previews, /\.preview-pulse \{ grid-template-columns: 1fr; \}/)
  assert.match(page, /border-inline-start/)
  assert.match(page, /focus-visible/)
})

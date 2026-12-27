import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { readFile } from 'node:fs/promises'
import postcss from 'postcss'
import { navigationForWorkspace } from '../src/utils/workspaceNavigation.js'

const server = await createServer({cacheDir:'node_modules/.vite-test-report-cards', configLoader:'runner', server:{middlewareMode:true,hmr:false}, appType:'custom', optimizeDeps:{noDiscovery:true,include:[]}})
const { ReportDocument } = await server.ssrLoadModule('/src/pages/staff/ReportCardsPage.jsx')
await server.close()

test('report card navigation is restricted to entitled institutional administrators', () => {
  const paths = (role, mode, allowed) => navigationForWorkspace(role, mode, {report_cards:{allowed}}).flatMap(group=>group.items.map(item=>item[0]))
  assert.ok(paths('institution_admin','full_workspace',true).includes('/app/report-cards'))
  for (const [role, mode, allowed] of [['teacher','full_workspace',true],['examiner','full_workspace',true],['institution_admin','managed_exam',true],['institution_admin','full_workspace',false]]) {
    assert.ok(!paths(role,mode,allowed).includes('/app/report-cards'))
  }
})
test('report document renders actual scores and recorded days, with a clear draft state and no fabricated rank', () => {
  const card={state:'draft',revision:1,snapshot:{institution:'Academy',learner:'Ada',candidate_id:'R001',group:'Year 8',session:'2026',period:'Term 1',starts_on:'2026-01-01',ends_on:'2026-03-31',results:[{result_id:1,subject:'Math',assessment:'Algebra',attempt:2,score:'75.00',maximum:'100.00',percentage:'75.00',grade:'B'}],attendance:{present:12,late:1,absent:2,excused:0},remark:'Good progress.'}}
  const html=renderToStaticMarkup(React.createElement(ReportDocument,{card,t:en=>en}))
  for(const text of ['Draft','Algebra','75.00 / 100.00','75.00%','Good progress.','Recorded attendance','no term average or rank is inferred']) assert.ok(html.includes(text),text)
  const arabic=renderToStaticMarkup(React.createElement(ReportDocument,{card,t:(en,ar)=>ar}))
  assert.match(arabic,/بطاقة التقرير الأكاديمي/)
  assert.match(arabic,/مسودة/)
})
test('report stylesheet supports responsive widths and dedicated print layout', async () => {
  const css=await readFile(new URL('../src/pages/staff/report-cards.css',import.meta.url),'utf8')
  postcss.parse(css)
  assert.match(css,/@media print/)
  assert.match(css,/minmax\(min\(100%/)
  assert.match(css,/overflow-x: auto/)
})

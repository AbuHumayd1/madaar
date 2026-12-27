import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useWorkspace } from '../../../context/WorkspaceContext.jsx'
import Button from '../../../components/common/Button.jsx'
import { insightRequest } from '../../../services/insights.js'
import { useExamCopy, useOwnerRead, ReadState, ExamPagination } from '../exam-ui.jsx'
import { useInsightLanguage, show, Metrics, Distribution, Gaps, Table } from './parts.jsx'

function Search({ onSearch, label, l }) {
  const [value, setValue] = useState('')
  return <form className="insight-search" onSubmit={event => { event.preventDefault(); onSearch(value) }}>
    <input className="form-control" type="search" aria-label={label} placeholder={label} value={value} onChange={event => setValue(event.target.value)} />
    <Button type="submit">{l('Search', 'بحث')}</Button></form>
}

function PagedList({ institutionId, path, searchLabel, empty, columns, row }) {
  const { l } = useInsightLanguage()
  const { t } = useExamCopy()
  const [query, setQuery] = useState(''), [page, setPage] = useState(1)
  const state = useOwnerRead(`${institutionId}:${path}:${query}:${page}`, signal => insightRequest(institutionId, path, { signal }, { search: query, page }))
  return <>
    <Search l={l} label={searchLabel} onSearch={value => { setQuery(value); setPage(1) }} />
    <ReadState state={state} t={t}>{state.data && (state.data.results.length
      ? <><section className="exam-panel"><Table label={searchLabel} columns={columns}>{state.data.results.map(row)}</Table></section><ExamPagination page={page} count={state.data.count} onChange={setPage} t={t} /></>
      : <p className="exam-panel">{empty}</p>)}</ReadState>
  </>
}

function Cohorts({ institutionId }) {
  const { l } = useInsightLanguage()
  const { t } = useExamCopy()
  const state = useOwnerRead(`${institutionId}:cohorts`, signal => insightRequest(institutionId, 'cohorts/', { signal }))
  const groups = [['subjects', l('Subjects', 'المواد')], ['classes', l('Classes', 'الفصول')]]
  return <ReadState state={state} t={t}>{state.data && (state.data.summary.participants ? <>
    <Metrics summary={state.data.summary} l={l} />
    {groups.map(([key, title]) => <section className="exam-panel" key={key}><h2>{title}</h2>
      <Table label={title} columns={[l('Name', 'الاسم'), l('Exams', 'الاختبارات'), l('Learners', 'المتعلمون'), l('Average', 'المتوسط'), l('Pass rate', 'نسبة النجاح')]}>
        {state.data[key].map(item => <tr key={item.id ?? 'none'}><td><bdi>{item.name || l('No class', 'بدون فصل')}</bdi></td><td>{item.exams}</td><td>{item.learners}</td><td>{show(item.average, '%')}</td><td>{show(item.pass_rate, '%')}</td></tr>)}
      </Table></section>)}
    <div className="insight-columns"><Distribution summary={state.data.summary} l={l} /><Gaps gaps={state.data.gaps} l={l} /></div>
  </> : <p className="exam-panel">{l('Insights appear once submissions have been marked.', 'تظهر التحليلات بعد تصحيح التسليمات.')}</p>)}</ReadState>
}

export default function InsightsPage() {
  const { currentWorkspace } = useWorkspace()
  const institutionId = currentWorkspace.institution.id
  const { l, w, direction } = useInsightLanguage()
  const [params] = useSearchParams()
  const views = { exams: ['Examinations', 'الاختبارات'], cohorts: ['Classes & subjects', 'الفصول والمواد'], learners: ['Learners', 'المتعلمون'] }
  const view = views[params.get('view')] ? params.get('view') : 'exams'
  return <section className="exam-page insights" dir={direction} key={institutionId}>
    <header><h1>{l('Assessment Insights', 'تحليلات التقييم')}</h1><p>{l('See what learners understood, which questions need attention and where to act next.', 'اعرف ما أتقنه المتعلمون، والأسئلة التي تحتاج مراجعة، والخطوة التالية.')}</p></header>
    <nav className="exam-sections" aria-label={l('Insight views', 'طرق العرض')}>{Object.entries(views).map(([key, pair]) => <Link key={key} to={`?view=${key}`} aria-current={view === key ? 'page' : undefined}>{w(pair)}</Link>)}</nav>
    {view === 'exams' && <PagedList key="exams" institutionId={institutionId} path="assessments/" searchLabel={l('Search examinations', 'البحث في الاختبارات')}
      empty={l('No examinations to show yet.', 'لا توجد اختبارات للعرض بعد.')}
      columns={[l('Examination', 'الاختبار'), l('Subject', 'المادة'), l('Class', 'الفصل'), l('Marked', 'المصحّحون')]}
      row={item => <tr key={item.id}><td><Link className="work-action-link" to={`/app/insights/exams/${item.id}`}><bdi>{item.title}</bdi></Link></td><td><bdi>{item.subject}</bdi></td><td><bdi>{item.class || '—'}</bdi></td><td>{item.participants}</td></tr>} />}
    {view === 'cohorts' && <Cohorts institutionId={institutionId} />}
    {view === 'learners' && <PagedList key="learners" institutionId={institutionId} path="learners/" searchLabel={l('Search learners', 'البحث عن متعلم')}
      empty={l('No learners to show.', 'لا يوجد متعلمون للعرض.')}
      columns={[l('Learner', 'المتعلم'), l('ID', 'الرقم')]}
      row={item => <tr key={item.id}><td><Link className="work-action-link" to={`/app/insights/learners/${item.id}`}><bdi>{item.name}</bdi></Link></td><td><bdi>{item.candidate_id}</bdi></td></tr>} />}
  </section>
}

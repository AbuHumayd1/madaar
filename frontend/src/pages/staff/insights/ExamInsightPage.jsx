import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useWorkspace } from '../../../context/WorkspaceContext.jsx'
import { insightRequest } from '../../../services/insights.js'
import { useExamCopy, useOwnerRead, ReadState } from '../exam-ui.jsx'
import { useInsightLanguage, show, Metrics, Distribution, Gaps } from './parts.jsx'
import { flagWords, levelWords, insightSentence } from './wording.js'
import MarkingPanel from './MarkingPanel.jsx'
import IntegrityPanel from './IntegrityPanel.jsx'

export function Overview({ data, l }) {
  return <>
    <Metrics summary={data.summary} l={l} />
    <section className="exam-panel"><h2>{l('What needs attention', 'ما يحتاج إلى انتباه')}</h2>
      {data.insights.length ? <ul className="insight-actions">{data.insights.map((item, index) => <li key={index} className={`is-${item.severity}`}><bdi>{insightSentence(item, l)}</bdi></li>)}</ul>
        : <p>{data.summary.participants ? l('Nothing stands out. Results look consistent.', 'لا توجد ملاحظات بارزة. النتائج متسقة.') : l('Insights appear once submissions have been marked.', 'تظهر التحليلات بعد تصحيح التسليمات.')}</p>}
    </section>
    {data.summary.participants > 0 && <div className="insight-columns"><Distribution summary={data.summary} l={l} /><Gaps gaps={data.gaps} l={l} /></div>}
  </>
}

export function Questions({ data, l, w }) {
  if (!data.questions.length) return <p className="exam-panel">{l('Question analysis appears once submissions have been marked.', 'يظهر تحليل الأسئلة بعد تصحيح التسليمات.')}</p>
  return <div className="insight-questions">{data.questions.map(question => <article className="exam-panel" key={question.question}>
    <header><h3>{l('Question', 'السؤال')} {question.order}</h3>
      <span className="insight-flags">{question.flags.map(flag => <span className="insight-flag" key={flag}>{w(flagWords[flag])}</span>)}</span></header>
    <p className="insight-prompt" dir="auto">{question.text}</p>
    <p className="insight-meta">{l('Correct', 'صحيح')}: {show(question.correct_rate, '%')} · {l('Unanswered', 'بلا إجابة')}: {question.unanswered}
      {' · '}{l('Observed difficulty', 'الصعوبة الفعلية')}: {w(levelWords[question.observed_difficulty])} ({l('set as', 'المحددة')} {w(levelWords[question.set_difficulty])})
      {' · '}{l('Discrimination', 'معامل التمييز')}: {show(question.discrimination)}</p>
    {question.options.map(option => <div className={`insight-option${option.is_correct ? ' is-correct' : ''}`} key={option.id}>
      <span dir="auto">{option.is_correct && <b aria-label={l('Correct answer', 'الإجابة الصحيحة')}>✓ </b>}{option.text}</span>
      <span className="insight-bar__track" aria-hidden="true"><i style={{ inlineSize: `${option.rate || 0}%` }} /></span>
      <span>{option.selected} · {show(option.rate, '%')}</span></div>)}
  </article>)}</div>
}

export default function ExamInsightPage() {
  const { assessmentId } = useParams()
  const { currentWorkspace } = useWorkspace()
  const institutionId = currentWorkspace.institution.id
  const { l, w, direction } = useInsightLanguage()
  const { t } = useExamCopy()
  const [params] = useSearchParams()
  const state = useOwnerRead(`${institutionId}:insight:${assessmentId}`, signal => insightRequest(institutionId, `assessments/${assessmentId}/`, { signal }))
  const data = state.data
  const oversight = data?.permissions.oversight
  const tabs = { overview: ['Overview', 'الملخص'], questions: ['Questions', 'الأسئلة'], ...(oversight ? { marking: ['Marking & regrading', 'التصحيح وإعادته'], integrity: ['Integrity', 'النزاهة'] } : {}) }
  const tab = tabs[params.get('tab')] ? params.get('tab') : 'overview'
  return <section className="exam-page insights" dir={direction}>
    <Link className="work-action-link work-back-link" to="/app/insights">{l('Back to insights', 'العودة إلى التحليلات')}</Link>
    <ReadState state={state} t={t}>{data && <>
      <header><h1><bdi>{data.assessment.title}</bdi></h1><p><bdi>{data.assessment.subject}</bdi>{data.assessment.class && <> · <bdi>{data.assessment.class}</bdi></>}</p></header>
      <nav className="exam-sections" aria-label={l('Examination insight sections', 'أقسام تحليل الاختبار')}>{Object.entries(tabs).map(([key, pair]) => <Link key={key} to={`?tab=${key}`} aria-current={tab === key ? 'page' : undefined}>{w(pair)}</Link>)}</nav>
      {tab === 'overview' && <Overview data={data} l={l} />}
      {tab === 'questions' && <Questions data={data} l={l} w={w} />}
      {tab === 'marking' && <MarkingPanel institutionId={institutionId} assessmentId={assessmentId} insight={data} onChanged={state.retry} />}
      {tab === 'integrity' && <IntegrityPanel institutionId={institutionId} assessmentId={assessmentId} />}
    </>}</ReadState>
  </section>
}

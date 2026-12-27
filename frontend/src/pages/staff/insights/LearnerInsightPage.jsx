import { Link, useParams } from 'react-router-dom'
import { useWorkspace } from '../../../context/WorkspaceContext.jsx'
import { insightRequest } from '../../../services/insights.js'
import { useExamCopy, useOwnerRead, ReadState } from '../exam-ui.jsx'
import { useInsightLanguage, show, Metrics, Gaps, Table } from './parts.jsx'

export default function LearnerInsightPage() {
  const { candidateId } = useParams()
  const { currentWorkspace } = useWorkspace()
  const institutionId = currentWorkspace.institution.id
  const { l, direction } = useInsightLanguage()
  const { t } = useExamCopy()
  const state = useOwnerRead(`${institutionId}:learner:${candidateId}`, signal => insightRequest(institutionId, `learners/${candidateId}/`, { signal }))
  const data = state.data
  return <section className="exam-page insights" dir={direction}>
    <Link className="work-action-link work-back-link" to="/app/insights?view=learners">{l('Back to learners', 'العودة إلى المتعلمين')}</Link>
    <ReadState state={state} t={t}>{data && <>
      <header><h1><bdi>{data.learner.name}</bdi></h1><p><bdi>{data.learner.candidate_id}</bdi></p></header>
      {data.history.length ? <>
        <Metrics summary={data.summary} l={l} />
        <section className="exam-panel"><h2>{l('Results over time', 'النتائج عبر الزمن')}</h2>
          <Table label={l('Results over time', 'النتائج عبر الزمن')} columns={[l('Examination', 'الاختبار'), l('Subject', 'المادة'), l('Score', 'الدرجة'), l('Grade', 'التقدير'), l('Outcome', 'النتيجة')]}>
            {data.history.map(row => <tr key={row.assessment}><td><bdi>{row.title}</bdi></td><td><bdi>{row.subject}</bdi></td><td>{show(row.percentage, '%')}</td><td>{row.grade}</td><td>{row.passed ? l('Pass', 'ناجح') : l('Fail', 'راسب')}</td></tr>)}
          </Table></section>
        <div className="insight-columns"><Gaps gaps={data.gaps} l={l} /></div>
      </> : <p className="exam-panel">{l('No marked results for this learner yet.', 'لا توجد نتائج مصححة لهذا المتعلم بعد.')}</p>}
    </>}</ReadState>
  </section>
}

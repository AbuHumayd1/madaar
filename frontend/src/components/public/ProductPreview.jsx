import { PublicLocaleTree } from '../../context/PublicLocaleContext.jsx'
import { capabilityStatuses, publicProductCapabilities } from '../../data/publicProductCapabilities.js'
import './product-preview.css'

export function CapabilityBadge({ capability }) {
  const { status } = publicProductCapabilities[capability]
  return <PublicLocaleTree><span className={`product-status product-status--${status}`} data-capability={capability} data-status={status}>{capabilityStatuses[status]}</span></PublicLocaleTree>
}

export function CapabilityList({ items }) {
  return <PublicLocaleTree><ul className="product-capabilities">{items.map(key => {
    const item = publicProductCapabilities[key]
    return <li key={key}><div><strong>{item.name}</strong><p>{item.description}</p></div><CapabilityBadge capability={key} /></li>
  })}</ul></PublicLocaleTree>
}

function Bars({ values = [48, 62, 57, 75, 68, 83, 76] }) {
  return <div className="preview-bars" aria-hidden="true">{values.map((value, index) => <i key={index} style={{ '--bar-height': `${value}%` }} />)}</div>
}
function Metric({ label, value, note }) {
  return <PublicLocaleTree><div className="preview-metric"><span>{label}</span><b>{value}</b>{note && <small>{note}</small>}</div></PublicLocaleTree>
}

const titles = { institution: 'Institution overview', assessment: 'Assessment studio', integrity: 'Integrity event timeline', intelligence: 'Academic Pulse', finance: 'Finance overview', student: 'My learning space' }
const notes = {
  institution: 'Illustrative workspace',
  assessment: 'Illustrative assessment · available workflow',
  integrity: 'Illustrative events · browser signals, not proof of misconduct',
  intelligence: 'Concept preview · planned intelligence',
  finance: 'Concept preview · planned finance',
  student: 'Concept preview · broader portal developing',
}

// Intentionally static. No session, API, customer names or live institution data.
export default function ProductPreview({ variant = 'institution' }) {
  return <PublicLocaleTree><figure className={`madaar-product-preview madaar-product-preview--${variant}`}>
    <figcaption><span className="preview-brand" aria-hidden="true">m<span>•</span></span><div><strong>{titles[variant]}</strong><small>{notes[variant]}</small></div><span className="preview-window" aria-hidden="true">•••</span></figcaption>
    <div className="preview-body">
      {variant === 'institution' && <>
        <div className="preview-context"><span>WORKSPACE / OVERVIEW</span><span>Illustrative data</span></div>
        <div className="preview-metrics"><Metric label="Learners" value="1,248" note="Across your institution" /><Metric label="Assessments" value="3 / 6" note="Live / Upcoming" /></div>
        <div className="preview-panel"><div className="preview-panel-heading"><strong>Assessment outcomes</strong><span>Sample scores</span></div><Bars /><div className="preview-axis"><span>Term 1</span><span>Term 2</span><span>Term 3</span></div></div>
        <div className="preview-activity"><span className="preview-dot" /><div><strong>Results ready for review</strong><small>Publication stays in your hands</small></div><span aria-hidden="true">↗</span></div>
        <div className="preview-future"><span>Attendance</span><b>94.2%</b><CapabilityBadge capability="attendance" /></div>
      </>}
      {variant === 'assessment' && <>
        <div className="preview-context"><span>MATHEMATICS / PRACTICE</span><CapabilityBadge capability="assessment" /></div>
        <div className="preview-workflow"><span>Prepare</span><span>Review</span><span>Deliver</span><span>Report</span></div>
        <div className="preview-panel preview-question"><small>MCQ · Multiple Select · True/False</small><h3>Which fraction is equal to one half?</h3><div className="preview-options"><span>¼</span><span className="preview-option-selected">½ <i aria-hidden="true">✓</i></span><span>¾</span></div></div>
        <div className="preview-save"><span>✓ Autosave & resume</span><span>Server-timed</span></div>
        <div className="preview-metrics"><Metric label="Question bank" value="Objective" /><Metric label="Result release" value="Controlled" /></div>
      </>}
      {variant === 'integrity' && <>
        <div className="preview-context"><span>BROWSER / EVENT RECORD</span><CapabilityBadge capability="integrity" /></div>
        <ol className="preview-timeline">{[['09:00', 'Candidate authorized', 'Access checked before the attempt'], ['09:02', 'Page visibility changed', 'Browser event recorded'], ['09:03', 'Navigation attempt', 'Interruption signal recorded'], ['09:45', 'Submission received', 'Server deadline applied']].map(([time, title, detail]) => <li key={time}><time dir="ltr">{time}</time><div><strong>{title}</strong><small>{detail}</small></div></li>)}</ol>
        <p className="preview-caution">Signals support review. They do not establish misconduct.</p>
      </>}
      {variant === 'intelligence' && <>
        <div className="preview-context"><span>LEARNER PROGRESS / CONCEPT</span><CapabilityBadge capability="intelligence" /></div>
        <div className="preview-pulse"><div><span>Academic Pulse</span><b>74.6%</b><small>↑ 4.2 points · sample score trend</small></div><Bars values={[40, 52, 48, 65, 70, 75]} /></div>
        <div className="preview-subject"><span>English</span><div><i style={{ width: '82%' }} /></div><b>82%</b></div>
        <div className="preview-subject preview-subject--attention"><span>Mathematics</span><div><i style={{ width: '61%' }} /></div><b>61%</b></div>
        <div className="preview-support"><div><small>Topic needing support</small><strong>Fractions</strong></div><div><b>17</b><small>Learners to review</small></div></div>
        <p className="preview-caution">Illustrative scores, not validated measures of mastery. Support workflows are planned.</p>
      </>}
      {variant === 'finance' && <>
        <div className="preview-context"><span>FINANCE / CONCEPT</span><CapabilityBadge capability="finance" /></div>
        <Metric label="Illustrative fee collection" value="78%" note="Planned institutional view" /><Bars values={[35, 44, 61, 55, 71, 78]} />
        <div className="preview-panel"><strong>Communication</strong><p>Planned: connect institutional updates with the people who need them.</p></div>
      </>}
      {variant === 'student' && <>
        <div className="preview-context"><span>STUDENT / CONCEPT</span><CapabilityBadge capability="student" /></div>
        <h3>A clearer next step.</h3><div className="preview-panel"><small>Assessment access · Available</small><strong className="preview-block">Mathematics practice</strong><div className="preview-workflow"><span>Prepare</span><span>Take exam</span><span>View released results</span></div></div>
        <div className="preview-support"><strong>Parent Portal</strong><CapabilityBadge capability="parent" /></div>
      </>}
    </div>
  </figure></PublicLocaleTree>
}

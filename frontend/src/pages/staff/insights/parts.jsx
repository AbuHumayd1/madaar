import { useLanguageMode } from '../../../context/LanguageModeContext.jsx'
import './insights.css'

export function useInsightLanguage() {
  const { label, direction } = useLanguageMode()
  return { l: label, w: pair => pair ? label(...pair) : '—', direction }
}
export const show = (value, suffix = '') => value == null ? '—' : `${value}${suffix}`

export function Metrics({ summary, l }) {
  const items = [
    [l('Participants', 'المشاركون'), show(summary.participants)],
    [l('Average', 'المتوسط'), show(summary.average, '%')],
    [l('Median', 'الوسيط'), show(summary.median, '%')],
    [l('Pass rate', 'نسبة النجاح'), show(summary.pass_rate, '%')],
    [l('Highest', 'الأعلى'), show(summary.highest, '%')],
    [l('Lowest', 'الأدنى'), show(summary.lowest, '%')],
  ]
  return <dl className="insight-metrics">{items.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
}

export function Bar({ label, value, detail, tone = '' }) {
  return <div className="insight-bar"><span className="insight-bar__label"><bdi>{label}</bdi></span>
    <span className="insight-bar__track" aria-hidden="true"><i className={tone} style={{ inlineSize: `${Math.min(100, Math.max(0, value || 0))}%` }} /></span>
    <span className="insight-bar__value">{detail}</span></div>
}

export function Distribution({ summary, l }) {
  const total = summary.participants || 1
  return <section className="exam-panel"><h2>{l('Score distribution', 'توزيع الدرجات')}</h2>
    {summary.distribution.map(band => <Bar key={band.from} label={`${band.from}–${band.to}%`} value={100 * band.count / total} detail={band.count} />)}
  </section>
}

export function Gaps({ gaps, l }) {
  const groups = [['topics', l('Weakest topics', 'أضعف الموضوعات')], ['objectives', l('Weakest learning objectives', 'أضعف أهداف التعلم')]]
  if (!gaps.topics.length && !gaps.objectives.length) return <section className="exam-panel"><h2>{l('Learning gaps', 'فجوات التعلم')}</h2><p>{l('Add topics or learning objectives to questions to see where learners struggle.', 'أضف موضوعات أو أهداف تعلم للأسئلة لمعرفة مواضع الصعوبة.')}</p></section>
  return <>{groups.filter(([key]) => gaps[key].length).map(([key, title]) => <section className="exam-panel" key={key}><h2>{title}</h2>
    {gaps[key].slice(0, 8).map(item => <Bar key={`${item.subject}:${item.name}`} label={`${item.name} · ${item.subject}`} value={item.score} detail={`${item.score}%`} tone={item.score < 50 ? 'is-weak' : ''} />)}
  </section>)}</>
}

export function Table({ label, columns, children }) {
  return <div className="exam-table-scroll" tabIndex={0} role="region" aria-label={label}><table className="exam-table insight-table">
    <thead><tr>{columns.map(column => <th key={column}>{column}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}

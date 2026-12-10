import { Link } from 'react-router-dom'
import ManagedExamCTA from '../../components/common/ManagedExamCTA.jsx'
import ProductPreview, { CapabilityList } from '../../components/public/ProductPreview.jsx'
import { PublicLocaleTree } from '../../context/PublicLocaleContext.jsx'
import './madaar.css'
import './products.css'

const sections = [
  { id: 'institution-operations', number: '01', title: 'Institution Operations', intro: 'A shared foundation for your people, roles and institutional work.', items: ['workspace', 'people', 'admissions'], preview: 'institution' },
  { id: 'teaching-learning', number: '02', title: 'Teaching & Learning', intro: 'Connect academic organisation with the everyday experience of teaching.', items: ['academics', 'attendance', 'teaching'] },
  { id: 'assessment', number: '03', title: 'Assessment', intro: 'A complete objective-assessment journey, built into the platform today.', items: ['assessment', 'delivery'], preview: 'assessment' },
  { id: 'exam-integrity', number: '04', title: 'Exam Integrity', intro: 'Current protection is browser and event based. Advanced proctoring remains planned.', items: ['integrity', 'camera', 'microphone', 'proctoring'], preview: 'integrity' },
  { id: 'results-reporting', number: '05', title: 'Results & Reporting', intro: 'Move from submitted answers to reviewed, published outcomes.', items: ['results'] },
  { id: 'learner-intelligence', number: '06', title: 'Learner Intelligence', intro: 'Our destination: evidence that helps educators decide what support comes next.', items: ['intelligence', 'intervention'], preview: 'intelligence' },
  { id: 'finance-communication', number: '07', title: 'Finance & Communication', intro: 'A future connection between institutional records and everyday communication.', items: ['finance'], preview: 'finance' },
  { id: 'managed-examination', number: '08', title: 'Managed Examination', intro: 'An available managed service alongside the self-service platform.', items: ['managed'], managed: true },
  { id: 'student-parent', number: '09', title: 'Student & Parent Experience', intro: 'Examination access today. A wider learning community over time.', items: ['student', 'parent'], preview: 'student' },
  { id: 'automation', number: '10', title: 'Automation & Future Intelligence', intro: 'A longer-term direction, with institutional oversight at its centre.', items: ['automation'] },
]

export default function ProductsPage() {
  return <PublicLocaleTree><div className="product-site product-catalogue">
    <header className="product-catalogue-intro"><p className="product-eyebrow">The Madaar ecosystem</p><h1>See the whole institution.<br /><span>Start with what matters now.</span></h1><p>Explore what is available, what is developing and where Madaar is heading.</p><div className="product-legend"><span>Available: implemented capability</span><span>Developing: partial or expanding</span><span>Planned: future direction</span></div><p className="product-support-copy">Institution Workspace is in pilot. Talk to us about access for your team.</p><nav className="product-jump-links" aria-label="Explore products">{sections.map(section => <a href={`#${section.id}`} key={section.id}>{section.title}</a>)}</nav></header>
    {sections.map(section => <section key={section.id} id={section.id} className={`product-catalogue-section${section.preview ? ' product-split' : ' product-catalogue-section--compact'}`} aria-labelledby={`${section.id}-title`} data-public-reveal="">
      <div><span className="product-index" aria-hidden="true">{section.number}</span><h2 id={`${section.id}-title`}>{section.title}</h2><p>{section.intro}</p><CapabilityList items={section.items} />{section.managed && <ManagedExamCTA className="madaar-button" />}{section.id === 'results-reporting' && <div className="product-report-flow"><span>Submission</span><span>Objective grading</span><span>Controlled release</span><span>CSV / PDF / DOCX</span></div>}{section.id === 'teaching-learning' && <div className="product-report-flow"><span>Subjects · Available</span><span>Class interfaces · Developing</span><span>Learning resources · Planned</span></div>}</div>
      {section.preview && <ProductPreview variant={section.preview} />}
    </section>)}
    <section className="product-final-cta"><p className="product-eyebrow">Build from a stronger foundation</p><h2>Let’s talk about your institution.</h2><p>Find the right starting point for your team and your learners.</p><div className="madaar-actions"><Link to="/signup" className="madaar-button">Get Started</Link><Link to="/pricing" className="madaar-button madaar-button--outline">Explore Pricing</Link></div></section>
  </div></PublicLocaleTree>
}

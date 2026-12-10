import { Link } from 'react-router-dom'
import ManagedExamCTA from '../../components/common/ManagedExamCTA.jsx'
import ManagedExamRequest from '../../components/common/ManagedExamRequest.jsx'
import ProductPreview, { CapabilityBadge, CapabilityList } from '../../components/public/ProductPreview.jsx'
import { PublicLocaleTree } from '../../context/PublicLocaleContext.jsx'
import './landing.css'
import './madaar.css'
import './products.css'

export default function LandingPage() {
 return <PublicLocaleTree><div className="product-site product-home">
  <section className="product-hero" aria-labelledby="landing-title">
   <div className="product-hero-copy"><p className="product-eyebrow">The operating system for learner-centred institutions</p><h1 id="landing-title">Run your institution.<br /><span>Understand your learners.</span><br />Help them improve.</h1><p className="product-intro">Connected institutional tools. Deep assessment capability. A clearer path from evidence to improvement.</p><div className="madaar-actions"><Link to="/signup" className="madaar-button">Get Started</Link><Link to="/products" className="madaar-button madaar-button--outline">Explore the Platform</Link></div><p className="product-philosophy">Assess → Understand → Improve</p></div>
   <div className="product-hero-visual"><ProductPreview variant="institution" /><div className="product-visual-caption"><span>Built on assessment.</span><span>Growing with your institution.</span></div></div>
  </section>
  <section id="institution-workspace" className="product-connected" aria-labelledby="connected-title" data-public-reveal="">
   <header className="product-heading"><p className="product-eyebrow">Manage · Teach · Assess · Protect · Understand · Improve</p><h2 id="connected-title">One connected platform for the entire institution.</h2><p>Bring your people and assessments together, with a clear view of what comes next.</p><p className="product-support-copy">Institution Workspace is in pilot. Talk to us about access for your team.</p></header>
   <div className="product-pillars" data-public-reveal-group="">{[
    ['01', 'Operate', ['workspace', 'people', 'admissions', 'finance']],
    ['02', 'Teach', ['academics', 'attendance', 'teaching']],
    ['03', 'Assess & improve', ['assessment', 'results', 'intelligence']],
   ].map(([number, title, items]) => <article key={title} className="product-pillar" data-public-reveal=""><span className="product-index" aria-hidden="true">{number}</span><h3>{title}</h3><CapabilityList items={items} /></article>)}</div>
   <div className="product-inline-links"><Link to="/products">Discover all products</Link><Link to="/contact?interest=institution-pilot">Enquire about the pilot</Link><Link to="/signup">Get Started</Link></div>
  </section>
  <section id="how-it-works" className="product-split product-assessment" aria-labelledby="assessment-title" data-public-reveal="">
   <div><p className="product-eyebrow">Assessment is our foundation</p><h2 id="assessment-title">From the first question to the next decision.</h2><p>Prepare approved questions, schedule assessments and authorise candidates. Deliver with autosave and resume, then mark objective answers and publish results on your terms.</p><div className="product-route-strip"><span>Question bank</span><span>Quick Exam</span><span>Self-service assessments</span></div><CapabilityList items={['delivery', 'results']} /><Link className="product-text-link" to="/features">Explore assessment features →</Link></div>
   <ProductPreview variant="assessment" />
  </section>
  <section className="product-split product-integrity" aria-labelledby="integrity-title" data-public-reveal="">
   <ProductPreview variant="integrity" /><div><p className="product-eyebrow">Protect the process</p><h2 id="integrity-title">Integrity you can review.</h2><p>Controlled candidate access, server-authoritative deadlines and recorded browser events support a dependable examination process.</p><p>Page visibility, navigation attempts and copy, cut or context-menu signals provide context for review, with interruption consequences where configured.</p><div className="product-roadmap-note"><strong>Advanced proctoring is planned.</strong><CapabilityList items={['camera', 'microphone', 'proctoring']} /></div></div>
  </section>
  <section id="learner-first" className="product-split product-intelligence" aria-labelledby="learner-title" data-public-reveal="">
   <div><p className="product-eyebrow">Learners at the centre</p><h2 id="learner-title">Running the school is only half the job.</h2><p>The other half is understanding where learners need support, and helping them take the next step.</p><p>Result reporting is available today. Our planned intelligence connects subject trends, topic needs and educator-led follow-up.</p><CapabilityList items={['intervention']} /><Link className="product-text-link" to="/products#learner-intelligence">See the learner-first direction →</Link></div><ProductPreview variant="intelligence" />
  </section>
  <section id="managed-examinations" className="product-managed" aria-labelledby="managed-title" data-public-reveal="">
   <div><p className="product-eyebrow">Managed Examination</p><CapabilityBadge capability="managed" /><h2 id="managed-title">Your assessment.<br />Our operational expertise.</h2><p>For schools, organisations, competitions and programmes that want Madaar to operate the assessment technology.</p><ManagedExamCTA className="madaar-button" /></div><ol className="product-managed-steps">{['Provide questions and candidate information', 'We configure the examination', 'Candidates take the exam', 'Review results and reports'].map((text, i) => <li key={text}><span aria-hidden="true">0{i + 1}</span><strong>{text}</strong></li>)}</ol>
  </section>
  <section className="product-audiences" aria-labelledby="audience-title"><p className="product-eyebrow">Built for purposeful education</p><h2 id="audience-title">One platform. Many learning communities.</h2><ul className="product-audience-list">{['Schools & school groups', 'Madrasahs & Islamic Educational Institutes', 'Training & certification programmes', 'NGOs & youth programmes', 'Competitions', 'Tutorial/CBT centres'].map(audience => <li key={audience}>{audience}</li>)}</ul></section>
  <ManagedExamRequest /><p className="madaar-existing">Already have access? <Link to="/signin">Sign In</Link> or <Link to="/take-exam">Take an Exam</Link>.</p>
 </div></PublicLocaleTree>
}

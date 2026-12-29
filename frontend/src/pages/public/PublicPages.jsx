import MadaarMark from '../../components/common/MadaarMark.jsx'
export { PricingPage, ContactPage } from './CommercialPages.jsx'
import './madaar.css'
import { useState } from 'react'
import { signInErrorKind } from '../../services/session.js'
import { Link, useLocation } from 'react-router-dom'
import Badge from '../../components/common/Badge.jsx'
import Button from '../../components/common/Button.jsx'
import Card from '../../components/common/Card.jsx'
import Icon from '../../components/common/Icon.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import AuthenticatedAccess from '../../components/common/AuthenticatedAccess.jsx'
import { PublicLocaleTree } from '../../context/PublicLocaleContext.jsx'
import './public-pages.css'
import OnboardingPage from './OnboardingPage.jsx'
import AuthBrand from '../../components/common/AuthBrand.jsx'
import LogoWordmark from '../../components/common/LogoWordmark.jsx'
import { acquisitionSearch } from '../../utils/requestedPlan.js'

const capabilities = [
  ['Question Bank', 'Create, organise, review and reuse questions.', 'file'],
  ['Create Exams', 'Build examinations from approved questions and configure duration, marks and availability.', 'clipboard'],
  ['Online Examinations', 'Allow learners to take scheduled examinations through the candidate portal.', 'inbox'],
  ['Automatic Marking', 'Automatically mark supported objective question types.', 'chart'],
  ['Results Management', 'Generate, review and publish examination results.', 'layers'],
  ['Students & Classes', 'Organise learners into classes or cohorts.', 'users'],
  ['Examination Security', 'Use server-controlled timing, attempt limits, access rules and integrity controls.', 'staff'],
  ['Performance Reports', 'Understand examination performance using result-based reports.', 'chart'],
]

const workflow = [
  ['Set Up Your Institution', 'Add your institution and organise the people who manage assessments.', 'staff'],
  ['Create Questions', 'Build a question bank organised for the subjects and topics you teach.', 'file'],
  ['Create Examination', 'Choose approved questions and set the examination schedule and rules.', 'clipboard'],
  ['Students Take Exam', 'Learners access their scheduled examination through the candidate portal.', 'inbox'],
  ['Mark Submissions', 'Supported objective question types are marked automatically.', 'chart'],
  ['Review & Publish Results', 'Review completed results and release them when ready.', 'layers'],
  ['Understand Performance', 'Use result-based reports to see how assessments went.', 'chart'],
]

const workflowDetails = [
  {
    title: 'Set Up Your Institution, Staff, and Classes',
    copy: 'Get started without complicated administration. Add your institution details, organise staff and candidate groups, then prepare the subjects used for assessments.',
    points: ['Institution profile and contact details', 'Teachers, examiners and candidates', 'Groups and subject catalogues'],
    preview: 'institution',
  },
  {
    title: 'Create and Organize Your Questions',
    copy: 'Build questions for the subjects and topics you teach. Organise them for reuse and review question content before it is used in an examination.',
    points: ['Organise by subject and topic', 'Use supported objective question types', 'Review questions before use'],
    preview: 'questions',
  },
  {
    title: 'Create and Schedule Your Examination',
    copy: 'Select questions and configure the examination duration, marks, candidate access and availability window.',
    points: ['Choose questions for the assessment', 'Set duration and examination rules', 'Schedule the access window'],
    preview: 'assessment',
  },
  {
    title: 'Students Take the Exam Calmly Online',
    copy: 'Candidates see a focused examination screen with clear question navigation, review flags and a visible timer.',
    points: ['Access assigned examinations', 'Move between questions', 'Mark questions to review'],
    preview: 'candidate',
  },
  {
    title: 'Objective Questions Marked Automatically',
    copy: 'Supported objective responses are scored using the assessment answer key when an attempt is submitted.',
    points: ['Consistent scoring rules', 'Calculated candidate outcomes', 'Review results before release'],
    preview: 'marking',
  },
  {
    title: 'Review, Moderate, and Publish Results',
    copy: 'Staff can review completed outcomes and control when results become available to candidates.',
    points: ['Review results by candidate', 'Keep results private while reviewing', 'Publish when ready'],
    preview: 'results',
  },
  {
    title: 'Understand Student and Class Performance',
    copy: 'Use straightforward outcome summaries to review assessment performance by candidate group and subject.',
    points: ['Review score and grade distributions', 'Compare outcomes across groups', 'Identify areas for follow-up'],
    preview: 'reports',
  },
]

function PageIntro({ eyebrow, title, children, centered = false }) {
  return <PublicLocaleTree><header className={`public-page-intro${centered ? ' public-page-intro--centered' : ''}`}>
    <Badge variant="primary">{eyebrow}</Badge><h1>{title}</h1>{children && <p>{children}</p>}
  </header></PublicLocaleTree>
}

function CTASection({ title = 'Ready to manage your examinations with confidence?', copy = 'See how the platform can support your organisation.', children }) {
  return <PublicLocaleTree><section data-public-reveal="" className="public-cta"><div><p className="public-kicker public-kicker--light">Madaar</p><h2>{title}</h2><p>{copy}</p></div><div className="public-cta__actions">{children || <Button as={Link} to="/contact" variant="outline">Contact us</Button>}</div></section></PublicLocaleTree>
}

export function FeaturesPage() {
  const featureDetails = [
    { title: 'Build Your Question Bank', subtitle: 'Create and organise questions for every subject and topic.', icon: 'file', points: ['Organise questions by subject, topic and difficulty', 'Create supported objective question types', 'Review questions before using them in examinations', 'Import questions to prepare a reusable bank'], preview: 'question-bank' },
    { title: 'Create Better Examinations', subtitle: 'Build quizzes, tests, mock exams, term exams and other assessments.', icon: 'clipboard', points: ['Create class quizzes, end-of-term exams and assessments', 'Select approved questions or add new ones directly', 'Set examination duration, marks and availability', 'Schedule examinations for their intended candidates'], preview: 'exam-builder' },
    { title: 'Conduct Exams Online', subtitle: 'Give candidates a focused examination experience on desktop or mobile.', icon: 'inbox', points: ['Provide candidates access to their assigned examinations', 'Save responses as candidates work through questions', 'Navigate between questions and mark items for review', 'Submit responses when the examination is complete'], preview: 'candidate-exam' },
    { title: 'Mark Automatically', subtitle: 'Save time with automatic marking for supported objective questions.', icon: 'chart', points: ['Mark supported objective question types', 'Calculate outcomes from submitted answers', 'Review results before making them available', 'Use consistent marking rules across candidates'], preview: 'marking' },
    { title: 'Manage Results', subtitle: 'Review, publish and manage examination results from one place.', icon: 'layers', points: ['View results for completed examinations', 'Review candidate outcomes before publication', 'Publish results when they are ready', 'Keep candidate access aligned with release status'], preview: 'results' },
    { title: 'Understand Performance', subtitle: 'See clear result-based reports on examination outcomes.', icon: 'chart', points: ['Review outcomes by assessment and group', 'Compare subject results where available', 'Use score and grade distributions to review outcomes', 'Identify topics for further teaching or question review'], preview: 'reports' },
    { title: 'Manage Your Institution', subtitle: 'Keep learners, teachers, classes and subjects organised.', icon: 'users', points: ['Organise candidates within your institution', 'Assign staff the appropriate institution roles', 'Group learners into classes or cohorts', 'Configure institution subjects and examination access'], preview: 'institution' },
    { title: 'Protect Your Examinations', subtitle: 'Control access, timing, attempts and submitted answers.', icon: 'staff', points: ['Secure candidate access to assigned examinations', 'Use server-controlled examination timing', 'Apply attempt limits to reduce duplicate submissions', 'Lock submitted answers and record key security events'], preview: 'security' },
  ]

  return <PublicLocaleTree><div className="public-page public-features">
    <section className="features-hero" aria-labelledby="features-title">
      <div className="features-hero__inner">
        <Badge variant="primary"><span className="features-hero__dot" />School &amp; Institution Assessment Platform</Badge>
        <h1 id="features-title">Everything You Need to Run Better Assessments</h1>
        <p>Create questions, conduct examinations, mark submissions and publish results. Educational institutions can manage each stage in one place.</p>
        <div className="features-hero__actions"><Button as={Link} to="/signup">Get Started</Button><Button as={Link} to="/how-it-works" variant="outline">See How It Works</Button></div>
        <div className="features-audience-strip" aria-label="Organisations supported">
          {['Schools', 'Madrasahs & Islamic Institutes', 'CBT Centres', 'Training Organisations', 'Competitions'].map((label, index) => <span key={label}>{index > 0 && <i aria-hidden="true">•</i>}<b>{label}</b></span>)}
        </div>
      </div>
    </section>
    <div data-public-reveal="" className="features-promise"><span>One platform. Every stage: Create, Assess, Mark, Analyse, Improve.</span></div>

    <section className="features-detail-section" aria-labelledby="features-detail-title">
      <header data-public-reveal="" className="features-section-heading"><Badge variant="primary">Available now</Badge><h2 id="features-detail-title">Designed for Clarity, Built for Schools</h2><p>Everything you need to manage your institution&apos;s exams with confidence.</p></header>
      <div className="features-detail-list">
        {featureDetails.map((feature, index) => <article data-public-reveal="" className={`features-detail${index % 2 ? ' features-detail--reverse' : ''}`} key={feature.title}>
          <div className="features-detail__copy"><Badge variant="primary"><Icon name={feature.icon} size={13} />Feature {index + 1}</Badge><h3>{feature.title}</h3><p className="features-detail__subtitle">{feature.subtitle}</p><ul>{feature.points.map(point => <li key={point}><Icon name="check" size={15} />{point}</li>)}</ul></div>
          <FeaturePreview type={feature.preview} />
        </article>)}
      </div>
    </section>

    <section data-public-reveal="" className="available-capabilities" aria-label="Assessment capabilities available now">
      {['Institutional question bank', 'MCQ, multiple-select and true or false', 'Reusable approved questions', 'CSV question import', 'Assessment creation and scheduling', 'Timed online examinations', 'Resumable attempts where permitted', 'Automatic objective marking', 'Controlled result release', 'Institution roles, candidates and groups', 'Subjects and topics', 'Multiple institution workspaces', 'Examination integrity controls'].map((item, index) => <span className={index === 0 ? 'available-capabilities__lead' : ''} key={item}><i aria-hidden="true">✓</i>{item}</span>)}
    </section>

    <section className="feature-next-section" aria-labelledby="feature-next-title">
      <header data-public-reveal="" className="features-section-heading"><Badge variant="primary">Coming next</Badge><h2 id="feature-next-title">Richer question libraries. Faster assessment building.</h2><p>The question bank and assessment builder are already here. We’re developing richer ways to organise approved questions and assemble them into assessments.</p></header>
      <div data-public-reveal-group="" className="feature-next-grid">
        <article data-public-reveal="" className="feature-next-card gradient-card gradient-card--soft-blue">
          <div className="feature-next-copy"><span className="feature-roadmap-label">Coming next</span><h3>Smarter question banks</h3><p>Find and reuse approved questions through a richer structure for subject, class, term, topic, subtopic, difficulty and question type.</p></div>
          <div className="taxonomy-mock" role="img" aria-label="Illustrative question library taxonomy"><strong>Chemistry</strong><span>SS2</span><span>Term 1</span><span>Organic Chemistry</span><span>Hydrocarbons</span><small>Question type: Multiple choice</small><div><i>Easy</i><i>Medium</i><i>Hard</i></div></div>
        </article>
        <article data-public-reveal="" className="feature-next-card gradient-card gradient-card--soft-violet">
          <div className="feature-next-copy"><span className="feature-roadmap-label">Coming next</span><h3>Faster assessment creation</h3><p>Combine question banks, templates and structured question pools. Educators decide which questions reach learners.</p></div>
          <div className="builder-flow" role="img" aria-label="Illustrative assessment creation flow"><span>Question banks</span><b aria-hidden="true">+</b><span>Templates</span><b aria-hidden="true">+</b><span>Structured question pools</span><i aria-hidden="true">&gt;</i><strong className="builder-flow__result">Assessment</strong></div>
        </article>
      </div>
    </section>

    <section className="feature-roadmap-section" aria-labelledby="feature-roadmap-title">
      <header data-public-reveal="" className="features-section-heading"><Badge variant="primary">On our roadmap</Badge><h2 id="feature-roadmap-title">A broader learning journey, built with educator oversight</h2><p>These are future directions, not capabilities available today.</p></header>
      <div data-public-reveal-group="" className="feature-roadmap-grid">
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>WAEC &amp; JAMB preparation</h3><p>Connect classroom topics to progressive external-examination practice. Where licensed or otherwise permitted, relevant past questions could support current learning.</p><div className="roadmap-sequence"><span>WAEC</span><i>&gt;</i><span>Mathematics</span><i>&gt;</i><span>SS1</span><i>&gt;</i><span>Algebra practice</span></div><div className="mini-flow"><span>Attempt</span><i>&gt;</i><span>Analyse</span><i>&gt;</i><span>Find topic gaps</span><i>&gt;</i><span>Recommend practice</span><i>&gt;</i><span>Reassess</span></div><small>The platform is not affiliated with or endorsed by WAEC or JAMB unless a partnership is separately established.</small></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>Go beyond scores</h3><p>“What does this student understand, where are the gaps, and what should happen next?”</p><div className="score-contrast"><span>Today: What did the student score?</span><strong>Future: What do they understand, and what could help next?</strong></div><div className="insight-demo"><b>Illustrative example</b><span>Class average <strong>72%</strong></span><span>Strongest topic <strong>Algebra</strong></span><span>Needs attention <strong>Geometry</strong></span><span>Question difficulty <strong>Medium</strong></span></div></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>AI-assisted theory marking</h3><p>Model answers, marking schemes and educator-defined points could inform a suggestion. Educators retain the final grading decision.</p><div className="marking-demo"><strong>Student response</strong><span>+</span><b>Approved model answer</b><b>Marking points / rubric</b><span>Concept A: met. Concept B: met. Concept C: review.</span><span>&gt;</span><strong>Suggested evaluation</strong><span>&gt;</span><strong>Educator decision</strong></div></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>Richer bulk import</h3><p>CSV question import is available now. We plan to expand bulk workflows for richer document and spreadsheet formats.</p><div className="import-demo"><span>CSV <b>Available now</b></span><span>Documents <b>Future direction</b></span><span>Spreadsheets <b>Future direction</b></span></div></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>AI-assisted assessment creation</h3><p>Educators could review, edit, replace and approve suggested questions before anything reaches students.</p><div className="ai-review-flow"><div className="ai-review-flow__config"><span>Subject <b>Chemistry</b></span><span>Level <b>SS2</b></span><span>Topic <b>Organic Chemistry</b></span><span>Subtopic <b>Hydrocarbons</b></span><span>Difficulty <b>Medium</b></span><span>Questions <b>20</b></span></div><ol>{['Retrieve / Generate', 'Review', 'Edit', 'Replace', 'Approve', 'Students'].map(step => <li key={step}>{step}</li>)}</ol><strong>AI assists. The educator remains in control.</strong></div></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>Personalised practice and remediation</h3><p>Targeted follow-up could help learners work on a topic before progress is measured again.</p><div className="roadmap-sequence"><span>Assessment</span><i>&gt;</i><span>Weak topic</span><i>&gt;</i><span>Targeted practice</span><i>&gt;</i><span>Reassessment</span><i>&gt;</i><span>Improvement</span></div></article>
        <article data-public-reveal="" className="feature-roadmap-card"><span className="feature-roadmap-label">Roadmap</span><h3>Low-bandwidth and offline access</h3><p>Make assessment practical for institutions where reliable internet cannot always be guaranteed.</p><small>Full offline assessment is a future direction and is not available today.</small></article>
      </div>
      <p className="roadmap-parent-note">Parent and guardian access is also a future direction. It could provide authorised visibility into assessments, results, progress and academic performance.</p>
    </section>

    <section className="features-audiences" aria-labelledby="features-audiences-title"><div className="features-audiences__inner"><header data-public-reveal="" className="features-section-heading"><Badge variant="primary">Institutions We Serve</Badge><h2 id="features-audiences-title">Built for Your Learning Environment</h2><p>Structured assessment tools that adapt to diverse academic settings.</p></header><div data-public-reveal-group="" className="features-audience-grid">{[['Schools', 'Primary and secondary schools running regular assessments, mock exams and term examinations.', 'cap'], ['Madrasahs & Islamic Institutes', 'Institutions delivering Islamic studies, Arabic language, memorisation and core academic subjects.', 'book'], ['CBT Centres', 'Centres preparing learners for online tests and computer-based examinations.', 'inbox'], ['Training Organisations', 'Professional bodies and vocational institutions assessing learners through structured tests and certifications.', 'staff'], ['Competitions', 'Academic olympiads, inter-school quizzes and educational competitions with clear ranking and result release.', 'chart']].map(([title, description, icon], index) => <Card as="article" data-public-reveal="" className={`features-audience-card gradient-card gradient-card--${['soft-indigo', 'soft-blue', 'soft-violet'][index % 3]}`} key={title}><span className="public-icon"><Icon name={icon} size={21} /></span><h3>{title}</h3><p>{description}</p></Card>)}</div></div></section>

    <section data-public-reveal="" className="features-cta gradient-card gradient-card--deep" aria-labelledby="features-cta-title"><div><Badge variant="primary">Assessment made more manageable</Badge><h2 id="features-cta-title">Ready to Run Clearer, More Dependable Assessments?</h2><p>Explore how the platform can support your institution&apos;s examination workflow.</p></div><div className="features-cta__actions"><Button as={Link} to="/how-it-works" variant="outline">See How It Works</Button><Button as={Link} to="/contact">Contact Us</Button></div></section>
  </div></PublicLocaleTree>
}

function FeaturePreview({ type }) {
  const title = {
    'question-bank': 'Question editor preview', 'exam-builder': 'Assessment configuration', 'candidate-exam': 'Candidate examination preview',
    marking: 'Marking workflow', results: 'Results review', reports: 'Outcome overview', institution: 'Institution workspace', security: 'Examination safeguards',
  }[type]
  return <PublicLocaleTree><div className={`feature-preview feature-preview--${type}`} role="img" aria-label={`${title} illustration`}>
    {type === 'question-bank' && <><PreviewBar title="Question editor" badge="Multiple choice" /><div className="feature-preview__body"><div className="preview-meta"><span>Subject</span><b>Choose a subject</b><span>Topic</span><b>Choose a topic</b></div><div className="preview-prompt"><i /><i /><i /></div>{['Answer option', 'Answer option', 'Answer option', 'Answer option'].map((item, index) => <div className={`preview-option${index === 1 ? ' is-selected' : ''}`} key={`${item}-${index}`}><i />{item}</div>)}<div className="preview-explanation"><strong>Answer explanation</strong><i /><i /></div></div></>}
    {type === 'exam-builder' && <><PreviewBar title="Assessment configuration" badge="Draft" /><div className="feature-preview__body"><div className="preview-fields">{['Examination name', 'Class or cohort', 'Duration', 'Availability'].map(label => <div key={label}><span>{label}</span><i /></div>)}</div><div className="preview-schedule"><span>Selected questions</span><i /><span>Schedule window</span><i /></div></div></>}
    {type === 'candidate-exam' && <><PreviewBar title="Candidate examination" badge="In progress" /><div className="feature-preview__body"><div className="preview-question-head"><span>Question</span><span>Time remaining</span></div><div className="preview-prompt"><i /><i /></div>{['Response option', 'Response option', 'Response option'].map((item, index) => <div className={`preview-option${index === 0 ? ' is-selected' : ''}`} key={`${item}-${index}`}><i />{item}</div>)}<div className="preview-exam-controls"><span>Mark for review</span><b>Next question <Icon name="arrow" size={13} /></b></div></div></>}
    {type === 'marking' && <><PreviewBar title="Automatic marking" badge="Review available" /><div className="feature-preview__body"><div className="preview-summary"><div><span>Question type</span><strong>Objective</strong></div><div><span>Marking status</span><strong>Ready for review</strong></div></div>{['Submitted answers', 'Marking rules', 'Result review'].map((label, index) => <div className="preview-status-row" key={label}><i className={`preview-status-row__dot preview-status-row__dot--${index}`} /><span>{label}</span><b>{index === 0 ? 'Received' : index === 1 ? 'Applied' : 'Available'}</b></div>)}</div></>}
    {type === 'results' && <><PreviewBar title="Examination results" badge="Review before release" /><div className="feature-preview__body"><div className="preview-table-head"><span>Candidate</span><span>Outcome</span></div>{['Candidate result', 'Candidate result', 'Candidate result'].map((label, index) => <div className="preview-table-row" key={`${label}-${index}`}><span><i />{label}</span><b>{index === 0 ? 'Ready to review' : 'Pending review'}</b></div>)}<div className="preview-release"><Icon name="check" size={14} />Results remain private until released</div></div></>}
    {type === 'reports' && <><PreviewBar title="Assessment outcomes" badge="Selected assessment" /><div className="feature-preview__body"><div className="preview-chart"><div><i style={{ height: '42%' }} /><span>Subject</span></div><div><i style={{ height: '68%' }} /><span>Subject</span></div><div><i style={{ height: '55%' }} /><span>Subject</span></div><div><i style={{ height: '32%' }} /><span>Subject</span></div></div><div className="preview-report-footer"><span>Outcome distribution</span><b>Review results by group and subject</b></div></div></>}
    {type === 'institution' && <><PreviewBar title="Institution workspace" badge="Institution context" /><div className="feature-preview__body preview-institution-grid">{[['Learners', 'users'], ['Teachers & Examiners', 'staff'], ['Classes & Cohorts', 'layers'], ['Subjects', 'book']].map(([label, icon]) => <div key={label}><Icon name={icon} size={16} /><span>{label}</span><small>Manage within your institution</small></div>)}</div></>}
    {type === 'security' && <><PreviewBar title="Institutional safeguards" badge="Enabled" /><div className="feature-preview__body">{['Assigned candidate access', 'Server-controlled timing', 'Attempt limit', 'Submitted answer lock', 'Security audit events'].map((label, index) => <div className="preview-security-row" key={label}><Icon name={['users', 'clock', 'staff', 'check', 'file'][index]} size={15} /><span>{label}</span><b>{['Enforced', 'Active', 'Protected', 'Locked', 'Recorded'][index]}</b></div>)}</div></>}
  </div></PublicLocaleTree>
}

function PreviewBar({ title, badge }) {
  return <PublicLocaleTree><div className="feature-preview__bar"><div><i /><i /><i /></div><strong>{title}</strong><span>{badge}</span></div></PublicLocaleTree>
}

export function HowItWorksPage() {
  return <PublicLocaleTree><div className="public-how">
    <section className="workflow-hero">
      <div className="workflow-hero__copy">
        <Badge variant="primary">Dependable assessment workflows</Badge>
        <h1>How assessments work, from setup to final results</h1>
        <p>A clear, dependable walkthrough of how schools, colleges, madrasahs and training centres prepare and manage examinations from start to finish.</p>
        <div className="workflow-hero__actions"><Button as={Link} to="/signup">Get Started<Icon name="arrow" size={17} /></Button><Button as={Link} to="/features" variant="outline"><Icon name="layers" size={16} />Explore features</Button></div>
        <div className="workflow-hero__assurances"><span><Icon name="check" size={14} />Assessment-focused setup</span><span><Icon name="check" size={14} />Clear online exam room</span><span><Icon name="check" size={14} />Objective marking</span></div>
      </div>
      <WorkflowPreview type="candidate" hero />
    </section>

    <section className="workflow-overview" aria-labelledby="workflow-overview-title">
      <div data-public-reveal="" className="workflow-overview__heading"><div><p className="public-kicker">The complete examination journey</p><h2 id="workflow-overview-title">The 7-step assessment process</h2><p>A clear path for school administrators, teachers and examiners.</p></div><Badge variant="success"><Icon name="check" size={13} />Clear and well organised</Badge></div>
      <ol data-public-reveal-group="" className="workflow-overview__grid">{workflow.map(([title, , icon], index) => <li data-public-reveal="" className={`workflow-overview__step${index < 5 ? ` gradient-card gradient-card--${['soft-indigo', 'soft-blue', 'soft-violet'][index % 3]}` : ''}`} key={title}><span className="workflow-overview__top"><b>{String(index + 1).padStart(2, '0')}</b><Icon name={icon} size={16} /></span><strong>{['Set Up Institution', 'Create Questions', 'Build Exam', 'Take the Exam', 'Mark Papers', 'Publish Results', 'View Insights'][index]}</strong><span>{['Institution setup', 'Question bank', 'Exam schedule', 'Student room', 'Automatic tally', 'Staff review', 'Class reports'][index]}</span></li>)}</ol>
    </section>

    <section className="workflow-details" aria-label="Assessment process details">
      {workflowDetails.map((step, index) => <article data-public-reveal="" className={`workflow-detail${index % 2 ? ' workflow-detail--reverse' : ''}`} key={step.title}>
        <div className="workflow-detail__copy"><Badge variant="primary">Step {String(index + 1).padStart(2, '0')} · {['Institution setup', 'Question bank', 'Exam schedule', 'Student exam room', 'Automatic marking', 'Staff publication', 'Performance reports'][index]}</Badge><h2>{step.title}</h2><p>{step.copy}</p><ul>{step.points.map(point => <li key={point}><Icon name="check" size={15} />{point}</li>)}</ul></div>
        <WorkflowPreview type={step.preview} />
      </article>)}
    </section>

    <section className="bigger-picture" aria-labelledby="bigger-picture-title">
      <header data-public-reveal="" className="features-section-heading"><Badge variant="primary">The bigger picture</Badge><h2 id="bigger-picture-title">From what is taught to what learners understand</h2><p>An illustrative SS1 Mathematics journey. This is a product direction, not a live learning recommendation.</p></header>
      <div className="learning-cycle" aria-label="Plan, teach, assess, analyse, practise, improve and reassess">
        {['Plan', 'Teach', 'Assess', 'Analyse', 'Practise', 'Improve', 'Reassess'].map((step, index) => <div className={index === 2 ? 'learning-cycle__current' : ''} key={step}><span>0{index + 1}</span><strong>{step}</strong></div>)}<b className="learning-cycle__loop">Cycle continues</b>
      </div>
      <div data-public-reveal-group="" className="bigger-picture__grid">
        <article data-public-reveal="" className="learning-insight"><span className="feature-roadmap-label">Illustrative example · SS1 Mathematics · Algebra</span><h3>Look beyond the overall score</h3><strong className="learning-insight__score">72%</strong><div><span>Understands <b>Linear equations</b></span><span>Needs attention <b>Factorisation</b></span><span>Possible next step <b>Targeted practice</b></span></div></article>
        <article data-public-reveal="" className="learning-curriculum"><span className="feature-roadmap-label">Long-term direction</span><h3>Connect learning and assessment</h3><ol>{['What should be taught', 'What was taught', 'What was assessed', 'What students understood'].map((item, index) => <li key={item}><span>0{index + 1}</span><strong>{item}</strong></li>)}</ol></article>
      </div>
      <div className="external-prep-flow"><span>Classroom topic</span><i>then</i><span>Relevant practice</span><i>then</i><span>WAEC / JAMB-style preparation</span><small>Illustrative pathway. No affiliation or endorsement is implied.</small></div>
    </section>
    <section data-public-reveal="" className="workflow-cta gradient-card gradient-card--deep"><div><p className="public-kicker public-kicker--light">A more dependable assessment process</p><h2>Ready to manage assessments with confidence?</h2><p>Explore the assessment workflow or discuss pilot access for your institution.</p></div><div className="workflow-cta__actions"><Button as={Link} to="/signup" variant="outline">Get Started</Button><Button as={Link} to="/contact">Contact us</Button></div></section>
  </div></PublicLocaleTree>
}

function WorkflowPreview({ type, hero = false }) {
  const title = { institution: 'Institution setup', questions: 'Question bank', assessment: 'Examination configuration', candidate: 'Online examination', marking: 'Automatic marking', results: 'Results review', reports: 'Performance overview' }[type]
  const rows = {
    institution: [['Institution profile', 'Ready'], ['Staff and candidates', 'Organised'], ['Groups and subjects', 'Prepared']],
    assessment: [['Questions', 'Selected'], ['Duration and marks', 'Configured'], ['Candidate access', 'Scheduled']],
    marking: [['Objective responses', 'Scored'], ['Outcome totals', 'Calculated'], ['Staff review', 'Available']],
    results: [['Candidate outcomes', 'In review'], ['Publication status', 'Private'], ['Staff decision', 'Required']],
  }[type]
  return <PublicLocaleTree><div className={`workflow-preview${hero ? ' workflow-preview--hero' : ''} workflow-preview--${type}`} aria-hidden="true">
    <div className="workflow-preview__top"><span className="workflow-preview__brand"><i /><i /><i /></span><strong>{title}</strong><span className="workflow-preview__badge">{type === 'candidate' ? 'Preview' : 'Workspace'}</span></div>
    {type === 'candidate' ? <div className="workflow-preview__exam"><div className="workflow-preview__exam-meta"><span>Question 1</span><b><Icon name="clock" size={13} /> Time remaining</b></div><h3>Examination question</h3><div className="workflow-preview__text-lines"><i /><i /></div><div className="workflow-preview__answer is-selected"><i />Answer option</div><div className="workflow-preview__answer"><i />Answer option</div><div className="workflow-preview__answer"><i />Answer option</div><div className="workflow-preview__exam-footer"><span><Icon name="file" size={13} />Mark for review</span><b>Next question<Icon name="arrow" size={13} /></b></div></div>
      : type === 'questions' ? <div className="workflow-preview__question"><div className="workflow-preview__tags"><span>Subject</span><b>Question type</b><span>Topic</span><b>Difficulty</b></div><h3>Question editor</h3><div className="workflow-preview__text-lines"><i /><i /><i /></div>{[1, 2, 3, 4].map((item, index) => <div className={`workflow-preview__answer${index === 1 ? ' is-selected' : ''}`} key={item}><i />Answer option</div>)}<div className="workflow-preview__footnote">Answer explanation</div></div>
        : <div className="workflow-preview__workspace">{type === 'reports' ? <div className="workflow-preview__chart">{[58, 78, 42, 65, 33].map((height, index) => <i key={index} style={{ height: `${height}%` }} />)}</div> : <>{(rows || [['Assessment overview', 'Ready'], ['Review status', 'Available'], ['Next step', 'Continue']]).map(([label, status]) => <div className="workflow-preview__row" key={label}><span><i />{label}</span><b>{status}</b></div>)}</>}<div className="workflow-preview__summary"><span>Assessment workflow</span><i /><i /><i /></div></div>}
  </div></PublicLocaleTree>
}

export function AboutPage() {
  const principles = [
    ['Focused assessment tools', 'Examination tools stay centred on questions, delivery and results.', 'layers'],
    ['A calm student experience', 'A clear exam room with a visible timer and question review controls.', 'clock'],
    ['Teacher and staff control', 'Staff review results and control when outcomes are published.', 'staff'],
    ['Clear, actionable reports', 'Straightforward summaries help educators review assessment outcomes.', 'chart'],
  ]
  const audiences = [
    ['Schools & Colleges', 'Run classroom quizzes, weekly tests, mock exams and end-of-term assessments.', 'cap'],
    ['Madrasahs & Islamic Institutes', 'Organise student evaluations across Islamic studies, Arabic and core subjects.', 'book'],
    ['CBT & Tutorial Centres', 'Prepare computer-based testing and practice examination sessions.', 'inbox'],
    ['Training & Professional Programmes', 'Manage end-of-course assessments and certification checks.', 'staff'],
  ]
  return <PublicLocaleTree><div className="about-contact-page">
    <section className="about-contact-hero"><Badge variant="primary"><Icon name="check" size={14} />Dependable assessment workflows</Badge><h1>Empowering educational institutions to manage assessments with confidence</h1><p>We build accessible examination software for schools, Madrasahs, colleges, training providers and examination coordinators. Create questions, conduct exams, mark submissions and review results in one focused platform.</p><div className="about-contact-hero__pillars">{[['Question bank', 'Organised by subject & topic'], ['A focused exam room', 'For desktop & tablet'], ['Automatic marking', 'Supported objective questions'], ['Controlled results', 'Staff review before release']].map(([title, copy], index) => <div key={title}><strong>{title}</strong><span>{copy}</span></div>)}</div></section>

    <section data-public-reveal="" className="about-vision gradient-card gradient-card--deep" aria-labelledby="about-vision-title"><span className="feature-roadmap-label">Our direction</span><h2 id="about-vision-title">Beyond assessment</h2><p className="about-vision__lead">One connected platform for education.</p><p>We are building from a strong assessment foundation towards connected teaching, learning, academic management and institutional operations. Each area below is a future direction unless marked as available today.</p><div className="education-ecosystem"><div className="education-ecosystem__center">Assessment<br /><small>Available now</small></div>{[['Teaching', 'Future direction'], ['Learning', 'Future direction'], ['Student records', 'Future direction'], ['Academic management', 'Future direction'], ['Communication', 'Future direction'], ['Admissions & enrolment', 'Future direction'], ['Institutional operations', 'Future direction'], ['Performance intelligence', 'Future direction']].map(([label, status], index) => <article className={`education-ecosystem__item education-ecosystem__item--${index % 4}`} key={label}><strong>{label}</strong><small>{status}</small></article>)}</div></section>

    <section className="about-future" aria-labelledby="about-future-title"><header data-public-reveal="" className="features-section-heading"><Badge variant="primary">Future direction</Badge><h2 id="about-future-title">Connected tools for the wider academic journey</h2><p>These capabilities describe our longer-term direction and are not presented as available product features.</p></header><div data-public-reveal-group="" className="about-future-grid">
      <article data-public-reveal=""><h3>Academic management</h3><p>Classes, subjects, sessions, terms, curricula, timetables, attendance, continuous assessment, grading, report cards and academic records.</p></article>
      <article data-public-reveal=""><h3>Teaching and curriculum</h3><p>Institution-approved curriculum can connect to lesson planning and teaching resources over time.</p><div className="curriculum-connection">Approved curriculum <i>&gt;</i> Lesson planning <i>&gt;</i> Teaching materials <i>&gt;</i> Future AI-assisted presentations</div><div className="curriculum-connection">What should be taught <i>&gt;</i> What was taught <i>&gt;</i> What was assessed <i>&gt;</i> What students understood</div></article>
      <article data-public-reveal=""><h3>Student information and records</h3><p>Student profiles, enrolment, academic history, progression and institutional documentation.</p></article>
      <article data-public-reveal=""><h3>Learning and content</h3><p>Learning materials, assignments, resources, recorded lessons and structured learning activities.</p></article>
      <article data-public-reveal=""><h3>Examination preparation</h3><p>Progressive WAEC and JAMB-style practice alongside the institution’s regular academic programme. No affiliation is implied.</p></article>
      <article data-public-reveal=""><h3>Communication and engagement</h3><p>Announcements, educator-student communication, parent engagement and academic notifications.</p></article>
      <article data-public-reveal=""><h3>Admissions and enrolment</h3><p>Application, admission, onboarding and student enrolment workflows.</p></article>
      <article data-public-reveal=""><h3>Institutional operations</h3><p>Administrative tools designed for the needs of educational organisations.</p></article>
      <article data-public-reveal=""><h3>Payments and financial administration</h3><p>Potential institution-focused payment, fee and financial record workflows. This is not a general accounting product.</p></article>
      <article data-public-reveal=""><h3>Performance intelligence</h3><p>Connect teaching, assessment and academic information to support better-informed educational decisions.</p></article>
      <article data-public-reveal=""><h3>Classroom teaching resources</h3><p>Future teaching materials may include AI-assisted presentation resources, subject to educator review and control.</p></article>
    </div></section>

    <div className="about-contact-grid">
      <section data-public-reveal="" className="about-mission"><p className="public-kicker"><Icon name="file" size={14} />Our mission</p><h2>Making examination management straightforward, calm, and dependable for every educator.</h2><p>Running examinations often involves paper printing, complicated spreadsheets and hours spent tallying scores. Madaar brings question organisation, online exams, marking and results together in a clear assessment workflow.</p><div className="assessment-lifecycle"><div><strong>Assessment lifecycle</strong><span>Clear &amp; structured</span></div><ol>{['Create questions', 'Schedule exam', 'Take exam', 'Mark & publish', 'Review outcomes'].map((step, index) => <li key={step}><b>{index + 1}.</b> {step}</li>)}</ol></div></section>

      <section data-public-reveal="" className="about-contact-card" id="about-contact"><p className="public-kicker"><Icon name="inbox" size={14} />Direct engagement</p><h2>Let&apos;s talk</h2><p>Have a question about the platform or want to discuss your school, course or examination needs? Get in touch with the team.</p><Button as={Link} to="/contact" className="about-contact-card__button"><Icon name="arrow" size={16} />Contact us</Button><div className="about-contact-card__details"><div><span className="public-icon"><Icon name="inbox" size={17} /></span><p><strong>Enquiries</strong><span>Use the contact page to reach us.</span></p></div><div><span className="public-icon"><Icon name="staff" size={17} /></span><p><strong>For institutions</strong><span>Schools, training providers and exam teams.</span></p></div></div><div className="about-contact-card__status"><span>Assessment support</span><strong>Contact the team</strong></div></section>

      <section data-public-reveal-group="" className="about-metrics" aria-label="Platform capabilities">{[['Objective marking', 'Supported question types can be scored automatically.', 'check'], ['Online examination', 'Provide a focused examination experience for candidates.', 'clock'], ['Institution focus', 'Built around schools, centres and training programmes.', 'staff']].map(([title, copy, icon], index) => <article data-public-reveal="" className={`about-metric gradient-card gradient-card--${['soft-indigo', 'soft-blue', 'soft-violet'][index]}`} key={title}><span className="public-icon"><Icon name={icon} size={18} /></span><strong>0{index + 1}</strong><h3>{title}</h3><p>{copy}</p></article>)}</section>

      <section className="about-principles"><p className="public-kicker"><Icon name="check" size={14} />Guiding principles</p><h2>What we stand for</h2><div data-public-reveal-group="">{principles.map(([title, copy, icon], index) => <article data-public-reveal="" className={`gradient-card gradient-card--${['soft-indigo', 'soft-blue', 'soft-violet'][index % 3]}`} key={title}><h3><Icon name={icon} size={16} />{title}</h3><p>{copy}</p></article>)}</div></section>

      <section className="about-audiences"><p className="public-kicker"><Icon name="users" size={14} />Who we serve</p><h2>Built for diverse educational environments</h2><p>Support for classroom tests, training courses and independent examination programmes.</p><div data-public-reveal-group="">{audiences.map(([title, copy, icon], index) => <article data-public-reveal="" className={`gradient-card gradient-card--${['soft-indigo', 'soft-blue', 'soft-violet'][index % 3]}`} key={title}><h3><Icon name={icon} size={17} />{title}</h3><p>{copy}</p></article>)}</div></section>
      <section data-public-reveal="" className="about-trusted"><p>Designed for schools, centres and institutional educators</p><div>{['Schools', 'Colleges', 'Training', 'CBT centres', 'Examination teams'].map(name => <strong key={name}>{name}</strong>)}</div></section>
    </div>
    <section data-public-reveal="" className="about-closing gradient-card gradient-card--soft-violet"><p className="public-kicker">Built with education in view</p><h2>More than examination software.</h2><p>A connected platform to help educational institutions manage education and improve learning.</p><strong>Assessment is where we’re starting. Better education is where we’re going.</strong><Button as={Link} to="/features">Explore current features<Icon name="arrow" size={16} /></Button></section>
  </div></PublicLocaleTree>
}

export function SignInPage({ platformOnly = false }) {
  const location = useLocation()
  const returningToSetup = location.state?.from?.pathname === '/setup'
  const signupDestination = `/signup${acquisitionSearch(location.state?.from?.search || location.search)}`
  const { user, loading, signIn } = useAuth()
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [persona, setPersona] = useState(location.state?.from?.pathname?.startsWith('/student') ? 'student' : 'staff')
  const [personaChosen, setPersonaChosen] = useState(false)
  async function handleSubmit(event) {
    event.preventDefault()
    if (submitting) return
    setError('')
    const fields = new FormData(event.currentTarget)
    const email = String(fields.get('email') || '').trim()
    const password = String(fields.get('password') || '')
    if (!email || !password) { setError('Enter your email address and password.'); return }
    setSubmitting(true)
    try {
      await signIn({ email, password })
    } catch (requestError) {
      const kind = signInErrorKind(requestError)
      setError(kind === 'credentials' ? 'Email or password is incorrect.'
        : kind === 'email' ? 'Enter a valid email address.'
        : kind === 'throttled' ? 'Too many sign-in attempts. Try again shortly.'
        : ['connection', 'server'].includes(kind) ? 'The server is temporarily unavailable or starting up. Please try again.'
        : 'We couldn’t sign you in right now. Please try again.')
    } finally {
      setSubmitting(false)
    }
  }
  if (user) return <AuthenticatedAccess platformOnly={platformOnly} preferredPortal={personaChosen ? persona : null} />
  const connectionStatus = <>{loading && !submitting && <p className="auth-connection" role="status">Checking your session. You can sign in while the server starts.</p>}{submitting && <p className="auth-connection" role="status">Connecting securely. The server may take a moment to start.</p>}</>
  const credentialsForm = <form className="public-form" onSubmit={handleSubmit} noValidate><label className="form-field"><span className="form-label">Email address</span><input className="form-control" type="email" name="email" autoComplete="username" required /></label><label className="form-field"><span className="form-label">Password</span><div className="auth-password"><input className="form-control" type={showPassword ? 'text' : 'password'} name="password" autoComplete="current-password" required /><button type="button" aria-label={showPassword ? 'Hide password' : 'Show password'} onClick={() => setShowPassword(value => !value)}><Icon name="eye" size={18} /></button></div></label>{error && <p className="auth-error" role="alert">{error}</p>}<Button type="submit" loading={submitting} className="auth-submit">Sign In<Icon name="arrow" size={17} /></Button></form>
  if (platformOnly) return <PublicLocaleTree>
    <section className="platform-signin" aria-labelledby="platform-signin-title">
      <LogoWordmark />
      <header className="platform-signin__heading">
        <h1 id="platform-signin-title">Platform Administrator</h1>
        <p>Use your authorized platform administrator account.</p>
      </header>
      {connectionStatus}
      {credentialsForm}
      <Link className="platform-signin__back" to="/">Back to website</Link>
    </section>
  </PublicLocaleTree>
  return <PublicLocaleTree><div className="public-page public-auth-page madaar-access"><AuthBrand />
    <section className="auth-form-panel"><div className="auth-form-wrap"><PageIntro eyebrow="Institutional access" title={returningToSetup ? 'Sign in to continue setting up your institution' : 'Sign in to your account'}>{returningToSetup ? 'Use your existing account to continue.' : 'Enter your details to continue.'}</PageIntro><fieldset className="auth-personas" disabled={submitting}><legend>Sign in as</legend><div className="auth-personas__options">{[['staff', 'Institution Staff', 'staff'], ['student', 'Student', 'users']].map(([value, label, icon]) => <button key={value} type="button" aria-pressed={persona === value} onClick={() => { setPersona(value); setPersonaChosen(true); setError('') }}><Icon name={icon} size={17} />{label}</button>)}</div></fieldset><p className="auth-persona-hint">{persona === 'student' ? 'Use the email account linked to your student record. Your institution provides account access.' : 'Use your Madaar account to continue to your institution workspace.'}</p>{connectionStatus}{credentialsForm}<div className="auth-discovery"><span>New to Madaar?</span><Link to={signupDestination}>Create your institution →</Link></div><p className="auth-exam-entry"><Link to="/take-exam">Take an Exam</Link><span>Exam code and PIN access is separate from account sign-in.</span></p><p className="auth-exam-entry"><Link to="/guardian/join">Guardian invitation</Link></p><p className="setup-help"><Link to="/">Back to website</Link></p></div></section></div></PublicLocaleTree>
}

export function SetupPage() {
  return <OnboardingPage />
}

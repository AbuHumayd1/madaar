// Public product truth. Preview numbers are synthetic, never customer metrics.
export const capabilityStatuses = {
  available: 'Available', developing: 'Developing', planned: 'Planned',
}

export const publicProductCapabilities = {
  workspace: { area: 'operate', name: 'Institution workspace', status: 'available', description: 'Onboarding, workspace selection and institution memberships.' },
  people: { area: 'operate', name: 'People & records', status: 'developing', description: 'Manage examination candidates today, with expanded student and staff records in development.' },
  admissions: { area: 'operate', name: 'Admissions', status: 'planned', description: 'A connected application and enrolment lifecycle.' },
  academics: { area: 'teach', name: 'Academic organisation', status: 'developing', description: 'Organise subjects and groups today; class views and academic sessions are developing.' },
  teaching: { area: 'teach', name: 'Teaching & learning', status: 'planned', description: 'Learning resources, coursework and file assignments.' },
  attendance: { area: 'teach', name: 'Attendance & timetable', status: 'planned', description: 'Daily attendance and coordinated teaching schedules.' },
  assessment: { area: 'assess', name: 'Assessment', status: 'available', description: 'Question banks, preparation, review, approval, scheduling and candidate eligibility.' },
  delivery: { area: 'assess', name: 'Exam delivery', status: 'available', description: 'Quick Exam and self-service assessments with autosave, resume, randomisation and durable submission.' },
  integrity: { area: 'protect', name: 'Browser integrity', status: 'available', description: 'Candidate authorization, server-authoritative timing and browser integrity event recording.' },
  camera: { area: 'protect', name: 'Camera monitoring', status: 'planned', description: 'Future camera-based evidence, not available today.' },
  microphone: { area: 'protect', name: 'Microphone monitoring', status: 'planned', description: 'Future audio evidence, not available today.' },
  proctoring: { area: 'protect', name: 'Advanced proctoring', status: 'planned', description: 'Live review, richer evidence and institutional integrity policies.' },
  results: { area: 'understand', name: 'Results & reporting', status: 'available', description: 'Asynchronous objective grading, controlled publication and CSV, PDF and DOCX report exports.' },
  intelligence: { area: 'improve', name: 'Learner intelligence', status: 'planned', description: 'Topic insights and learner-support signals beyond current result reporting.' },
  intervention: { area: 'improve', name: 'Intervention workflows', status: 'planned', description: 'Educator-led follow-up and remediation workflows.' },
  finance: { area: 'operate', name: 'Finance & communication', status: 'planned', description: 'Institutional finance records and connected communications.' },
  managed: { area: 'assess', name: 'Managed Examination', status: 'available', description: 'Madaar operates the assessment technology for your school, organisation, competition or programme.' },
  student: { area: 'teach', name: 'Student Portal', status: 'developing', description: 'Candidate examination access exists; a broader student experience is developing.' },
  parent: { area: 'teach', name: 'Parent Portal', status: 'planned', description: 'Guardian relationships and authorised progress visibility.' },
  automation: { area: 'improve', name: 'Automation & Madaar Agent', status: 'planned', description: 'Future assistance and institutional rules; no agent or general automation engine is available today.' },
}

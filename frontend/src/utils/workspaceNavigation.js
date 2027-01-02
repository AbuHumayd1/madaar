import { canAccessWorkspaceCapability } from './staffCapabilities.js'

// Only implemented destinations; future domains can extend these groups.
export const workspaceNavigation = [
  { id: 'home', label: ['Home', 'الرئيسية'], items: [
    ['/app', 'Dashboard', 'لوحة المؤسسة', 'home', 'dashboard', true],
    ['/app/operations', 'Daily Operations', 'العمليات اليومية', 'chart', 'attendance'],
  ] },
  { id: 'people', label: ['People', 'الأفراد'], items: [['/app/students', 'Students', 'الطلاب', 'users', 'candidates'], ['/app/staff', 'Staff', 'الموظفون', 'staff', 'memberships']] },
  { id: 'academics', label: ['Academics', 'الشؤون الأكاديمية'], items: [
    ['/app/academic', 'Academic Sessions', 'الجلسات الأكاديمية', 'clock', 'institution_settings'], ['/app/academic-periods', 'Terms / Periods', 'الفترات الدراسية', 'clock', 'institution_settings'],
    ['/app/classes', 'Classes / Cohorts', 'الفصول والمجموعات', 'layers', 'groups'], ['/app/subjects', 'Subjects', 'المواد', 'book', 'subjects'],
    ['/app/teacher-assignments', 'Teacher Assignments', 'تكليفات المعلمين', 'staff', 'institution_settings'], ['/app/enrolments', 'Enrolments', 'التسجيلات', 'users', 'institution_settings'],
    ['/app/report-cards', 'Report Cards', 'بطاقات التقارير', 'file', 'report_cards'],
    ['/app/timetable', 'Timetable', 'الجدول الدراسي', 'clock', 'timetable'], ['/app/attendance', 'Attendance', 'الحضور', 'check', 'attendance'],
  ] },
  { id: 'assessment', label: ['Assessment', 'التقييم'], items: [['/app/questions', 'Question Bank', 'بنك الأسئلة', 'file', 'questions'], ['/app/exams', 'Assessments', 'التقييمات', 'clipboard', 'assessments'], ['/app/submissions', 'Submissions / Marking', 'التسليمات والتصحيح', 'inbox', 'submissions'], ['/app/results', 'Results', 'النتائج', 'chart', 'results']] },
  { id: 'insights', label: ['Insights', 'الرؤى'], items: [['/app/reports', 'Reports', 'التقارير', 'chart', 'reports']] },
  { id: 'administration', label: ['Administration', 'الإدارة'], items: [['/app/settings', 'Institution Settings', 'إعدادات المؤسسة', 'settings', 'institution_settings']] },
]
export function navigationForWorkspace(role, mode, capabilities) {
  if (role === 'teacher') {
    const items = [
      ['/app', 'My Teaching Day', 'يوم التدريس', 'home', 'dashboard', true],
      ['/app/classes', 'My Classes', 'فصولي', 'layers', 'groups'],
      ['/app/timetable', 'My Timetable', 'جدولي', 'clock', 'timetable'],
      ['/app/attendance', 'Attendance', 'الحضور', 'check', 'attendance'],
      ['/app/exams', 'Assessments', 'التقييمات', 'clipboard', 'assessments'],
    ].filter(item => canAccessWorkspaceCapability(role, item[4], mode) &&
      (!['timetable', 'attendance'].includes(item[4]) || !capabilities || capabilities[item[4]]?.allowed === true))
    if (mode !== 'managed_exam' && capabilities?.curriculum?.allowed === true) items.push(
      ['/app/learning/schemes', 'Schemes of Work', 'خطط العمل', 'book', 'curriculum'],
      ['/app/learning/plans', 'Plan Lessons', 'تخطيط الدروس', 'book', 'curriculum'],
      ['/app/learning/deliveries', 'Record Lesson', 'تسجيل الدرس', 'check', 'curriculum'],
      ['/app/learning/coverage', 'Curriculum Coverage', 'تغطية المنهج', 'chart', 'curriculum'],
    )
    if (mode !== 'managed_exam' && capabilities?.curriculum?.allowed !== true) items.push(
      ['/app/learning', 'Teaching & Learning', 'التدريس والتعلم', 'book', 'curriculum'],
    )
    if (mode !== 'managed_exam' && capabilities?.parent_portal?.allowed === true) items.push(['/app/guardians', 'Guardians', 'أولياء الأمور', 'users', 'parent_portal'])
    items.push(['/account/password', 'Account & Settings', 'الحساب والإعدادات', 'settings', 'account'])
    return [{ id: 'teacher', label: ['Teaching', 'التدريس'], items }]
  }
  const teacherPaths = new Set(['/app', '/app/attendance', '/app/timetable', '/app/exams', '/app/submissions'])
  const groups = workspaceNavigation.map(group => ({ ...group, items: group.items.filter(item => (
    canAccessWorkspaceCapability(role, item[4], mode) &&
    (role !== 'teacher' || teacherPaths.has(item[0])) &&
    (!['timetable', 'attendance'].includes(item[4]) || !capabilities || capabilities[item[4]]?.allowed === true) &&
    (item[4] !== 'report_cards' || capabilities?.report_cards?.allowed === true)
  )).map(item => {
    if (role === 'teacher' && item[0] === '/app') return [item[0], 'My day', 'يومي', ...item.slice(3)]
    if (mode !== 'managed_exam') return item
    const labels = { '/app': ['Overview', 'نظرة عامة'], '/app/students': ['Candidates', 'المرشحون'], '/app/exams': ['Exams', 'الاختبارات'], '/app/submissions': ['Submissions', 'التسليمات'] }[item[0]]
    return labels ? [item[0], ...labels, ...item.slice(3)] : item
  }) })).filter(group => group.items.length).map(group => (
    role === 'teacher' && group.id === 'academics'
      ? { ...group, label: ['Teaching', 'التدريس'] }
      : group
  ))
  if (role === 'teacher') {
    const teachingGroup = groups.find(group => group.id === 'academics')
    const attendance = teachingGroup?.items.find(item => item[0] === '/app/attendance')
    if (attendance) {
      teachingGroup.items = teachingGroup.items.filter(item => item !== attendance)
      groups.find(group => group.id === 'home')?.items.push(attendance)
    }
  }
  if (['institution_admin', 'platform_admin'].includes(role) && mode !== 'managed_exam' && capabilities?.curriculum?.allowed === true) {
    groups.push({ id: 'learning', label: ['Teaching & Learning', 'التدريس والتعلم'], items: [
      ['/app/learning/schemes', 'Schemes of Work', 'خطط العمل', 'book', 'curriculum'],
      ['/app/learning/plans', 'Lesson Plans', 'خطط الدروس', 'book', 'curriculum'],
      ['/app/learning/deliveries', 'Lesson Delivery', 'تسجيل التدريس', 'check', 'curriculum'],
      ['/app/learning/coverage', 'Curriculum Coverage', 'تغطية المنهج', 'chart', 'curriculum'],
    ] })
  }
  if (['institution_admin', 'platform_admin'].includes(role) && mode !== 'managed_exam' && capabilities?.curriculum?.allowed !== true) {
    groups.push({ id: 'learning', label: ['Teaching & Learning', 'التدريس والتعلم'], items: [
      ['/app/learning', 'Teaching & Learning', 'التدريس والتعلم', 'book', 'curriculum'],
    ] })
  }
  if (['institution_admin', 'platform_admin', 'examiner'].includes(role) && mode !== 'managed_exam' &&
      (capabilities?.advanced_assessment?.allowed === true || capabilities?.advanced_integrity?.allowed === true)) {
    const item = ['/app/assessment-intelligence', 'Assessment Intelligence', 'ذكاء التقييم', 'chart', 'advanced_assessment']
    const insights = groups.find(group => group.id === 'insights')
    if (insights) insights.items.push(item)
    else groups.push({ id: 'intelligence', label: ['Insights', 'الرؤى'], items: [item] })
  }
  if (['institution_admin', 'platform_admin', 'examiner'].includes(role) && mode !== 'managed_exam' &&
      capabilities?.external_exam_readiness?.allowed === true) {
    const item = ['/app/exam-readiness', 'Exam Readiness', 'الاستعداد للاختبارات', 'clipboard', 'external_exam_readiness']
    const insights = groups.find(group => group.id === 'insights')
    if (insights) insights.items.push(item)
    else groups.push({ id: 'readiness', label: ['Insights', 'الرؤى'], items: [item] })
  }
  if (['institution_admin', 'platform_admin'].includes(role) && mode !== 'managed_exam' && capabilities?.parent_portal?.allowed === true) {
    groups.find(group => group.id === 'people')?.items.push(['/app/guardians', 'Guardians', 'أولياء الأمور', 'users', 'parent_portal'])
  }
  if (['institution_admin', 'platform_admin'].includes(role) && mode !== 'managed_exam' && capabilities?.learner_intelligence?.allowed === true) {
    const item = ['/app/learner-intelligence', 'Learner Intelligence', 'ذكاء التعلم', 'chart', 'learner_intelligence']
    const insights = groups.find(group => group.id === 'insights')
    if (insights) insights.items.push(item)
    else groups.push({id:'learner-intelligence', label:['Insights','الرؤى'], items:[item]})
  }
  return groups.filter(group => group.items.length)
}

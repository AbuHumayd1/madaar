/* English and Arabic pairs, passed to the interface language helper. */
export const flagWords = {
  corrected: ['Corrected after review', 'صُحِّح بعد المراجعة'],
  very_hard: ['Very hard', 'صعب جدًا'],
  very_easy: ['Very easy', 'سهل جدًا'],
  negative_discrimination: ['Stronger learners did worse', 'أداء المتفوقين أضعف'],
  check_answer_key: ['Check the answer key', 'تحقق من مفتاح الإجابة'],
  weak_distractor: ['A wrong option is rarely chosen', 'خيار خاطئ نادر الاختيار'],
  often_skipped: ['Often skipped', 'يُترك كثيرًا'],
  invalid_answers: ['Some answers could not be graded', 'تعذر تصحيح بعض الإجابات'],
}
export const levelWords = {
  easy: ['Easy', 'سهل'], medium: ['Medium', 'متوسط'], hard: ['Hard', 'صعب'],
  low: ['Low', 'منخفض'], high: ['High', 'مرتفع'],
}
export const kindWords = {
  answer_key: ['Replace the correct answer', 'استبدال الإجابة الصحيحة'],
  also_accept: ['Also accept other options', 'قبول خيارات إضافية'],
  full_marks: ['Award full marks to everyone', 'منح الدرجة الكاملة للجميع'],
  candidate_marks: ['Moderate one candidate’s mark', 'مراجعة درجة مرشح واحد'],
}
export const statusWords = {
  pending: ['Awaiting approval', 'بانتظار الاعتماد'], applied: ['Applied', 'مطبّق'],
  rejected: ['Rejected', 'مرفوض'], reverted: ['Reverted', 'تم التراجع'],
  open: ['Open', 'مفتوحة'], under_review: ['Under review', 'قيد المراجعة'],
  resolved: ['Resolved', 'تمت المعالجة'], dismissed: ['Dismissed', 'تم الاستبعاد'],
  in_progress: ['In progress', 'قيد الأداء'], submitted: ['Submitted', 'مُسلّمة'],
  expired: ['Time expired', 'انتهى الوقت'], cancelled: ['Cancelled', 'ملغاة'],
  not_queued: ['Not queued', 'غير مدرجة'], processing: ['Processing', 'قيد المعالجة'],
  retry_pending: ['Waiting to retry', 'بانتظار إعادة المحاولة'], completed: ['Completed', 'مكتملة'],
}
export const categoryWords = {
  focus_loss: ['Leaving the exam screen', 'مغادرة شاشة الاختبار'],
  content_copying: ['Copying or capturing content', 'نسخ المحتوى أو التقاطه'],
  impersonation: ['Identity or impersonation', 'الهوية أو انتحالها'],
  collusion: ['Collusion or outside help', 'التواطؤ أو مساعدة خارجية'],
  technical: ['Technical disruption', 'خلل تقني'],
  other: ['Other', 'أخرى'],
}
export function insightSentence(item, l) {
  const questions = (item.questions || []).join('، ')
  const list = (item.questions || []).join(', ')
  return {
    unmarked: () => l(`Finished attempts without a result: ${item.count}. Open Marking to grade them.`, `محاولات منتهية بلا نتيجة: ${item.count}. افتح التصحيح لتصحيحها.`),
    review_questions: () => l(`Check the answer key for question ${list} before releasing results.`, `تحقق من مفتاح الإجابة للسؤال ${questions} قبل نشر النتائج.`),
    hard_questions: () => l(`Most learners missed question ${list}. Consider reteaching it.`, `أخطأ معظم المتعلمين في السؤال ${questions}. يُستحسن إعادة شرحه.`),
    weak_topic: () => l(`Learning gap: “${item.name}” averaged ${item.score}%.`, `فجوة تعلّم: متوسط «${item.name}» هو ${item.score}٪.`),
    low_pass_rate: () => l(`Only ${item.score}% passed. Review teaching coverage and the pass mark.`, `نسبة النجاح ${item.score}٪ فقط. راجع تغطية التدريس ودرجة النجاح.`),
    small_sample: () => l(`Only ${item.count} results, so question warnings are not shown yet.`, `النتائج ${item.count} فقط، لذا لا تُعرض تنبيهات الأسئلة بعد.`),
  }[item.code]?.() || ''
}

import QuestionsPage from './QuestionsPage.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import Icon from '../../components/common/Icon.jsx'

// Keep parked question/import implementations intact; this owns presentation only.
export default function QuestionBankWorkspace() {
  const { label: t } = useLanguageMode()
  return <section className="question-bank-workspace"><header className="workspace-page-heading"><span className="workspace-section-icon" aria-hidden="true"><Icon name="file" /></span><div><span className="workspace-overline">{t('Assessment', 'التقييم')}</span><h1>{t('Question Bank', 'بنك الأسئلة')}</h1><p>{t('Organise reusable questions, review quality and prepare assessments.', 'نظّم الأسئلة القابلة لإعادة الاستخدام وراجع جودتها وجهّز التقييمات.')}</p></div></header><QuestionsPage /></section>
}

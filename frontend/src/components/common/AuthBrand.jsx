import LogoWordmark from './LogoWordmark.jsx'
import { PublicLocaleTree } from '../../context/PublicLocaleContext.jsx'
import '../../pages/public/access-foundation.css'

export default function AuthBrand({ setup = false }) {
  return <PublicLocaleTree><aside className="auth-brand" aria-label="Madaar">
    <div className="auth-brand__identity"><LogoWordmark light to="/" /><span className="auth-brand__edition">{setup ? 'Set up your institution' : 'Your Madaar workspace'}</span></div>
    <div className="auth-brand__story"><p className="auth-brand__eyebrow">Built around your learners</p><p className="auth-brand__proposition">Run your institution.<br /><span>Understand your learners.</span><br />Help them improve.</p><p className="auth-brand__description">One connected foundation for your institution, teaching and assessment.</p>
      <div className="auth-brand__connections" aria-hidden="true"><span>Institution</span><i /><span>Teaching</span><i /><span>Assessment</span><i /><span>Progress</span></div>
    </div><p className="auth-brand__philosophy"><span>Assess</span><b aria-hidden="true">→</b><span>Understand</span><b aria-hidden="true">→</b><span>Improve</span></p>
  </aside></PublicLocaleTree>
}

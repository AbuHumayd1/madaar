import { useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import ThemeSwitch from '../components/common/ThemeSwitch.jsx'
import Drawer from '../components/common/Drawer.jsx'
import Icon from '../components/common/Icon.jsx'
import LogoWordmark from '../components/common/LogoWordmark.jsx'
import AccountMenu from '../components/common/AccountMenu.jsx'
import { useLanguageMode } from '../context/LanguageModeContext.jsx'
import useLearnerIntelligenceAccess from '../hooks/useLearnerIntelligenceAccess.js'
import useReadinessAccess from '../hooks/useReadinessAccess.js'
import LanguageModeControl from '../components/common/LanguageModeControl.jsx'

const navigation = [
  ['/student', 'Dashboard', 'home', true],
  ['/student/exams', 'My Exams', 'clipboard'],
  ['/student/results', 'My Results', 'chart'],
  ['/student/report-cards', 'Report Cards', 'file'],
]

function StudentNavigation({ onNavigate, mobile = false, readiness = false, intelligence = false }) {
  const { label } = useLanguageMode()
  const arabicLabels = { Dashboard: 'لوحة التحكم', 'My Exams': 'اختباراتي', 'My Results': 'نتائجي', 'Report Cards': 'بطاقات تقاريري', 'Exam Readiness': 'الاستعداد للاختبارات', 'My learning': 'تعلمي' }
  return (
    <nav className={mobile ? 'student-mobile-nav' : 'student-nav'} aria-label="Student navigation">
      {[...navigation, ...(readiness ? [['/student/exam-readiness', 'Exam Readiness', 'clipboard']] : []), ...(intelligence ? [['/student/learning', 'My learning', 'chart']] : [])].map(([to, english, icon, end]) => <NavLink key={to} to={to} end={end} title={english} onClick={onNavigate} className={({ isActive }) => `student-nav__link${isActive ? ' is-active' : ''}`}><Icon name={icon} /><span>{label(english, arabicLabels[english] || english)}</span></NavLink>)}
    </nav>
  )
}

export default function StudentLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const { pathname } = useLocation()
  const { direction } = useLanguageMode()
  const examMode = pathname === '/student/exam' || pathname.startsWith('/student/exam/')
  const readiness = useReadinessAccess(!examMode)
  const intelligence = useLearnerIntelligenceAccess(!examMode)
  const closeMenu = () => setMenuOpen(false)

  return (
    <div className={`student-layout${examMode ? ' student-layout--exam' : ''}`} dir={direction}>
      {!examMode && <Drawer open={menuOpen} onClose={closeMenu} title="Student menu" className="student-mobile-drawer">
        <StudentNavigation mobile onNavigate={closeMenu} readiness={readiness} intelligence={intelligence} />
        <ThemeSwitch /><LanguageModeControl />
      </Drawer>}

      <div className="student-workspace">
        {!examMode && <header className="student-topbar">
          <LogoWordmark to="/student" />
          <StudentNavigation readiness={readiness} intelligence={intelligence} />
          <div className="student-topbar__actions">
            <ThemeSwitch /><LanguageModeControl />
            <AccountMenu />
            <button className="icon-button student-menu-toggle" type="button" aria-label="Open student menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}><Icon name="menu" /></button>
          </div>
        </header>}
        <main className={`student-content${examMode ? ' student-content--exam' : ''}`}><Outlet /></main>
      </div>
    </div>
  )
}

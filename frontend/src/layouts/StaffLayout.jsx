import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import ThemeSwitch from '../components/common/ThemeSwitch.jsx'
import Drawer from '../components/common/Drawer.jsx'
import Icon from '../components/common/Icon.jsx'
import LogoWordmark from '../components/common/LogoWordmark.jsx'
import LanguageModeControl from '../components/common/LanguageModeControl.jsx'
import AccountMenu from '../components/common/AccountMenu.jsx'
import { useLanguageMode } from '../context/LanguageModeContext.jsx'
import { useWorkspace } from '../context/WorkspaceContext.jsx'
import { navigationForWorkspace } from '../utils/workspaceNavigation.js'
import '../styles/institution-workspace.css'
import InstitutionAccessGate from '../components/staff/InstitutionAccess.jsx'
import { planLabel } from '../utils/institutionAccess.js'

export function StaffNavigation({ onNavigate }) {
  const { label: t } = useLanguageMode()
  const { currentRole, currentWorkspace } = useWorkspace()
  const { pathname } = useLocation()
  return <nav className="app-navigation" aria-label={t('Institution navigation', 'تنقل المؤسسة')}>
    {navigationForWorkspace(currentRole, currentWorkspace?.institution.workspace_mode, currentWorkspace?.institution.access?.capabilities).map(group => {
      const active = group.items.some(([to, , , , , end]) => end ? pathname === to : pathname === to || pathname.startsWith(`${to}/`))
      const links = group.items.map(([to, en, ar, icon, , end]) => <NavLink key={to} to={to} end={end} title={t(en, ar)} onClick={onNavigate} className={({ isActive }) => `app-navigation__link${isActive ? ' is-active' : ''}`}><Icon name={icon} size={18} /><span>{t(en, ar)}</span></NavLink>)
      return ['home', 'teacher'].includes(group.id) ? <div className="workspace-nav-home" key={group.id}>{links}</div> : <details className={`workspace-nav-group workspace-nav-group--${group.id}`} key={`${group.id}:${pathname}`} open={active || group.id === 'people'}><summary>{t(...group.label)}<span aria-hidden="true">⌄</span></summary><div>{links}</div></details>
    })}
  </nav>
}

function WorkspaceIdentity({ mobile = false }) {
  const { label: t } = useLanguageMode()
  const { currentWorkspace, currentRole, workspaces, selectWorkspace, clearSelection } = useWorkspace()
  const role = { platform_admin: ['Platform administrator', 'مدير المنصة'], institution_admin: ['Workspace administrator', 'مدير المؤسسة'], teacher: ['Teacher', 'معلم'], examiner: ['Examiner', 'ممتحن'] }[currentRole] || [currentRole, currentRole]
  return <div className="institution-context"><span className="institution-context__label">{t(currentRole === 'platform_admin' ? 'Managing' : 'Current workspace', currentRole === 'platform_admin' ? 'إدارة' : 'المؤسسة الحالية')}</span>
    {workspaces.length > 1 ? <select className="workspace-switcher" aria-label={t('Select workspace', 'اختيار المؤسسة')} value={currentWorkspace?.institution.id || ''} onChange={event => selectWorkspace(event.target.value)}>{workspaces.map(item => <option key={item.institution.id} value={item.institution.id}>{item.institution.name}</option>)}</select> : <strong><bdi>{currentWorkspace?.institution.name}</bdi></strong>}
    <span className="workspace-role-label">{t(...role)}</span>{currentRole === 'platform_admin' && <Link className={`managed-context work-action-link${mobile ? " drawer-return-platform" : ""}`} to="/platform" onClick={clearSelection}>{t('Return to Platform', 'العودة إلى المنصة')}</Link>}
    {currentWorkspace?.institution.access && <span className="workspace-role-label">{planLabel(currentWorkspace.institution.access, t)}</span>}
  </div>
}

export default function StaffLayout() {
  const { direction, label: t } = useLanguageMode()
  const { currentWorkspace } = useWorkspace()
  const [menuOpen, setMenuOpen] = useState(false)
  const closeMenu = () => setMenuOpen(false)
  return <div className={`staff-layout institutional-shell${currentWorkspace?.institution.workspace_mode === 'managed_exam' ? ' staff-layout--managed' : ''}`} dir={direction}>
    <aside className="staff-sidebar"><LogoWordmark light to="/app" /><StaffNavigation /><div className="staff-sidebar__footer"><span className="sidebar-context-dot" /><span><bdi>{currentWorkspace?.institution.name}</bdi></span></div></aside>
    <Drawer open={menuOpen} onClose={closeMenu} title={t('Institution navigation', 'تنقل المؤسسة')} closeLabel={t('Close menu', 'إغلاق القائمة')} side={direction === 'rtl' ? 'right' : 'left'} className="staff-mobile-drawer"><div className="workspace-drawer-context"><WorkspaceIdentity mobile /></div><StaffNavigation onNavigate={closeMenu} /><ThemeSwitch /><LanguageModeControl /></Drawer>
    <div className="staff-workspace"><header className="staff-topbar workspace-command-bar"><button className="icon-button workspace-menu-button" type="button" aria-label={t('Open navigation', 'فتح القائمة')} aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}><Icon name="menu" /></button><WorkspaceIdentity /><div className="staff-topbar__actions"><ThemeSwitch /><LanguageModeControl /><AccountMenu /></div></header><main className="staff-content"><InstitutionAccessGate><Outlet key={currentWorkspace?.institution.id} /></InstitutionAccessGate></main></div>
  </div>
}

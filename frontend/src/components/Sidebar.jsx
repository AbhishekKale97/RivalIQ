import {
  Archive,
  ArrowLeft,
  Database,
  Settings,
  X,
} from 'lucide-react'
import './Sidebar.css'

const STUDIO_NAV_ITEMS = [
  { id: 'management', label: 'Data Studio', icon: Database, badge: 'Curate' },
  { id: 'story-archive', label: 'Story & Ingestion', icon: Archive },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export default function Sidebar({
  activeView,
  onSelectView,
  onExitStudio,
  mobileOpen,
  onCloseMobile,
}) {
  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}

      <aside className={`sidebar ${mobileOpen ? 'sidebar--open' : ''}`} aria-label="Curator Studio navigation">
        <div className="sidebar__brand">
          <div className="sidebar__logo-row">
            <div className="sidebar__logo-mark" aria-hidden="true">
              <svg viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
                <defs>
                  <linearGradient id="rivalGrad" x1="2" y1="2" x2="34" y2="34" gradientUnits="userSpaceOnUse">
                    <stop stopColor="#A855F7" />
                    <stop offset="1" stopColor="#38BDF8" />
                  </linearGradient>
                </defs>
                <rect x="2" y="2" width="32" height="32" rx="9" fill="#0F121D" stroke="url(#rivalGrad)" strokeWidth="1.75" />
                <path
                  d="M11 25V11H18.5C21.2 11 23 12.6 23 15.1C23 17.3 21.5 18.8 19.1 19.2L24.5 25M11 19.2H18.2"
                  stroke="url(#rivalGrad)"
                  strokeWidth="2.1"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <circle cx="25" cy="11.5" r="2.2" fill="#38BDF8" />
              </svg>
            </div>
            <div>
              <div className="sidebar__brand-name">
                Rival<span>IQ</span>
              </div>
              <div className="sidebar__brand-sub">CURATOR STUDIO (/STUDIO)</div>
            </div>
            <button
              type="button"
              className="sidebar__close-btn"
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
            >
              <X size={18} />
            </button>
          </div>
          <p className="sidebar__tagline">
            &ldquo;Every rivalry has a story. Never miss it.&rdquo;
          </p>
        </div>

        <nav className="sidebar__nav">
          <div className="sidebar__nav-label">Curator Tools</div>
          <ul className="sidebar__nav-list">
            {STUDIO_NAV_ITEMS.map((item) => {
              const Icon = item.icon
              const isActive = activeView === item.id
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`sidebar__nav-item ${isActive ? 'is-active' : ''}`}
                    onClick={() => {
                      onSelectView(item.id)
                      onCloseMobile()
                    }}
                  >
                    <Icon size={18} className="sidebar__nav-icon" />
                    <span className="sidebar__nav-text">{item.label}</span>
                    {item.badge && (
                      <span className="sidebar__nav-badge">{item.badge}</span>
                    )}
                  </button>
                </li>
              )
            })}
          </ul>
        </nav>

        <div className="sidebar__footer">
          <button
            type="button"
            className="sidebar__nav-item"
            onClick={() => {
              onExitStudio()
              onCloseMobile()
            }}
          >
            <ArrowLeft size={16} className="sidebar__nav-icon" />
            <span className="sidebar__nav-text">Return to Match Center</span>
          </button>
        </div>
      </aside>
    </>
  )
}

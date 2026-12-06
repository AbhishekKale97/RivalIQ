import { ArrowLeft, Menu, Trophy, Tv } from 'lucide-react'
import './Header.css'

export default function Header({
  esportsTitle,
  tournament,
  isStudioMode = false,
  onOpenMobileMenu,
  onExitStudio,
}) {
  return (
    <header className="main-header">
      <div className="main-header__left">
        {isStudioMode && (
          <button
            type="button"
            className="main-header__menu-btn"
            onClick={onOpenMobileMenu}
            aria-label="Open curator menu"
          >
            <Menu size={19} />
          </button>
        )}

        {!isStudioMode && (
          <div className="header-brand" aria-label="RivalIQ">
            <div className="header-brand__mark" aria-hidden="true">
              <svg viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
                <defs>
                  <linearGradient id="hdrRivalGrad" x1="2" y1="2" x2="34" y2="34" gradientUnits="userSpaceOnUse">
                    <stop stopColor="#A855F7" />
                    <stop offset="1" stopColor="#38BDF8" />
                  </linearGradient>
                </defs>
                <rect x="2" y="2" width="32" height="32" rx="9" fill="#0F121D" stroke="url(#hdrRivalGrad)" strokeWidth="1.75" />
                <path
                  d="M11 25V11H18.5C21.2 11 23 12.6 23 15.1C23 17.3 21.5 18.8 19.1 19.2L24.5 25M11 19.2H18.2"
                  stroke="url(#hdrRivalGrad)"
                  strokeWidth="2.1"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <circle cx="25" cy="11.5" r="2.2" fill="#38BDF8" />
              </svg>
            </div>
            <div className="header-brand__text">
              <span className="header-brand__name">
                Rival<span>IQ</span>
              </span>
              <span className="header-brand__tagline">
                Every rivalry has a story. Never miss it.
              </span>
            </div>
          </div>
        )}
      </div>

      <div className="main-header__right">
        <div className="main-header__badges">
          {esportsTitle && (
            <span className="header-pill header-pill--esports">
              <Tv size={13} />
              <span>{esportsTitle}</span>
            </span>
          )}
          {tournament && (
            <span className="header-pill header-pill--tournament">
              <Trophy size={13} />
              <span>{tournament}</span>
            </span>
          )}
        </div>

        {isStudioMode && (
          <button
            type="button"
            className="header-studio-btn is-back"
            onClick={onExitStudio}
          >
            <ArrowLeft size={14} />
            <span>Back to Match Center</span>
          </button>
        )}
      </div>
    </header>
  )
}

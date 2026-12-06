import { Award, Calendar, Gamepad2, Globe, Tv } from 'lucide-react'
import './SportMatchSelector.css'

function renderSportIcon(sport) {
  const sid = (sport?.sportId || '').toLowerCase()
  if (sid === 'bgmi') return <Gamepad2 size={14} />
  if (sid === 'cricket') return <Award size={14} />
  if (sport?.category === 'esports') return <Gamepad2 size={14} />
  return <Globe size={14} />
}

export default function SportMatchSelector({
  sports = [],
  selectedSportId,
  onSelectSport,
  matches = [],
  selectedMatchId,
  onSelectMatch,
}) {
  const activeSport =
    sports.find((s) => s.sportId === selectedSportId) || sports[0] || null

  return (
    <section className="sport-match-bar" aria-label="Sports and match selection">
      <div className="sport-match-bar__sports-row">
        <span className="sport-match-bar__label">Sports</span>
        <div className="sport-tabs" role="tablist" aria-label="Select sport">
          {sports.map((sport) => {
            const isSelected = sport.sportId === selectedSportId
            return (
              <button
                key={sport.sportId}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={`sport-tab ${isSelected ? 'is-active' : ''}`}
                onClick={() => onSelectSport?.(sport.sportId)}
                title={sport.fullName || sport.label}
              >
                <span className="sport-tab__icon" aria-hidden="true">
                  {renderSportIcon(sport)}
                </span>
                <span className="sport-tab__name">{sport.label}</span>
                <span className="sport-tab__count">{sport.matchCount}</span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="sport-match-bar__matches-row">
        <span className="sport-match-bar__label">
          {activeSport ? `${activeSport.label} Matches` : 'Matches'}
        </span>

        {matches.length > 0 ? (
          <div className="match-pills" role="list" aria-label="Select match">
            {matches.map((item) => {
              const isSelected = item.matchId === selectedMatchId
              const titleLine = item.matchLabel
                ? `${item.tournament} · ${item.matchLabel}`
                : item.stage || item.tournament
              const vsLine = `${item.teams?.left?.name || 'Team 1'} vs ${
                item.teams?.right?.name || 'Team 2'
              }`

              return (
                <button
                  key={item.matchId}
                  type="button"
                  role="listitem"
                  aria-pressed={isSelected}
                  className={`match-pill ${isSelected ? 'is-active' : ''}`}
                  onClick={() => onSelectMatch?.(item.matchId)}
                >
                  <span className="match-pill__meta">
                    <Tv size={12} aria-hidden="true" />
                    <span>{titleLine}</span>
                  </span>
                  <span className="match-pill__teams">{vsLine}</span>
                </button>
              )
            })}
          </div>
        ) : (
          <div className="match-pills__empty-inline">
            <Calendar size={13} aria-hidden="true" />
            <span>
              No {activeSport?.label || 'sport'} matches registered yet
            </span>
          </div>
        )}
      </div>
    </section>
  )
}

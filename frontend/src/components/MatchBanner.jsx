import { Calendar, Flame, MapPin, Shield, Swords, Trophy } from 'lucide-react'
import './MatchBanner.css'

export default function MatchBanner({ match }) {
  const { left, right } = match.teams

  return (
    <section className="match-banner" aria-label="Selected match overview">
      <div className="match-banner__meta-bar">
        <div className="match-banner__meta-group">
          <span className="match-meta-chip match-meta-chip--primary">
            <Trophy size={13} />
            <span>{match.stage || match.tournament}</span>
          </span>
          {match.matchLabel ? (
            <span className="match-meta-chip">
              <Calendar size={13} />
              <span>{match.matchLabel}</span>
            </span>
          ) : (
            <>
              {match.day != null && (
                <span className="match-meta-chip">
                  <Calendar size={13} />
                  <span>Day {match.day}</span>
                </span>
              )}
              {match.matchNumber != null && (
                <span className="match-meta-chip">
                  <Shield size={13} />
                  <span>Match {match.matchNumber}</span>
                </span>
              )}
            </>
          )}
          {match.map && (
            <span className="match-meta-chip">
              <MapPin size={13} />
              <span>{match.map}</span>
            </span>
          )}
        </div>

        <div className="match-banner__right-controls">
          {match.contestedLocation && (
            <span className="match-banner__rivalry-pill">
              <Flame size={13} />
              <span>{match.contestedLocation}</span>
            </span>
          )}
        </div>
      </div>

      <div className="match-banner__versus">
        <div className="team-card team-card--left">
          <div className="team-card__emblem team-card__emblem--soul" aria-hidden="true">
            <span>{left.shortName}</span>
          </div>
          <div className="team-card__info">
            <h2 className="team-card__name">{left.name}</h2>
            {left.dropZone && (
              <div className="team-card__drop">
                <MapPin size={13} />
                <span>{left.dropZone}</span>
              </div>
            )}
          </div>
        </div>

        <div className="versus-center">
          <div className="versus-center__badge">
            <Swords size={18} />
            <span>VS</span>
          </div>
          {match.rivalryTitle && (
            <span className="versus-center__sub">{match.rivalryTitle}</span>
          )}
        </div>

        <div className="team-card team-card--right">
          <div className="team-card__info team-card__info--right">
            <h2 className="team-card__name">{right.name}</h2>
            {right.dropZone && (
              <div className="team-card__drop">
                <MapPin size={13} />
                <span>{right.dropZone}</span>
              </div>
            )}
          </div>
          <div className="team-card__emblem team-card__emblem--og" aria-hidden="true">
            <span>{right.shortName}</span>
          </div>
        </div>
      </div>
    </section>
  )
}

import { useEffect, useState } from 'react'
import {
  AlertCircle,
  Archive,
  ArrowRight,
  Check,
  CheckCircle2,
  Cpu,
  Crosshair,
  ExternalLink,
  Link2,
  Loader2,
  MapPin,
  Radar,
  Server,
  Shield,
  Users,
  X,
} from 'lucide-react'
import {
  approveIngestionCandidate,
  fetchIngestionCandidates,
  rejectIngestionCandidate,
  serviceConfig,
  submitSourceForIngestion,
} from '../services/clutchService'
import './SecondaryViews.css'

export function DashboardView({ match, storyData, onGoToMatchCenter }) {
  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">RivalIQ Overview</span>
          <h1 className="subview-title">BGMS Season 5 Grand Finals Companion</h1>
          <p className="subview-desc">
            Connect in-game BGMI clashes with verified rivalry context, drop-location disputes,
            and tournament storytelling—without fabricated stats.
          </p>
        </div>
        <button
          type="button"
          className="subview-cta"
          onClick={onGoToMatchCenter}
        >
          <Crosshair size={16} />
          <span>Open Match Center</span>
          <ArrowRight size={15} />
        </button>
      </div>

      <div className="subview-grid subview-grid--3">
        <div className="info-tile">
          <div className="info-tile__label">Featured Matchup</div>
          <div className="info-tile__value">
            {match.teams.left.name} vs {match.teams.right.name}
          </div>
          <p className="info-tile__note">
            {match.stage} · Day {match.day}, Match {match.matchNumber} ({match.map})
          </p>
        </div>

        <div className="info-tile">
          <div className="info-tile__label">Contested Territory</div>
          <div className="info-tile__value">{match.contestedLocation}</div>
          <p className="info-tile__note">
            Bordering {match.teams.left.dropZone} and {match.teams.right.dropZone}
          </p>
        </div>

        <div className="info-tile">
          <div className="info-tile__label">Verified Context Entries</div>
          <div className="info-tile__value">{storyData.storyItems.length} Story Cards</div>
          <p className="info-tile__note">
            Distinguishing reported facts, attributed claims, and rule clarifications.
          </p>
        </div>
      </div>

      <div className="subview-panel">
        <div className="subview-panel__header">
          <h2>Active Broadcast Segment</h2>
          <span className="subview-pill">Manual Segment Controls</span>
        </div>
        <p className="subview-copy">
          Available broadcast window: <strong>{match.video.defaultStartLabel}</strong> to{' '}
          <strong>{match.video.defaultEndLabel}</strong>. Open Match Center to scrub the segment,
          trigger the "WHY THIS FIGHT MATTERS" story context card, or explore Ask RivalIQ.
        </p>
      </div>
    </div>
  )
}

export function RivalryRadarView({ match, onGoToMatchCenter }) {
  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">
            <Radar size={13} /> Rivalry Radar
          </span>
          <h1 className="subview-title">Active Drop-Zone Tension: Jonny Compound</h1>
          <p className="subview-desc">
            Tracking verified territorial context on {match.map} ahead of and during{' '}
            {match.stage}.
          </p>
        </div>
        <button type="button" className="subview-cta" onClick={onGoToMatchCenter}>
          <span>Watch Match Segment</span>
          <ArrowRight size={15} />
        </button>
      </div>

      <div className="subview-grid subview-grid--2">
        <div className="info-tile">
          <div className="info-tile__label">Erangel Drop Geometry</div>
          <div className="radar-map-row">
            <span className="zone-chip zone-chip--soul">
              <MapPin size={13} /> Team SouL: School / Apartments
            </span>
            <span className="zone-chip zone-chip--center">Jonny Compound</span>
            <span className="zone-chip zone-chip--og">
              <MapPin size={13} /> Orangutan: Rozhok
            </span>
          </div>
          <p className="info-tile__note">
            Because Jonny Compound sits directly between both squads&apos; landing zones, early
            rotations and compound control became a flashpoint.
          </p>
        </div>

        <div className="info-tile">
          <div className="info-tile__label">Automated Detection Status</div>
          <div className="info-tile__value">Manual Context Trigger (V1)</div>
          <p className="info-tile__note">
            Live minimap computer vision and multi-match rivalry heatmaps are planned for the
            upcoming FastAPI + Gemini pipeline. No synthetic rivalry scores are displayed.
          </p>
        </div>
      </div>
    </div>
  )
}

export function TeamsView({ teams, onGoToMatchCenter }) {
  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">
            <Users size={13} /> Teams in Focus
          </span>
          <h1 className="subview-title">Team SouL &amp; Orangutan</h1>
          <p className="subview-desc">
            Verified drop zones and players referenced in the Jonny Compound rivalry context.
          </p>
        </div>
        <button type="button" className="subview-cta" onClick={onGoToMatchCenter}>
          <span>Back to Match Center</span>
          <ArrowRight size={15} />
        </button>
      </div>

      <div className="subview-grid subview-grid--2">
        {teams.map((team) => (
          <div key={team.id} className="team-profile-card">
            <div className="team-profile-card__top">
              <span
                className={`team-profile-tag ${
                  team.id === 'team-soul' ? 'is-soul' : 'is-og'
                }`}
              >
                {team.shortTag}
              </span>
              <div>
                <h2 className="team-profile-card__name">{team.name}</h2>
                <div className="team-profile-card__drop">
                  Erangel Drop: <strong>{team.erangelDropZone}</strong>
                </div>
              </div>
            </div>

            <p className="team-profile-card__summary">{team.storySummary}</p>

            <div className="team-profile-card__players">
              <div className="info-tile__label">Players Referenced in This Context</div>
              {team.playersReferenced.map((player) => (
                <div key={player.ign} className="player-ref-row">
                  <div className="player-ref-row__ign">
                    <Shield size={13} />
                    <strong>{player.ign}</strong>
                    {player.roleNote && <span className="player-role">{player.roleNote}</span>}
                  </div>
                  <p className="player-ref-row__ctx">{player.context}</p>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function StoryArchiveView({ storyData, onGoToMatchCenter }) {
  const [sourceUrl, setSourceUrl] = useState('')
  const [publisher, setPublisher] = useState('')
  const [sportHint, setSportHint] = useState('')
  const [sourceType, setSourceType] = useState('article')
  const [submitting, setSubmitting] = useState(false)
  const [ingestionStatus, setIngestionStatus] = useState(null)
  const [candidates, setCandidates] = useState([])
  const [pendingCount, setPendingCount] = useState(0)
  const [busyCandidateId, setBusyCandidateId] = useState(null)

  const loadCandidates = async () => {
    try {
      const res = await fetchIngestionCandidates('pending')
      setCandidates(res.candidates || [])
      setPendingCount(res.pending_count || 0)
    } catch {
      // Backend offline; keep clean empty state
    }
  }

  useEffect(() => {
    let active = true
    fetchIngestionCandidates('pending')
      .then((res) => {
        if (!active) return
        setCandidates(res.candidates || [])
        setPendingCount(res.pending_count || 0)
      })
      .catch(() => {
        // Backend offline; keep clean empty state
      })
    return () => {
      active = false
    }
  }, [])

  const handleSubmitSource = async (e) => {
    e.preventDefault()
    if (!sourceUrl.trim() || submitting) return
    setSubmitting(true)
    setIngestionStatus(null)
    try {
      const result = await submitSourceForIngestion({
        source_url: sourceUrl.trim(),
        publisher: publisher.trim() || null,
        sport_hint: sportHint.trim() || null,
        source_type: sourceType,
      })
      if (!result.accessible) {
        setIngestionStatus({
          kind: 'error',
          message: result.error_message || 'Source URL could not be accessed.',
        })
      } else if (result.error_message) {
        setIngestionStatus({
          kind: 'error',
          message: result.error_message,
        })
      } else {
        setIngestionStatus({
          kind: 'success',
          message: `Extracted ${result.extracted_count} candidate incident(s) into pending review (${result.extraction_mode}).`,
        })
        setSourceUrl('')
        setPublisher('')
        await loadCandidates()
      }
    } catch (err) {
      setIngestionStatus({
        kind: 'error',
        message: err?.message || 'Could not reach RivalIQ ingestion endpoint.',
      })
    } finally {
      setSubmitting(false)
    }
  }

  const handleReviewAction = async (candidateId, action) => {
    setBusyCandidateId(candidateId)
    try {
      const res =
        action === 'approve'
          ? await approveIngestionCandidate(candidateId)
          : await rejectIngestionCandidate(candidateId)
      setIngestionStatus({
        kind: 'success',
        message: res.message,
      })
      await loadCandidates()
    } catch (err) {
      setIngestionStatus({
        kind: 'error',
        message: err?.message || 'Review action failed.',
      })
    } finally {
      setBusyCandidateId(null)
    }
  }

  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">
            <Archive size={13} /> Story Archive
          </span>
          <h1 className="subview-title">Curated Narrative Timeline</h1>
          <p className="subview-desc">
            Full record of reported facts, attributed livestream statements, and clarifications for
            BGMS Season 5 Day 1 Match 6, plus source-based ingestion review.
          </p>
        </div>
        <button type="button" className="subview-cta" onClick={onGoToMatchCenter}>
          <span>Open in Match Center</span>
          <ArrowRight size={15} />
        </button>
      </div>

      <section className="subview-panel" aria-label="Source-based knowledge ingestion">
        <div className="subview-panel__header">
          <h2>
            <Link2 size={16} className="inline-icon" /> Source-Based Knowledge Ingestion
          </h2>
          <span className="subview-pill">{pendingCount} Pending Review</span>
        </div>
        <p className="subview-copy">
          Submit an accessible article, interview, or social post URL to extract candidate rivalry
          incidents via Gemini. Extracted items remain pending until manually approved.
        </p>

        <form className="ingestion-form" onSubmit={handleSubmitSource}>
          <input
            type="url"
            className="ingestion-input ingestion-input--url"
            placeholder="https://example.com/esports-or-sports-article"
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
            required
          />
          <input
            type="text"
            className="ingestion-input"
            placeholder="Publisher (optional)"
            value={publisher}
            onChange={(e) => setPublisher(e.target.value)}
          />
          <input
            type="text"
            className="ingestion-input"
            placeholder="Sport/Game (e.g. bgmi, cricket)"
            value={sportHint}
            onChange={(e) => setSportHint(e.target.value)}
          />
          <select
            className="ingestion-input"
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value)}
            aria-label="Source type"
          >
            <option value="article">Article / Report</option>
            <option value="interview">Interview</option>
            <option value="livestream">Livestream</option>
            <option value="social_media_post">Social Post</option>
          </select>
          <button type="submit" className="subview-cta" disabled={submitting || !sourceUrl.trim()}>
            {submitting ? <Loader2 size={15} className="spin-icon" /> : <Link2 size={15} />}
            <span>{submitting ? 'Extracting...' : 'Extract Incidents'}</span>
          </button>
        </form>

        {ingestionStatus && (
          <div className={`ingestion-banner is-${ingestionStatus.kind}`}>
            {ingestionStatus.kind === 'error' ? <AlertCircle size={15} /> : <CheckCircle2 size={15} />}
            <span>{ingestionStatus.message}</span>
          </div>
        )}

        {candidates.length > 0 && (
          <div className="candidate-queue">
            {candidates.map((cand) => (
              <div key={cand.candidate_id} className="candidate-card">
                <div className="archive-item-head">
                  <span className="subview-pill">{cand.verification_status}</span>
                  <span className="archive-cat">
                    {cand.sport_name} · {cand.incident_type}
                  </span>
                </div>
                <h3 className="archive-title">{cand.title}</h3>
                <p className="subview-copy">{cand.short_summary}</p>
                {cand.exact_quotation && (
                  <blockquote className="candidate-quote">
                    &ldquo;{cand.exact_quotation}&rdquo;
                    {cand.attribution ? ` — ${cand.attribution}` : ''}
                  </blockquote>
                )}
                <div className="candidate-meta">
                  <span>Teams: {cand.involved_teams.join(', ') || 'None specified'}</span>
                  <span>People: {cand.involved_people.join(', ') || 'None specified'}</span>
                  <span>Date: {cand.incident_date || cand.publication_date || 'Unspecified'}</span>
                  <a href={cand.source_url} target="_blank" rel="noreferrer" className="candidate-link">
                    <ExternalLink size={12} /> {cand.publisher}
                  </a>
                </div>
                {cand.duplicate_warning && (
                  <div className="candidate-dup-warn">
                    <AlertCircle size={13} /> {cand.duplicate_warning}
                  </div>
                )}
                <div className="candidate-actions">
                  <button
                    type="button"
                    className="cand-btn cand-btn--approve"
                    disabled={busyCandidateId === cand.candidate_id}
                    onClick={() => handleReviewAction(cand.candidate_id, 'approve')}
                  >
                    <Check size={14} /> Approve &amp; Save
                  </button>
                  <button
                    type="button"
                    className="cand-btn cand-btn--reject"
                    disabled={busyCandidateId === cand.candidate_id}
                    onClick={() => handleReviewAction(cand.candidate_id, 'reject')}
                  >
                    <X size={14} /> Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="archive-list">
        {storyData.storyItems.map((item) => (
          <div key={item.id} className="info-tile">
            <div className="archive-item-head">
              <span className="subview-pill">{item.classificationLabel}</span>
              <span className="archive-cat">{item.category}</span>
            </div>
            <h3 className="archive-title">{item.title}</h3>
            <p className="subview-copy">{item.summary}</p>
            <p className="info-tile__note">{item.details}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

export function SettingsView({ autoShowSetting, onToggleAutoShowSetting, backendHealth }) {
  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">Settings &amp; Architecture</span>
          <h1 className="subview-title">Backend Readiness &amp; Data Controls</h1>
          <p className="subview-desc">
            RivalIQ connects to the FastAPI + Gemini backend when running and falls back to
            curated local JSON datasets if offline.
          </p>
        </div>
      </div>

      <div className="subview-grid subview-grid--2">
        <div className="info-tile">
          <div className="settings-head">
            <Server size={16} />
            <h3>FastAPI + Gemini Service Configuration</h3>
          </div>
          <div className="settings-kv">
            <span>Backend Reachable</span>
            <strong>{backendHealth?.reachable ? 'Connected' : 'Offline (Local Fallback)'}</strong>
          </div>
          <div className="settings-kv">
            <span>Active Companion Mode</span>
            <strong>{backendHealth?.mode || 'local-offline-fallback'}</strong>
          </div>
          <div className="settings-kv">
            <span>FastAPI Target</span>
            <code>{serviceConfig.apiBaseUrl}</code>
          </div>
          <div className="settings-kv">
            <span>Chat Endpoint</span>
            <code>POST {serviceConfig.endpoints.chat}</code>
          </div>
          <div className="settings-kv">
            <span>Stories Endpoint</span>
            <code>GET {serviceConfig.endpoints.stories}</code>
          </div>
          <p className="info-tile__note">
            Set <code>GEMINI_API_KEY</code> in <code>backend/.env</code> (never in frontend code)
            to enable live Gemini answers.
          </p>
        </div>

        <div className="info-tile">
          <div className="settings-head">
            <Cpu size={16} />
            <h3>Companion Behavior</h3>
          </div>
          <label className="settings-toggle">
            <input
              type="checkbox"
              checked={autoShowSetting}
              onChange={onToggleAutoShowSetting}
            />
            <div>
              <strong>Show Story Context card when opening Match Center</strong>
              <span>
                Controls initial visibility of the manual "WHY THIS FIGHT MATTERS" notification.
              </span>
            </div>
          </label>

          <div className="settings-coming-soon">
            <CheckCircle2 size={14} />
            <span>
              Knowledge Base Capacity:{' '}
              {backendHealth?.tournament_capacity || 16} tournament team slots ready
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

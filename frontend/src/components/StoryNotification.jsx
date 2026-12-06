import {
  ChevronDown,
  ChevronUp,
  Clock,
  Sparkles,
  Users,
  X,
} from 'lucide-react'
import { formatSecondsToHMS } from '../utils/timeFormat'
import './StoryNotification.css'

function formatFanAttributionLabel(rawLabel) {
  if (!rawLabel || typeof rawLabel !== 'string') return ''
  const mapSegment = (seg) => {
    const norm = seg.trim().toLowerCase()
    if (!norm) return ''
    if (norm === 'verified fact') return 'Verified Context'
    if (norm === 'reported event') return 'Reported Context'
    if (norm === 'attributed claim') return 'Player Statement'
    if (norm === 'attributed proposal') return 'Attributed Proposal'
    if (norm === 'unverified information') return 'Unverified Claim'
    return seg.trim()
  }
  return rawLabel
    .split('·')
    .map(mapSegment)
    .filter(Boolean)
    .join(' · ')
}

export default function StoryNotification({
  event,
  storyCard,
  visible,
  backstoryExpanded = false,
  onDismiss,
  onExploreBackstory,
}) {
  if (!visible || (!event && !storyCard)) {
    return null
  }
  if (storyCard && storyCard.show_card === false) {
    return null
  }

  const title = storyCard?.title || event?.title
  const summary = storyCard?.short_story || event?.description
  const teams = storyCard?.involved_teams?.length
    ? storyCard.involved_teams
    : event?.related_teams || []
  const attributionText = formatFanAttributionLabel(
    storyCard?.attribution_label || event?.status
  )
  const incidentDate = storyCard?.incident_date || null

  return (
    <aside
      key={event?.event_id || title}
      className="story-notif"
      role="status"
      aria-live="polite"
      aria-label="Rivalry story card"
    >
      <div className="story-notif__top">
        <div className="story-notif__badges">
          <span className="story-notif__alert-badge">
            <Sparkles size={12} />
            <span>WHY IT MATTERS</span>
          </span>
          {attributionText && (
            <span className="story-notif__attr-badge">{attributionText}</span>
          )}
        </div>

        <button
          type="button"
          className="story-notif__close-btn"
          onClick={onDismiss}
          aria-label="Dismiss story card"
          title="Dismiss story card"
        >
          <X size={15} />
        </button>
      </div>

      <div className="story-notif__time-row">
        <Clock size={12} />
        <span>
          {incidentDate
            ? incidentDate
            : event?.timestampLabel || formatSecondsToHMS(event?.timestamp || 0)}
        </span>
      </div>

      <h4 className="story-notif__headline">{title}</h4>
      <p className="story-notif__summary">{summary}</p>

      <div className="story-notif__meta-row">
        <div className="story-notif__teams">
          <Users size={13} />
          {teams.map((team) => (
            <span
              key={team}
              className={`story-notif__team-pill ${
                team.toLowerCase().includes('soul') ? 'is-soul' : 'is-og'
              }`}
            >
              {team}
            </span>
          ))}
        </div>

        {onExploreBackstory && (
          <button
            type="button"
            className="story-notif__expand-btn"
            onClick={onExploreBackstory}
            aria-expanded={backstoryExpanded}
          >
            <span>Explore Full Backstory</span>
            {backstoryExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        )}
      </div>
    </aside>
  )
}

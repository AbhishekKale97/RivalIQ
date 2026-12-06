import { useRef, useState } from 'react'
import { Clock, Sparkles } from 'lucide-react'
import { clamp, formatDuration, formatSecondsToHMS } from '../utils/timeFormat'
import './Timeline.css'

export default function Timeline({
  appliedStart,
  appliedEnd,
  currentTime,
  events = [],
  triggeredEventIds = new Set(),
  onSeek,
}) {
  const playbackTrackRef = useRef(null)
  const [hoveredEventId, setHoveredEventId] = useState(null)

  const activeSpan = Math.max(appliedEnd - appliedStart, 1)
  const clampedNow = clamp(currentTime ?? appliedStart, appliedStart, appliedEnd)
  const elapsedSeconds = Math.max(0, Math.floor(clampedNow - appliedStart))
  const remainingSeconds = Math.max(0, Math.ceil(appliedEnd - clampedNow))
  const progressPercent = ((clampedNow - appliedStart) / activeSpan) * 100

  const validEvents = events.filter(
    (evt) =>
      evt &&
      typeof evt.timestamp === 'number' &&
      Number.isFinite(evt.timestamp) &&
      evt.timestamp >= appliedStart &&
      evt.timestamp <= appliedEnd
  )

  const handlePlaybackTrackClick = (e) => {
    if (!playbackTrackRef.current || !onSeek) return
    const rect = playbackTrackRef.current.getBoundingClientRect()
    if (rect.width <= 0) return
    const ratio = clamp((e.clientX - rect.left) / rect.width, 0, 1)
    const targetSec = Math.round(appliedStart + ratio * activeSpan)
    onSeek(targetSec)
  }

  return (
    <section className="timeline-card" aria-label="Match timeline">
      <div className="timeline-card__top">
        <div>
          <div className="timeline-card__eyebrow">
            <Clock size={13} />
            <span>Match Timeline</span>
          </div>
          <h3 className="timeline-card__title">
            {formatSecondsToHMS(appliedStart)} – {formatSecondsToHMS(appliedEnd)}{' '}
            <span className="timeline-card__span-dur">
              ({formatDuration(appliedEnd - appliedStart)})
            </span>
          </h3>
        </div>
      </div>

      {/* Interactive playback seek bar + story event markers */}
      <div className="playback-timeline">
        <div className="playback-timeline__readout">
          <div className="playback-stat">
            <span className="playback-stat__label">Elapsed</span>
            <strong className="playback-stat__val">{formatSecondsToHMS(elapsedSeconds)}</strong>
          </div>
          <div className="playback-stat playback-stat--center">
            <span className="playback-stat__label">Match Time</span>
            <strong className="playback-stat__val playback-stat__val--accent">
              {formatSecondsToHMS(clampedNow)}
            </strong>
          </div>
          <div className="playback-stat playback-stat--right">
            <span className="playback-stat__label">Remaining</span>
            <strong className="playback-stat__val">{formatSecondsToHMS(remainingSeconds)}</strong>
          </div>
        </div>

        <div
          ref={playbackTrackRef}
          className="playback-track"
          role="slider"
          tabIndex={0}
          aria-label="Seek within match segment"
          aria-valuemin={appliedStart}
          aria-valuemax={appliedEnd}
          aria-valuenow={Math.round(clampedNow)}
          onClick={handlePlaybackTrackClick}
          onKeyDown={(e) => {
            if (e.key === 'ArrowRight') {
              onSeek?.(clamp(Math.round(clampedNow) + 5, appliedStart, appliedEnd))
            } else if (e.key === 'ArrowLeft') {
              onSeek?.(clamp(Math.round(clampedNow) - 5, appliedStart, appliedEnd))
            }
          }}
        >
          <div
            className="playback-track__fill"
            style={{ width: `${clamp(progressPercent, 0, 100)}%` }}
          />
          <div
            className="playback-track__playhead"
            style={{ left: `${clamp(progressPercent, 0, 100)}%` }}
          />

          {validEvents.map((evt, idx) => {
            const markerLeft = ((evt.timestamp - appliedStart) / activeSpan) * 100
            const isTriggered = triggeredEventIds.has(evt.event_id)
            const isHovered = hoveredEventId === evt.event_id
            const hasCard = evt.show_card !== false
            const prevSame =
              idx > 0 && Math.abs(evt.timestamp - validEvents[idx - 1].timestamp) <= 4
            const staggerClass = prevSame ? 'is-staggered' : ''

            return (
              <div
                key={evt.event_id}
                className={`timeline-marker-wrap ${staggerClass}`}
                style={{ left: `${clamp(markerLeft, 0, 100)}%` }}
              >
                <button
                  type="button"
                  className={`timeline-marker ${isTriggered ? 'is-triggered' : ''} ${
                    !hasCard ? 'is-no-card' : ''
                  }`}
                  aria-label={`${evt.title} at ${formatSecondsToHMS(evt.timestamp)}`}
                  onClick={(e) => {
                    e.stopPropagation()
                    onSeek?.(evt.timestamp)
                  }}
                  onMouseEnter={() => setHoveredEventId(evt.event_id)}
                  onMouseLeave={() => setHoveredEventId(null)}
                  onFocus={() => setHoveredEventId(evt.event_id)}
                  onBlur={() => setHoveredEventId(null)}
                >
                  <Sparkles size={11} />
                </button>

                {isHovered && (
                  <div className="timeline-marker__tooltip" role="tooltip">
                    <div className="timeline-marker__tooltip-meta">
                      <span>{evt.category}</span>
                      <span>{formatSecondsToHMS(evt.timestamp)}</span>
                    </div>
                    <div className="timeline-marker__tooltip-title">{evt.title}</div>
                  </div>
                )}
              </div>
            )
          })}
        </div>

        <div className="playback-timeline__hint">
          <span>Click anywhere on the timeline to seek</span>
          <span>
            {validEvents.length} key moment{validEvents.length === 1 ? '' : 's'}
          </span>
        </div>
      </div>
    </section>
  )
}

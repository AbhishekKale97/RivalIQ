/**
 * Reusable Event-Driven Multi-Encounter Story Notification Engine
 *
 * Pure state-transition functions shared by the React UI and automated tests.
 * Handles multiple curated encounters per match, deduplication, backward/forward
 * seeking without stale cards, overlapping timestamps, and show_card=false gating.
 */

import { formatSecondsToHMS } from './timeFormat.js'

export const SEEK_BACK_TOLERANCE_SECONDS = 1.5

export function createStoryEngineState(initialTime = 0) {
  return {
    lastTime: initialTime,
    triggeredIds: new Set(),
    activeEventId: null,
  }
}

/**
 * Filters and sorts valid encounter events chronologically.
 * Safely skips entries with missing, NaN, or negative timestamps.
 * When timestamps tie, puts encounters with show_card !== false last so they
 * take precedence as the visible story card if both fire together.
 */
export function normalizeEncounterEvents(events = []) {
  if (!Array.isArray(events)) return []
  return events
    .filter(
      (evt) =>
        evt &&
        typeof evt.event_id === 'string' &&
        evt.event_id.length > 0 &&
        typeof evt.timestamp === 'number' &&
        Number.isFinite(evt.timestamp) &&
        evt.timestamp >= 0
    )
    .slice()
    .sort((a, b) => {
      if (a.timestamp !== b.timestamp) {
        return a.timestamp - b.timestamp
      }
      const aHasCard = a.show_card !== false ? 1 : 0
      const bHasCard = b.show_card !== false ? 1 : 0
      if (aHasCard !== bHasCard) {
        return aHasCard - bHasCard
      }
      return a.event_id.localeCompare(b.event_id)
    })
}

/**
 * Evaluates playback progress against configured multi-encounter events.
 */
export function evaluateStoryEvents({
  state,
  events,
  currentTime,
  isPlaying,
  segmentStart,
  segmentEnd,
}) {
  const safeEvents = normalizeEncounterEvents(events)
  const nextTriggered = new Set(state.triggeredIds)
  const newlyTriggered = []

  const isBackwardSeek = currentTime < state.lastTime - SEEK_BACK_TOLERANCE_SECONDS
  let nextActiveEventId = state.activeEventId ?? null
  let shouldHideCard = false

  if (isBackwardSeek) {
    for (const evt of safeEvents) {
      if (evt.timestamp >= currentTime) {
        nextTriggered.delete(evt.event_id)
      }
    }

    if (nextActiveEventId) {
      const currentActive = safeEvents.find((e) => e.event_id === nextActiveEventId)
      if (currentActive && currentActive.timestamp > currentTime) {
        // Active card belongs to a future encounter relative to seek position -> hide stale card
        shouldHideCard = true
        nextActiveEventId = null
      }
    }
  }

  let latestTriggeredEvent = null
  if (isPlaying) {
    for (const evt of safeEvents) {
      if (evt.timestamp < segmentStart || evt.timestamp > segmentEnd) {
        continue
      }
      if (currentTime >= evt.timestamp && !nextTriggered.has(evt.event_id)) {
        nextTriggered.add(evt.event_id)
        newlyTriggered.push(evt)
        latestTriggeredEvent = evt
      }
    }
  }

  if (latestTriggeredEvent) {
    if (latestTriggeredEvent.show_card === false) {
      shouldHideCard = true
      nextActiveEventId = latestTriggeredEvent.event_id
    } else {
      shouldHideCard = false
      nextActiveEventId = latestTriggeredEvent.event_id
    }
  }

  return {
    nextState: {
      lastTime: currentTime,
      triggeredIds: nextTriggered,
      activeEventId: nextActiveEventId,
    },
    newlyTriggered,
    activeEventToShow:
      latestTriggeredEvent && latestTriggeredEvent.show_card !== false
        ? latestTriggeredEvent
        : null,
    shouldHideCard,
    didSeekBack: isBackwardSeek,
  }
}

/**
 * Checks whether playback has reached or passed the configured segment end.
 */
export function hasReachedSegmentEnd(currentTime, segmentEnd) {
  return currentTime >= segmentEnd - 0.15
}

/**
 * Converts backend GET /api/matches/{matchId}/encounters items into timeline events,
 * safely ignoring malformed/negative timestamps and preserving show_card gating.
 */
export function mapBackendEncountersToTimelineEvents(encountersPayload) {
  if (!encountersPayload || !Array.isArray(encountersPayload.encounters)) {
    return []
  }

  const mapped = []
  for (const item of encountersPayload.encounters) {
    if (item.curation_status && item.curation_status !== 'approved') {
      continue
    }
    const ts = item.timestamp_seconds
    if (typeof ts !== 'number' || !Number.isFinite(ts) || ts < 0) {
      continue
    }

    const teamNames = Array.isArray(item.involved_teams)
      ? item.involved_teams.map((t) => (typeof t === 'string' ? t : t.name)).filter(Boolean)
      : []

    const hasCard = Boolean(item.show_card && item.story_card)
    mapped.push({
      event_id: item.encounter_id,
      encounter_id: item.encounter_id,
      timestamp: ts,
      end_timestamp:
        typeof item.end_timestamp_seconds === 'number' &&
        Number.isFinite(item.end_timestamp_seconds)
          ? item.end_timestamp_seconds
          : null,
      timestampLabel: item.timestamp_label || formatSecondsToHMS(ts),
      title: hasCard
        ? item.story_card.title
        : `${teamNames.join(' vs ') || 'Match Encounter'}`,
      description: hasCard ? item.story_card.short_story : '',
      category: hasCard ? 'Rivalry Context' : 'Match Encounter',
      related_teams: teamNames,
      show_card: hasCard,
      story_card: hasCard ? item.story_card : null,
      is_curated_manual_timestamp: Boolean(item.is_curated_manual_timestamp),
      timestamp_origin:
        item.timestamp_origin ||
        (item.is_curated_manual_timestamp ? 'manual_curated' : 'automatic_detected'),
      curation_status: item.curation_status || 'approved',
    })
  }
  return mapped
}

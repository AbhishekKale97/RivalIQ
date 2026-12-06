import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  createStoryEngineState,
  evaluateStoryEvents,
  hasReachedSegmentEnd,
  mapBackendEncountersToTimelineEvents,
  normalizeEncounterEvents,
} from '../src/utils/storyEngine.js'

const matchEventsJson = JSON.parse(
  readFileSync(new URL('../src/data/matchEvents.json', import.meta.url), 'utf8')
)

const SEGMENT_START = matchEventsJson.segment.startSeconds // 17596 (4:53:16)
const SEGMENT_END = matchEventsJson.segment.endSeconds // 17874 (4:57:54)
const EVENTS = matchEventsJson.events

test('initial event data is configured accurately at 4:53:16 (17596s)', () => {
  assert.equal(SEGMENT_START, 17596)
  assert.equal(SEGMENT_END, 17874)
  assert.equal(EVENTS.length, 1)

  const evt = EVENTS[0]
  assert.equal(evt.event_id, 'evt-jonny-compound-intro')
  assert.equal(evt.timestamp, 17596)
  assert.equal(evt.title, 'The Story Behind Jonny Compound')
  assert.equal(evt.category, 'Rivalry Context')
  assert.deepEqual(evt.related_teams, ['Team SouL', 'Orangutan'])
  assert.equal(evt.status, 'Reported Context')
})

test('playback from configured start triggers notification once without duplicates', () => {
  let state = createStoryEngineState(SEGMENT_START)

  // Before play starts (paused/cued), event should not fire
  const beforePlay = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: false,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(beforePlay.newlyTriggered.length, 0)
  state = beforePlay.nextState

  // Playback starts at 17596 -> event fires
  const onStartPlay = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(onStartPlay.newlyTriggered.length, 1)
  assert.equal(onStartPlay.newlyTriggered[0].event_id, 'evt-jonny-compound-intro')
  state = onStartPlay.nextState

  // Repeated playback polling ticks should NOT produce duplicate notifications
  for (const t of [17596.25, 17596.5, 17597, 17605, 17640]) {
    const tick = evaluateStoryEvents({
      state,
      events: EVENTS,
      currentTime: t,
      isPlaying: true,
      segmentStart: SEGMENT_START,
      segmentEnd: SEGMENT_END,
    })
    assert.equal(tick.newlyTriggered.length, 0, `unexpected duplicate at ${t}`)
    state = tick.nextState
  }
})

test('pause and resume does not duplicate or falsely re-trigger notification', () => {
  let state = createStoryEngineState(SEGMENT_START)

  // Trigger at start
  state = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  }).nextState

  // Advance to 17620
  state = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17620,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  }).nextState

  // Pause at 17620
  const paused = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17620,
    isPlaying: false,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(paused.newlyTriggered.length, 0)
  state = paused.nextState

  // Resume at 17620
  const resumed = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17620,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(resumed.newlyTriggered.length, 0)
})

test('seeking forward does not duplicate; seeking backwards resets and allows re-trigger', () => {
  let state = createStoryEngineState(SEGMENT_START)

  // Initial trigger at 17596
  const initial = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(initial.newlyTriggered.length, 1)
  state = initial.nextState

  // Seek forward to 17750 -> no duplicate
  const forward = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17750,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(forward.newlyTriggered.length, 0)
  assert.equal(forward.didSeekBack, false)
  state = forward.nextState

  // Seek backwards while paused to 17596 -> resets triggeredIds without firing yet
  const seekBackPaused = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: false,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(seekBackPaused.didSeekBack, true)
  assert.equal(seekBackPaused.newlyTriggered.length, 0)
  assert.equal(seekBackPaused.nextState.triggeredIds.size, 0)
  state = seekBackPaused.nextState

  // Resume playback at 17596 -> re-triggers cleanly
  const replayTrigger = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: SEGMENT_START,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(replayTrigger.newlyTriggered.length, 1)
  assert.equal(replayTrigger.newlyTriggered[0].event_id, 'evt-jonny-compound-intro')
})

test('seeking backwards while playing resets and re-triggers once without duplicating on next tick', () => {
  let state = createStoryEngineState(SEGMENT_START)

  state = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17680,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  }).nextState

  // Seek directly back to 17596 while still playing
  const seekBackPlaying = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17596,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(seekBackPlaying.didSeekBack, true)
  assert.equal(seekBackPlaying.newlyTriggered.length, 1)
  state = seekBackPlaying.nextState

  // Next tick at 17596.3 does not re-trigger
  const nextTick = evaluateStoryEvents({
    state,
    events: EVENTS,
    currentTime: 17596.3,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(nextTick.newlyTriggered.length, 0)
})

test('end-of-segment detection stops accurately at 4:57:54 (17874s)', () => {
  assert.equal(hasReachedSegmentEnd(17596, SEGMENT_END), false)
  assert.equal(hasReachedSegmentEnd(17870, SEGMENT_END), false)
  assert.equal(hasReachedSegmentEnd(17873.9, SEGMENT_END), true)
  assert.equal(hasReachedSegmentEnd(17874, SEGMENT_END), true)
})

test('multi-encounter timeline triggers stories at timestamps, hides on no-card encounters, and clears stale cards on backward seek', () => {
  const multiEvents = [
    {
      event_id: 'enc-3',
      timestamp: 17720,
      title: 'Late Clash Backstory',
      show_card: true,
    },
    {
      event_id: 'enc-1',
      timestamp: 17600,
      title: 'Early Drop Dispute',
      show_card: true,
    },
    {
      event_id: 'enc-2-ordinary',
      timestamp: 17660,
      title: 'Ordinary Encounter Without Rivalry',
      show_card: false,
    },
  ]

  let state = createStoryEngineState(17596)

  // Before first encounter (17598 < 17600) -> no story shown prematurely
  const earlyTick = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17598,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(earlyTick.newlyTriggered.length, 0)
  assert.equal(earlyTick.activeEventToShow, null)
  state = earlyTick.nextState

  // Reach enc-1 at 17600 -> shows Early Drop Dispute
  const atFirst = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17600,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(atFirst.activeEventToShow?.event_id, 'enc-1')
  assert.equal(atFirst.shouldHideCard, false)
  state = atFirst.nextState

  // Continuous playback at 17610 -> no duplicate trigger
  const dupCheck = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17610,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(dupCheck.newlyTriggered.length, 0)
  assert.equal(dupCheck.activeEventToShow, null)
  state = dupCheck.nextState

  // Reach enc-2-ordinary (show_card: false) at 17660 -> hides previous card
  const atSecondNoCard = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17660,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(atSecondNoCard.activeEventToShow, null)
  assert.equal(atSecondNoCard.shouldHideCard, true)
  state = atSecondNoCard.nextState

  // Reach enc-3 at 17720 -> shows Late Clash Backstory
  const atThird = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17720,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(atThird.activeEventToShow?.event_id, 'enc-3')
  assert.equal(atThird.shouldHideCard, false)
  state = atThird.nextState

  // Seek backward from 17740 to 17640 (before enc-3) -> hides stale enc-3 card and resets enc-3
  const seekBack = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17640,
    isPlaying: false,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(seekBack.didSeekBack, true)
  assert.equal(seekBack.shouldHideCard, true)
  assert.equal(seekBack.nextState.triggeredIds.has('enc-3'), false)
  state = seekBack.nextState

  // Forward playback reaching 17720 again re-triggers enc-3 cleanly
  const replayThird = evaluateStoryEvents({
    state,
    events: multiEvents,
    currentTime: 17720,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(replayThird.activeEventToShow?.event_id, 'enc-3')
})

test('safely filters invalid timestamps and handles overlapping same-timestamp encounters', () => {
  const normalized = normalizeEncounterEvents([
    { event_id: 'bad-null', timestamp: null, show_card: true },
    { event_id: 'bad-nan', timestamp: Number.NaN, show_card: true },
    { event_id: 'bad-neg', timestamp: -5, show_card: true },
    { event_id: 'overlap-no-card', timestamp: 17650, show_card: false },
    { event_id: 'overlap-with-card', timestamp: 17650, show_card: true, title: 'Valid Card' },
  ])

  assert.deepEqual(
    normalized.map((e) => e.event_id),
    ['overlap-no-card', 'overlap-with-card']
  )

  const state = createStoryEngineState(17596)
  const res = evaluateStoryEvents({
    state,
    events: normalized,
    currentTime: 17650,
    isPlaying: true,
    segmentStart: SEGMENT_START,
    segmentEnd: SEGMENT_END,
  })
  assert.equal(res.activeEventToShow?.event_id, 'overlap-with-card')
  assert.equal(res.shouldHideCard, false)

  // Verify backend payload mapper ignores invalid timestamps & unapproved encounters safely
  const mapped = mapBackendEncountersToTimelineEvents({
    encounters: [
      { encounter_id: 'missing-ts', timestamp_seconds: null, show_card: false },
      {
        encounter_id: 'pending-enc',
        timestamp_seconds: 17620,
        curation_status: 'pending',
        show_card: true,
        story_card: {
          title: 'Unapproved Encounter',
          short_story: 'Should stay hidden.',
          involved_teams: ['Team A'],
          attribution_label: 'Reported event',
          sources: [],
        },
      },
      {
        encounter_id: 'valid-enc',
        timestamp_seconds: 17596,
        end_timestamp_seconds: 17874,
        timestamp_label: '4:53:16',
        curation_status: 'approved',
        timestamp_origin: 'manual_curated',
        is_curated_manual_timestamp: true,
        show_card: true,
        involved_teams: [{ name: 'Team SouL' }, { name: 'Orangutan' }],
        story_card: {
          title: 'Jonny Compound Dispute',
          short_story: 'Curated story text.',
          involved_teams: ['Team SouL', 'Orangutan'],
          attribution_label: 'Reported event',
          sources: [],
        },
      },
    ],
  })
  assert.equal(mapped.length, 1)
  assert.equal(mapped[0].event_id, 'valid-enc')
  assert.equal(mapped[0].timestamp, 17596)
  assert.equal(mapped[0].timestamp_origin, 'manual_curated')
  assert.equal(mapped[0].curation_status, 'approved')
})

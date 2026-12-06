import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import {
  buildMatchOptionsFromCatalog,
  buildSportOptionsFromCatalog,
  buildStoryPanelForMatch,
  filterMatchesBySport,
} from '../src/utils/matchCatalog.js'
import {
  createStoryEngineState,
  evaluateStoryEvents,
  mapBackendEncountersToTimelineEvents,
} from '../src/utils/storyEngine.js'
import {
  SEEK_SETTLE_TIMEOUT_MS,
  evaluatePendingSeekSample,
  shouldClampToSegmentStart,
} from '../src/utils/videoPlayback.js'

const KB_DIR = resolve(process.cwd(), '..', 'backend', 'knowledge_base')

function loadRealKbCatalog() {
  const sports = JSON.parse(readFileSync(resolve(KB_DIR, 'sports.json'), 'utf8')).sports
  const teams = JSON.parse(readFileSync(resolve(KB_DIR, 'teams.json'), 'utf8')).teams
  const tournamentsRaw = JSON.parse(readFileSync(resolve(KB_DIR, 'tournaments.json'), 'utf8')).tournaments
  const matches = JSON.parse(readFileSync(resolve(KB_DIR, 'matches.json'), 'utf8')).matches
  const encounters = JSON.parse(readFileSync(resolve(KB_DIR, 'encounters.json'), 'utf8')).encounters
  return {
    sports,
    teams,
    tournaments: tournamentsRaw.map((t) => ({ tournament: t, match_count: 1 })),
    matches,
    encounters,
  }
}

test('E2E Match Center validation: RNTX vs Vasista selection, video, timeline bounds, gating, seek, and match switch', () => {
  const catalog = loadRealKbCatalog()
  const matchOptions = buildMatchOptionsFromCatalog(catalog)
  const bgmiMatches = filterMatchesBySport(matchOptions, 'bgmi')
  const sports = buildSportOptionsFromCatalog(catalog.sports, matchOptions)

  assert.equal(sports.find((s) => s.sportId === 'bgmi')?.matchCount, 3)
  assert.deepEqual(
    sports.map((s) => [s.sportId, s.label, s.matchCount]),
    [
      ['bgmi', 'BGMI', 3],
      ['cricket', 'Cricket', 3],
    ]
  )
  assert.equal(filterMatchesBySport(matchOptions, 'football').length, 0)

  const rntxMatch = bgmiMatches.find((m) => m.matchId === 'bgmi-miramar-pecado-rntx-vasista')
  const bgmsMatch = bgmiMatches.find((m) => m.matchId === 'bgms-s5-gf-d1-m6')
  assert.ok(rntxMatch, 'RNTX vs Vasista match must be present in BGMI catalog')
  assert.ok(bgmsMatch, 'BGMS SouL vs Orangutan match must be preserved')

  // 1. Correct YouTube video loads
  assert.equal(rntxMatch.video.videoId, 'tCjaHQ4USgw')
  assert.equal(rntxMatch.video.watchUrl, 'https://www.youtube.com/watch?v=tCjaHQ4USgw')
  assert.equal(rntxMatch.teams.left.name, 'Revenant XSpark')
  assert.equal(rntxMatch.teams.right.name, 'Vasista Esports')
  assert.equal(rntxMatch.map, 'Miramar')

  // 2. Continuous playback without endless ~0:01 seek loop
  let pendingSeek = null
  let initialClampAttempted = false
  let clampCount = 0
  for (let tick = 0; tick < 140; tick += 1) {
    const nowMs = tick * 250
    const sampleTime = tick < 4 ? 1.0 : rntxMatch.video.defaultStartSeconds + (tick - 4) * 0.25
    const pendingEval = evaluatePendingSeekSample(pendingSeek, sampleTime, nowMs)
    pendingSeek = pendingEval.pendingSeek
    if (pendingEval.shouldIgnoreSample) continue
    if (
      shouldClampToSegmentStart({
        isPlaying: true,
        sampleTime,
        startBound: rntxMatch.video.defaultStartSeconds,
        pendingSeek,
        initialClampAttempted,
      })
    ) {
      initialClampAttempted = true
      pendingSeek = { target: rntxMatch.video.defaultStartSeconds, expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS }
      clampCount += 1
    }
  }
  assert.equal(clampCount, 1)

  // 3 & 4. Configured segment timestamps on disk: 18:43-22:10 (1123s-1330s)
  assert.equal(rntxMatch.video.defaultStartSeconds, 1123)
  assert.equal(rntxMatch.video.defaultEndSeconds, 1330)
  assert.equal(rntxMatch.video.defaultStartLabel, '18:43')
  assert.equal(rntxMatch.video.defaultEndLabel, '22:10')

  // 5. Approved RNTX vs Vasista story card & timeline marker timestamp check (no duplicate encounters)
  const rntxEncs = catalog.encounters.filter((e) => e.match_id === 'bgmi-miramar-pecado-rntx-vasista')
  assert.equal(rntxEncs.length, 1)
  const rntxEnc = rntxEncs[0]
  assert.equal(rntxEnc.timestamp_seconds, 1123)
  assert.equal(rntxEnc.end_timestamp_seconds, 1330)
  assert.equal(rntxEnc.timestamp_label, '18:43')
  assert.equal(rntxEnc.curation_status, 'approved')
  assert.deepEqual(rntxEnc.related_incident_ids, [
    'inc-rntx-vasista-bgis-pecado-banter',
    'inc-rntx-vasista-pecado-rivalry',
  ])
  const rntxEvents = mapBackendEncountersToTimelineEvents({
    encounters: [
      {
        ...rntxEnc,
        show_card: true,
        story_card: {
          title: 'Revenant XSpark and Vasista Esports Encounters',
          short_story: 'During BGIS 2026 Week 2 Group C Match 20, Revenant XSpark cornered Vasista Esports in a Pecado bathroom before emoting outside Tacos.',
        },
      },
    ],
  })
  assert.equal(rntxEvents.length, 1)
  assert.equal(rntxEvents[0].show_card, true)

  // 6 & 8. Switching matches from BGMS SouL vs Orangutan -> RNTX vs Vasista clears previous match story cleanly
  const defaultStoriesFallback = {
    matchId: 'bgms-s5-gf-d1-m6',
    panelTitle: 'The Story Behind This Fight',
    panelSubtitle: 'Verified context entries.',
    classificationLegend: [],
    storyItems: [{ id: 's1', title: 'Jonny Compound' }],
  }
  const bgmsPanel = buildStoryPanelForMatch(null, bgmsMatch, defaultStoriesFallback)
  assert.equal(bgmsPanel.storyItems.length, 1)

  const switchedPendingPanel = buildStoryPanelForMatch(null, rntxMatch, defaultStoriesFallback)
  assert.equal(switchedPendingPanel.matchId, 'bgmi-miramar-pecado-rntx-vasista')
  assert.equal(switchedPendingPanel.storyItems.length, 0)

  const resolvedEmptyPanel = buildStoryPanelForMatch({ stories: [] }, rntxMatch, defaultStoriesFallback)
  assert.equal(resolvedEmptyPanel.storyItems.length, 0)
  assert.match(resolvedEmptyPanel.panelSubtitle, /No documented rivalry/i)

  // 7. Forward/backward seek synchronization on documented timeline events
  const bgmsEvents = [
    {
      event_id: 'enc-bgms-s5-gf-d1-m6-jonny-compound',
      timestamp: 17596,
      title: 'Jonny Compound',
      show_card: true,
      story_card: { title: 'Jonny Compound' },
    },
  ]
  let eng = createStoryEngineState(17596)
  const forward = evaluateStoryEvents({
    state: eng,
    events: bgmsEvents,
    currentTime: 17596,
    isPlaying: true,
    segmentStart: 17596,
    segmentEnd: 17874,
  })
  assert.equal(forward.activeEventToShow?.event_id, 'enc-bgms-s5-gf-d1-m6-jonny-compound')
  eng = forward.nextState

  const seekBack = evaluateStoryEvents({
    state: eng,
    events: bgmsEvents,
    currentTime: 17590,
    isPlaying: true,
    segmentStart: 17596,
    segmentEnd: 17874,
  })
  assert.equal(seekBack.didSeekBack, true)
  assert.equal(seekBack.triggeredIds, undefined)
  assert.equal(seekBack.nextState.triggeredIds.size, 0)
})

test('Regression across all 3 BGMI matches: SouL vs OG, RNTX vs Vasista, and SouL vs Nebula isolate video, timeline, and stories cleanly', () => {
  const catalog = loadRealKbCatalog()
  const bgmiMatches = filterMatchesBySport(buildMatchOptionsFromCatalog(catalog), 'bgmi')

  const expected = [
    {
      matchId: 'bgms-s5-gf-d1-m6',
      videoId: 'KSiwWjIQy5U',
      start: 17596,
      end: 17874,
      startLabel: '4:53:16',
      endLabel: '4:57:54',
      leftTeam: 'Team SouL',
      rightTeam: 'Orangutan',
      curationStatus: undefined,
      expectedPublicMarkers: 1,
    },
    {
      matchId: 'bgmi-bmsd-gf-d3-m6',
      videoId: '-FksRuHMPeM',
      start: 15399,
      end: 15535,
      startLabel: '04:16:39',
      endLabel: '4:18:55',
      leftTeam: 'Team SouL',
      rightTeam: 'Nebula',
      curationStatus: 'approved',
      expectedPublicMarkers: 1,
    },
    {
      matchId: 'bgmi-miramar-pecado-rntx-vasista',
      videoId: 'tCjaHQ4USgw',
      start: 1123,
      end: 1330,
      startLabel: '18:43',
      endLabel: '22:10',
      leftTeam: 'Revenant XSpark',
      rightTeam: 'Vasista Esports',
      curationStatus: 'approved',
      expectedPublicMarkers: 1,
    },
  ]

  const defaultStoriesFallback = {
    matchId: 'bgms-s5-gf-d1-m6',
    panelTitle: 'The Story Behind This Fight',
    panelSubtitle: 'Verified context entries.',
    classificationLegend: [],
    storyItems: [{ id: 's1', title: 'Jonny Compound' }],
  }

  for (const spec of expected) {
    const m = bgmiMatches.find((item) => item.matchId === spec.matchId)
    assert.ok(m, `Missing BGMI match ${spec.matchId}`)
    assert.equal(m.video.videoId, spec.videoId)
    assert.equal(m.video.defaultStartSeconds, spec.start)
    assert.equal(m.video.defaultEndSeconds, spec.end)
    assert.equal(m.video.defaultStartLabel, spec.startLabel)
    assert.equal(m.video.defaultEndLabel, spec.endLabel)
    assert.equal(m.teams.left.name, spec.leftTeam)
    assert.equal(m.teams.right.name, spec.rightTeam)

    // Simulate continuous playback for 35 seconds (no ~0:01 restart loop)
    let pendingSeek = null
    let clamped = false
    let clampCount = 0
    for (let tick = 0; tick < 140; tick += 1) {
      const nowMs = tick * 250
      const sampleTime = tick < 4 ? 1.0 : spec.start + (tick - 4) * 0.25
      const pendingEval = evaluatePendingSeekSample(pendingSeek, sampleTime, nowMs)
      pendingSeek = pendingEval.pendingSeek
      if (pendingEval.shouldIgnoreSample) continue
      if (
        shouldClampToSegmentStart({
          isPlaying: true,
          sampleTime,
          startBound: spec.start,
          pendingSeek,
          initialClampAttempted: clamped,
        })
      ) {
        clamped = true
        pendingSeek = { target: spec.start, expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS }
        clampCount += 1
      }
    }
    assert.equal(clampCount, 1)

    // Verify encounter gating and isolated story state
    const encs = catalog.encounters.filter((e) => e.match_id === spec.matchId)
    assert.equal(encs.length, 1)
    assert.equal(encs[0].timestamp_seconds, spec.start)
    assert.equal(encs[0].end_timestamp_seconds, spec.end)
    assert.equal(encs[0].curation_status, spec.curationStatus)

    const panel = buildStoryPanelForMatch(null, m, defaultStoriesFallback)
    if (spec.matchId === 'bgms-s5-gf-d1-m6') {
      assert.equal(panel.storyItems.length, 1)
    } else {
      assert.equal(panel.storyItems.length, 0)
    }

    const mapped = mapBackendEncountersToTimelineEvents({
      encounters: encs.map((e) => ({
        ...e,
        show_card: spec.expectedPublicMarkers > 0,
        story_card: spec.expectedPublicMarkers > 0 ? { title: 'Jonny Compound' } : null,
      })),
    })
    assert.equal(mapped.length, spec.expectedPublicMarkers)
  }
})

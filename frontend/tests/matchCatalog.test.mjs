import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildMatchOptionsFromCatalog,
  buildSportOptionsFromCatalog,
  buildStoryPanelForMatch,
  extractYouTubeVideoId,
  filterMatchesBySport,
} from '../src/utils/matchCatalog.js'

const DEFAULT_FALLBACK_MATCH = {
  matchId: 'bgms-s5-gf-d1-m6',
  esportsTitle: 'BGMI Esports',
  tournament: 'BGMS Season 5',
  stage: 'BGMS Season 5 Grand Finals',
  day: 1,
  matchNumber: 6,
  map: 'Erangel',
  contestedLocation: 'Jonny Compound',
  rivalryTitle: 'Rozhok vs School / Apartments Drop Dispute',
  video: {
    provider: 'youtube',
    videoId: 'KSiwWjIQy5U',
    watchUrl: 'https://www.youtube.com/watch?v=KSiwWjIQy5U',
    defaultStartSeconds: 17596,
    defaultEndSeconds: 17874,
    defaultStartLabel: '4:53:16',
    defaultEndLabel: '4:57:54',
  },
  teams: {
    left: {
      id: 'team-soul',
      name: 'Team SouL',
      shortName: 'SouL',
      dropZone: 'School / Apartments',
    },
    right: {
      id: 'orangutan',
      name: 'Orangutan',
      shortName: 'OG',
      dropZone: 'Rozhok',
    },
  },
}

const DEFAULT_STORIES = {
  matchId: 'bgms-s5-gf-d1-m6',
  panelTitle: 'The Story Behind This Fight',
  panelSubtitle: 'Verified context entries.',
  classificationLegend: [],
  storyItems: [
    {
      id: 's1',
      title: 'Jonny Compound Dispute',
      category: 'Rivalry',
      classification: 'reported_fact',
      classificationLabel: 'Reported fact',
      summary: 'Existing story.',
      details: 'Details.',
    },
  ],
}

test('buildMatchOptionsFromCatalog discovers multiple matches dynamically and filters incomplete drafts', () => {
  const catalog = {
    sports: [
      { sport_id: 'bgmi', name: 'BGMI (Battlegrounds Mobile India)', category: 'esports' },
      { sport_id: 'cricket', name: 'Cricket', category: 'traditional_sports' },
    ],
    teams: [
      { team_id: 'team-soul', name: 'Team SouL', short_name: 'SouL', erangel_drop_zone: 'School / Apartments' },
      { team_id: 'orangutan', name: 'Orangutan', short_name: 'OG', erangel_drop_zone: 'Rozhok' },
      { team_id: 'nebula', name: 'Nebula', short_name: 'Nebula' },
      { team_id: 'mumbai', name: 'Mumbai XI', short_name: 'MUM' },
      { team_id: 'chennai', name: 'Chennai XI', short_name: 'CHE' },
    ],
    tournaments: [
      {
        tournament: {
          tournament_id: 'bgms-s5-gf',
          name: 'BGMS Season 5',
          stage: 'BGMS Season 5 Grand Finals',
          sport_id: 'bgmi',
        },
        match_count: 1,
      },
      {
        tournament: {
          tournament_id: 'bgmi-bmsd-grand-finals',
          name: 'BMSD Grand Finals',
          stage: 'Grand Finals',
          sport_id: 'bgmi',
        },
        match_count: 1,
      },
      {
        tournament: {
          tournament_id: 'cric-cup',
          name: 'Champions Cup',
          stage: 'Final',
          sport_id: 'cricket',
        },
        match_count: 1,
      },
    ],
    matches: [
      {
        match_id: 'bgms-s5-gf-d1-m6',
        tournament_id: 'bgms-s5-gf',
        day: 1,
        match_number: 6,
        map: 'Erangel',
        team_ids: ['team-soul', 'orangutan'],
        video: {
          provider: 'youtube',
          video_id: 'KSiwWjIQy5U',
          segment_start_seconds: 17596,
          segment_end_seconds: 17874,
        },
      },
      {
        match_id: 'incomplete-draft',
        tournament_id: 'bgmi-bmsd-grand-finals',
        match_label: 'Incomplete Draft',
        team_ids: ['team-soul'],
        video: null,
      },
      {
        match_id: 'bgmi-bmsd-gf-d3-m6',
        tournament_id: 'bgmi-bmsd-grand-finals',
        sport_id: 'bgmi',
        match_label: 'Day 3 · Match 6',
        team_ids: ['team-soul', 'nebula'],
        video: {
          provider: 'youtube',
          video_id: '-FksRuHMPeM',
          broadcast_url: 'https://www.youtube.com/watch?v=-FksRuHMPeM',
          segment_start_seconds: 15399,
          segment_end_seconds: 15535,
          segment_start_label: '4:16:39',
          segment_end_label: '4:18:55',
        },
      },
      {
        match_id: 'future-cric-final',
        tournament_id: 'cric-cup',
        sport_id: 'cricket',
        match_label: 'Final',
        team_ids: ['mumbai', 'chennai'],
        video: {
          provider: 'youtube',
          broadcast_url: 'https://youtu.be/abc123XYZ',
          segment_start_seconds: 120,
          segment_end_seconds: 300,
        },
      },
    ],
  }

  const options = buildMatchOptionsFromCatalog(catalog, DEFAULT_FALLBACK_MATCH)
  assert.equal(options.length, 3)

  // First match preserves default metadata
  assert.equal(options[0].matchId, 'bgms-s5-gf-d1-m6')
  assert.equal(options[0].video.videoId, 'KSiwWjIQy5U')
  assert.equal(options[0].selectorLabel, 'BGMS Season 5 Grand Finals · Day 1 · Match 6 (Team SouL vs Orangutan)')

  // Second match loads SouL vs Nebula cleanly without fake drop zones or rivalry titles
  assert.equal(options[1].matchId, 'bgmi-bmsd-gf-d3-m6')
  assert.equal(options[1].selectorLabel, 'BMSD Grand Finals · Day 3 · Match 6 (Team SouL vs Nebula)')
  assert.equal(options[1].video.videoId, '-FksRuHMPeM')
  assert.equal(options[1].video.defaultStartSeconds, 15399)
  assert.equal(options[1].video.defaultEndSeconds, 15535)
  assert.equal(options[1].teams.right.name, 'Nebula')
  assert.equal(options[1].teams.right.dropZone, null)
  assert.equal(options[1].rivalryTitle, null)

  // Future Data Studio match works dynamically across sports
  assert.equal(options[2].matchId, 'future-cric-final')
  assert.equal(options[2].esportsTitle, 'Cricket')
  assert.equal(options[2].video.videoId, 'abc123XYZ')
})

test('extractYouTubeVideoId and buildStoryPanelForMatch handle empty stories without faking rivalry data', () => {
  assert.equal(
    extractYouTubeVideoId({ broadcast_url: 'https://www.youtube.com/watch?v=-FksRuHMPeM' }),
    '-FksRuHMPeM'
  )

  const emptyPanel = buildStoryPanelForMatch(
    { stories: [] },
    { matchId: 'bgmi-bmsd-gf-d3-m6', teams: { left: { name: 'Team SouL' }, right: { name: 'Nebula' } } },
    DEFAULT_STORIES
  )
  assert.equal(emptyPanel.storyItems.length, 0)
  assert.match(emptyPanel.panelSubtitle, /No documented rivalry/i)
})

test('buildSportOptionsFromCatalog and filterMatchesBySport support core sports, dynamic KB sports, and empty sports', () => {
  const catalog = {
    sports: [
      { sport_id: 'bgmi', name: 'BGMI (Battlegrounds Mobile India)', category: 'esports' },
      { sport_id: 'cricket', name: 'Cricket', category: 'traditional_sports' },
      { sport_id: 'valorant', name: 'Valorant', category: 'esports' },
    ],
    teams: [
      { team_id: 'team-soul', name: 'Team SouL', short_name: 'SouL' },
      { team_id: 'orangutan', name: 'Orangutan', short_name: 'OG' },
      { team_id: 'nebula', name: 'Nebula', short_name: 'Nebula' },
      { team_id: 'mumbai', name: 'Mumbai XI', short_name: 'MUM' },
      { team_id: 'chennai', name: 'Chennai XI', short_name: 'CHE' },
    ],
    tournaments: [
      {
        tournament: {
          tournament_id: 'bgms-s5-gf',
          name: 'BGMS Season 5',
          stage: 'BGMS Season 5 Grand Finals',
          game: 'BGMI',
        },
        match_count: 1,
      },
      {
        tournament: {
          tournament_id: 'bgmi-bmsd-grand-finals',
          name: 'BMSD Grand Finals',
          stage: 'Grand Finals',
          sport_id: 'bgmi',
        },
        match_count: 1,
      },
      {
        tournament: {
          tournament_id: 'cric-cup',
          name: 'Champions Cup',
          stage: 'Final',
          sport_id: 'cricket',
        },
        match_count: 1,
      },
    ],
    matches: [
      {
        match_id: 'bgms-s5-gf-d1-m6',
        tournament_id: 'bgms-s5-gf',
        day: 1,
        match_number: 6,
        team_ids: ['team-soul', 'orangutan'],
        video: { provider: 'youtube', video_id: 'KSiwWjIQy5U', segment_start_seconds: 17596, segment_end_seconds: 17874 },
      },
      {
        match_id: 'bgmi-bmsd-gf-d3-m6',
        tournament_id: 'bgmi-bmsd-grand-finals',
        sport_id: 'bgmi',
        match_label: 'Day 3 · Match 6',
        team_ids: ['team-soul', 'nebula'],
        video: { provider: 'youtube', video_id: '-FksRuHMPeM', segment_start_seconds: 15399, segment_end_seconds: 15535 },
      },
      {
        match_id: 'cric-final',
        tournament_id: 'cric-cup',
        sport_id: 'cricket',
        match_label: 'Final',
        team_ids: ['mumbai', 'chennai'],
        video: { provider: 'youtube', video_id: 'abc123XYZ', segment_start_seconds: 100, segment_end_seconds: 260 },
      },
    ],
  }

  const options = buildMatchOptionsFromCatalog(catalog, DEFAULT_FALLBACK_MATCH)
  const sports = buildSportOptionsFromCatalog(catalog.sports, options)

  assert.deepEqual(
    sports.map((s) => [s.sportId, s.label, s.matchCount]),
    [
      ['bgmi', 'BGMI', 2],
      ['cricket', 'Cricket', 1],
      ['valorant', 'Valorant', 0],
    ]
  )

  const bgmiMatches = filterMatchesBySport(options, 'bgmi')
  assert.equal(bgmiMatches.length, 2)
  assert.deepEqual(
    bgmiMatches.map((m) => m.matchId),
    ['bgms-s5-gf-d1-m6', 'bgmi-bmsd-gf-d3-m6']
  )

  const cricketMatches = filterMatchesBySport(options, 'cricket')
  assert.equal(cricketMatches.length, 1)
  assert.equal(cricketMatches[0].matchId, 'cric-final')

  const footballMatches = filterMatchesBySport(options, 'football')
  assert.equal(footballMatches.length, 0)
})

test('buildMatchOptionsFromCatalog aligns single-encounter start time with match banner playback bounds', () => {
  const catalogWithUpdatedEncounter = {
    sports: [{ sport_id: 'bgmi', name: 'BGMI', category: 'esports' }],
    teams: [
      { team_id: 'revenant-xspark', name: 'Revenant XSpark', short_name: 'RNTX' },
      { team_id: 'vasista-esports', name: 'Vasista Esports', short_name: 'Vasista' },
    ],
    tournaments: [
      {
        tournament: { tournament_id: 'bgmi-curated-broadcasts', name: 'BGMI Broadcast Segments', sport_id: 'bgmi' },
        match_count: 1,
      },
    ],
    matches: [
      {
        match_id: 'bgmi-miramar-pecado-rntx-vasista',
        tournament_id: 'bgmi-curated-broadcasts',
        sport_id: 'bgmi',
        match_label: 'Miramar - Pecado',
        team_ids: ['revenant-xspark', 'vasista-esports'],
        video: {
          provider: 'youtube',
          video_id: 'tCjaHQ4USgw',
          broadcast_url: 'https://www.youtube.com/watch?v=tCjaHQ4USgw',
          segment_start_seconds: 1183,
          segment_end_seconds: 1330,
          segment_start_label: '19:43',
          segment_end_label: '22:10',
        },
      },
    ],
    encounters: [
      {
        encounter_id: 'enc-bgmi-miramar-pecado-rntx-vasista-1183',
        match_id: 'bgmi-miramar-pecado-rntx-vasista',
        timestamp_seconds: 1123,
        end_timestamp_seconds: 1330,
        timestamp_label: '18:43',
        curation_status: 'pending',
      },
    ],
  }

  const options = buildMatchOptionsFromCatalog(catalogWithUpdatedEncounter)
  assert.equal(options.length, 1)
  assert.equal(options[0].video.defaultStartSeconds, 1123)
  assert.equal(options[0].video.defaultEndSeconds, 1330)
  assert.equal(options[0].video.defaultStartLabel, '18:43')
  assert.equal(options[0].video.defaultEndLabel, '22:10')
})

/**
 * Pure dynamic catalog mappers for multi-match Match Center selection.
 * Zero hardcoded match IDs, team names, or fabricated rivalry fields.
 */

import { formatSecondsToHMS } from './timeFormat.js'

export function extractYouTubeVideoId(videoMeta) {
  if (!videoMeta || typeof videoMeta !== 'object') return null
  if (typeof videoMeta.video_id === 'string' && videoMeta.video_id.trim()) {
    return videoMeta.video_id.trim()
  }
  if (typeof videoMeta.videoId === 'string' && videoMeta.videoId.trim()) {
    return videoMeta.videoId.trim()
  }
  const url = videoMeta.broadcast_url || videoMeta.watchUrl
  if (typeof url === 'string' && url.trim()) {
    try {
      const parsed = new URL(url)
      if (parsed.hostname.includes('youtu.be')) {
        return parsed.pathname.replace(/^\//, '').split('/')[0] || null
      }
      const vParam = parsed.searchParams.get('v')
      if (vParam) return vParam.trim()
    } catch {
      return null
    }
  }
  return null
}

function resolveTournamentDisplayName(backendMatch, tournamentRecord) {
  const name = (tournamentRecord?.name || '').trim()
  const stage = (tournamentRecord?.stage || backendMatch?.stage || '').trim()
  const matchTourney = (backendMatch?.tournament || '').trim()

  if (name && stage) {
    if (name.toLowerCase().includes(stage.toLowerCase())) return name
    if (stage.toLowerCase().includes(name.toLowerCase())) return stage
    return `${name} ${stage}`
  }
  return name || stage || matchTourney || 'Tournament Match'
}

export function buildMatchSelectorLabel(backendMatch, tournamentRecord, teamsById = {}) {
  const tournamentDisplay = resolveTournamentDisplayName(backendMatch, tournamentRecord)
  const matchLabel =
    backendMatch.match_label ||
    (backendMatch.day != null && backendMatch.match_number != null
      ? `Day ${backendMatch.day} · Match ${backendMatch.match_number}`
      : 'Match')

  const teamNames = Array.isArray(backendMatch.team_ids)
    ? backendMatch.team_ids
        .map((tid) => teamsById[tid]?.name)
        .filter(Boolean)
    : []

  const teamsSuffix = teamNames.length > 0 ? ` (${teamNames.join(' vs ')})` : ''
  return `${tournamentDisplay} · ${matchLabel}${teamsSuffix}`
}

export function selectDisplayableMatches(catalog) {
  const matches = Array.isArray(catalog?.matches) ? catalog.matches : []
  if (matches.length === 0) return []

  const fullMatches = matches.filter(
    (m) => Boolean(extractYouTubeVideoId(m.video)) && Array.isArray(m.team_ids) && m.team_ids.length >= 2
  )
  if (fullMatches.length > 0) return fullMatches

  const videoMatches = matches.filter((m) => Boolean(extractYouTubeVideoId(m.video)))
  if (videoMatches.length > 0) return videoMatches

  return matches
}

function buildTeamCardSide(teamId, teamsById, fallbackTeam = null) {
  const rec = teamId ? teamsById[teamId] : null
  const name = rec?.name || fallbackTeam?.name || 'Team TBD'
  const shortName =
    rec?.short_name ||
    fallbackTeam?.shortName ||
    name
      .replace(/[^A-Za-z0-9]/g, '')
      .slice(0, 6)
      .toUpperCase()

  return {
    id: teamId || fallbackTeam?.id || 'tbd',
    name,
    shortName,
    dropZone: rec?.erangel_drop_zone || fallbackTeam?.dropZone || null,
  }
}

const CORE_INITIAL_SPORTS = [
  {
    sportId: 'bgmi',
    label: 'BGMI',
    fullName: 'BGMI (Battlegrounds Mobile India)',
    category: 'esports',
  },
  {
    sportId: 'cricket',
    label: 'Cricket',
    fullName: 'Cricket',
    category: 'traditional_sports',
  },
]

function normalizeSportIdValue(rawValue, catalogSports = []) {
  const cleaned = typeof rawValue === 'string' ? rawValue.trim().toLowerCase() : ''
  if (!cleaned) return null

  for (const sport of catalogSports) {
    if (!sport) continue
    const sid = (sport.sport_id || sport.sportId || '').trim().toLowerCase()
    const sname = (sport.name || sport.fullName || '').trim().toLowerCase()
    if (sid === cleaned || sname === cleaned || sname.startsWith(`${cleaned} (`)) {
      return sid
    }
  }
  return cleaned
}

export function formatSportDisplayLabel(sportId, rawName) {
  const sid = (sportId || '').trim().toLowerCase()
  const name = (rawName || '').trim()
  if (sid === 'bgmi') return 'BGMI'
  if (name) {
    const parenIdx = name.indexOf(' (')
    if (name.length > 20 && parenIdx > 1) {
      return name.slice(0, parenIdx).trim()
    }
    return name
  }
  if (!sid) return 'Other'
  return sid.toUpperCase()
}

export function resolveMatchSportId(backendMatch, tournamentRecord, catalogSports = []) {
  const candidates = [
    backendMatch?.sport_id,
    backendMatch?.sportId,
    tournamentRecord?.sport_id,
    tournamentRecord?.sportId,
    tournamentRecord?.game,
  ]
  for (const candidate of candidates) {
    const resolved = normalizeSportIdValue(candidate, catalogSports)
    if (resolved) return resolved
  }
  return 'bgmi'
}

export function buildSportOptionsFromCatalog(catalogSports = [], matchOptions = []) {
  const byId = new Map()

  for (const core of CORE_INITIAL_SPORTS) {
    byId.set(core.sportId, { ...core })
  }

  for (const rawSport of catalogSports || []) {
    if (!rawSport) continue
    const sportId = (rawSport.sport_id || rawSport.sportId || '').trim().toLowerCase()
    if (!sportId) continue
    const existing = byId.get(sportId)
    const fullName = (rawSport.name || rawSport.fullName || existing?.fullName || sportId).trim()
    byId.set(sportId, {
      sportId,
      label: existing?.label || formatSportDisplayLabel(sportId, fullName),
      fullName,
      category: rawSport.category || existing?.category || 'other',
    })
  }

  for (const match of matchOptions || []) {
    const sportId = (match?.sportId || '').trim().toLowerCase()
    if (!sportId || byId.has(sportId)) continue
    const fullName = (match.sportName || sportId).trim()
    byId.set(sportId, {
      sportId,
      label: formatSportDisplayLabel(sportId, fullName),
      fullName,
      category: 'other',
    })
  }

  const countBySport = new Map()
  for (const match of matchOptions || []) {
    const sid = (match?.sportId || 'bgmi').trim().toLowerCase()
    countBySport.set(sid, (countBySport.get(sid) || 0) + 1)
  }

  return Array.from(byId.values()).map((sport) => ({
    ...sport,
    matchCount: countBySport.get(sport.sportId) || 0,
  }))
}

export function filterMatchesBySport(matchOptions = [], sportId) {
  const target = (sportId || '').trim().toLowerCase()
  if (!target) return Array.isArray(matchOptions) ? matchOptions : []
  return (matchOptions || []).filter(
    (m) => ((m?.sportId || 'bgmi').trim().toLowerCase()) === target
  )
}

export function buildFanMatchContext(backendMatch, catalog, defaultMatchFallback = null) {
  if (!backendMatch) return defaultMatchFallback

  const catalogSports = Array.isArray(catalog?.sports) ? catalog.sports : []
  const sportsById = Object.fromEntries(
    catalogSports.map((s) => [(s.sport_id || '').toLowerCase(), s])
  )
  const tournamentsById = Object.fromEntries(
    (catalog?.tournaments || []).map((entry) => {
      const t = entry?.tournament || entry
      return [t.tournament_id, t]
    })
  )
  const teamsById = Object.fromEntries(
    (catalog?.teams || []).map((t) => [t.team_id, t])
  )

  const isSameAsDefault =
    defaultMatchFallback && backendMatch.match_id === defaultMatchFallback.matchId
  const baseDefault = isSameAsDefault ? defaultMatchFallback : null

  const tournamentRecord = backendMatch.tournament_id
    ? tournamentsById[backendMatch.tournament_id]
    : null
  const sportId = resolveMatchSportId(backendMatch, tournamentRecord, catalogSports)
  const sportRecord = sportsById[sportId]
  const sportName = formatSportDisplayLabel(sportId, sportRecord?.name)

  const videoId = extractYouTubeVideoId(backendMatch.video)
  const matchEncounters = (Array.isArray(catalog?.encounters) ? catalog.encounters : []).filter(
    (enc) => enc && enc.match_id === backendMatch.match_id && enc.curation_status !== 'rejected'
  )
  const singleCuratedEnc = matchEncounters.length === 1 ? matchEncounters[0] : null

  const matchSegStart =
    typeof backendMatch.video?.segment_start_seconds === 'number'
      ? backendMatch.video.segment_start_seconds
      : 0
  const encStart =
    singleCuratedEnc &&
    typeof singleCuratedEnc.timestamp_seconds === 'number' &&
    singleCuratedEnc.timestamp_seconds >= 0
      ? singleCuratedEnc.timestamp_seconds
      : null

  const matchSegEnd =
    typeof backendMatch.video?.segment_end_seconds === 'number'
      ? backendMatch.video.segment_end_seconds
      : typeof backendMatch.duration_seconds === 'number' &&
          backendMatch.duration_seconds > (encStart ?? matchSegStart)
        ? backendMatch.duration_seconds
        : (encStart ?? matchSegStart) + 300
  const encEnd =
    singleCuratedEnc &&
    typeof singleCuratedEnc.end_timestamp_seconds === 'number' &&
    singleCuratedEnc.end_timestamp_seconds >= (encStart ?? matchSegStart)
      ? singleCuratedEnc.end_timestamp_seconds
      : null

  const segStart = encStart !== null ? encStart : matchSegStart
  const segEnd = encEnd !== null ? encEnd : matchSegEnd

  const startLabel =
    encStart !== null && singleCuratedEnc?.timestamp_label
      ? singleCuratedEnc.timestamp_label
      : backendMatch.video?.segment_start_label && segStart === matchSegStart
        ? backendMatch.video.segment_start_label
        : formatSecondsToHMS(segStart)
  const endLabel =
    backendMatch.video?.segment_end_label && segEnd === matchSegEnd
      ? backendMatch.video.segment_end_label
      : formatSecondsToHMS(segEnd)

  const leftId = backendMatch.team_ids?.[0] || baseDefault?.teams?.left?.id || null
  const rightId = backendMatch.team_ids?.[1] || baseDefault?.teams?.right?.id || null

  const tournamentDisplay = resolveTournamentDisplayName(backendMatch, tournamentRecord)
  const matchLabel =
    backendMatch.match_label ||
    (backendMatch.day != null && backendMatch.match_number != null
      ? `Day ${backendMatch.day} · Match ${backendMatch.match_number}`
      : '')

  return {
    matchId: backendMatch.match_id,
    sportId,
    sportName,
    selectorLabel: buildMatchSelectorLabel(backendMatch, tournamentRecord, teamsById),
    esportsTitle:
      baseDefault?.esportsTitle || sportRecord?.name || 'Match Companion',
    tournament: tournamentRecord?.name || tournamentDisplay,
    stage: tournamentDisplay,
    matchLabel,
    day: backendMatch.day ?? null,
    matchNumber: backendMatch.match_number ?? null,
    map: backendMatch.map || null,
    contestedLocation: baseDefault?.contestedLocation || null,
    rivalryTitle:
      backendMatch.featured_rivalry || baseDefault?.rivalryTitle || null,
    video: {
      provider: backendMatch.video?.provider || 'youtube',
      videoId,
      watchUrl:
        backendMatch.video?.broadcast_url ||
        (videoId ? `https://www.youtube.com/watch?v=${videoId}` : null),
      defaultStartSeconds: segStart,
      defaultEndSeconds: segEnd,
      defaultStartLabel: startLabel,
      defaultEndLabel: endLabel,
    },
    teams: {
      left: buildTeamCardSide(leftId, teamsById, baseDefault?.teams?.left),
      right: buildTeamCardSide(rightId, teamsById, baseDefault?.teams?.right),
    },
  }
}

export function buildMatchOptionsFromCatalog(catalog, defaultMatchFallback = null) {
  const matches = selectDisplayableMatches(catalog)
  return matches.map((m) => buildFanMatchContext(m, catalog, defaultMatchFallback))
}

export function buildStoryPanelForMatch(backendStoriesPayload, activeMatch, defaultStoriesData) {
  const stories = Array.isArray(backendStoriesPayload?.stories)
    ? backendStoriesPayload.stories
    : null

  if (stories === null) {
    if (defaultStoriesData && activeMatch?.matchId === defaultStoriesData.matchId) {
      return defaultStoriesData
    }
    return {
      ...defaultStoriesData,
      matchId: activeMatch?.matchId || '',
      panelSubtitle: `Match context for ${activeMatch?.teams?.left?.name || 'Team 1'} vs ${activeMatch?.teams?.right?.name || 'Team 2'}.`,
      storyItems: [],
    }
  }

  return {
    ...defaultStoriesData,
    matchId: activeMatch?.matchId || '',
    panelTitle: stories.length > 0 ? defaultStoriesData.panelTitle : 'Match Context',
    panelSubtitle:
      stories.length > 0
        ? defaultStoriesData.panelSubtitle
        : 'No documented rivalry incidents are recorded for this match yet.',
    storyItems: stories.map((s) => ({
      id: s.story_id,
      title: s.title,
      category: s.category,
      classification: s.claim_type,
      classificationLabel: s.status_label,
      summary: s.summary,
      details: s.details,
      speaker: s.speaker || null,
    })),
  }
}

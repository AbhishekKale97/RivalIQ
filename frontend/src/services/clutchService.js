import matchData from '../data/matchData.json'
import matchEventsData from '../data/matchEvents.json'
import qaData from '../data/qaData.json'
import storiesData from '../data/storiesData.json'
import teamsData from '../data/teamsData.json'
import { mapBackendEncountersToTimelineEvents } from '../utils/storyEngine.js'

export { mapBackendEncountersToTimelineEvents }

/**
 * RivalIQ Data & AI Esports Intelligence Service Layer
 *
 * Connects to the FastAPI + Gemini backend (/health, /api/stories, /api/chat)
 * and falls back gracefully to curated local JSON when the backend server is offline.
 */

const ENV = import.meta.env || {}
const API_BASE_URL = (ENV.VITE_API_BASE_URL || '').replace(/\/$/, '')
const IS_DEV = Boolean(ENV.DEV)

function getCandidateUrls(path) {
  if (API_BASE_URL) {
    return [`${API_BASE_URL}${path}`]
  }
  if (IS_DEV) {
    return [path, `http://127.0.0.1:8000${path}`, `http://localhost:8000${path}`]
  }
  return [path]
}

async function fetchBackendJson(path, options = {}) {
  const candidates = getCandidateUrls(path)
  const fetchOptions = {
    cache: options.cache ?? 'no-store',
    ...options,
  }
  let lastError = null

  for (const url of candidates) {
    try {
      const res = await fetch(url, fetchOptions)
      if (res.ok) {
        return await res.json()
      }
      const contentType = res.headers.get('content-type') || ''
      if (contentType.includes('application/json')) {
        try {
          const errPayload = await res.json()
          if (errPayload && typeof errPayload.detail === 'string') {
            lastError = new Error(errPayload.detail)
            if (res.status >= 400 && res.status < 500) {
              break
            }
          }
        } catch {
          // Ignore malformed JSON error payload
        }
      }
      if (!lastError) {
        lastError = new Error(`Backend responded with HTTP ${res.status} at ${url}`)
      }
    } catch (err) {
      lastError = err
    }
  }

  throw lastError || new Error(`Backend unreachable for ${path}`)
}

export const serviceConfig = {
  apiBaseUrl:
    API_BASE_URL || (IS_DEV ? 'http://localhost:8000 (via Vite proxy)' : 'same-origin'),
  endpoints: {
    health: '/health',
    stories: '/api/stories',
    chat: '/api/chat',
  },
}

export function getMatchContext() {
  return matchData
}

export function getMatchEvents(matchId = matchData.matchId) {
  if (matchEventsData.matchId === matchId) {
    return matchEventsData.events || []
  }
  return []
}

export async function fetchMatchEncounters(matchId = matchData.matchId) {
  try {
    return await fetchBackendJson(
      `/api/matches/${encodeURIComponent(matchId)}/encounters`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
      }
    )
  } catch {
    return null
  }
}

export function getStoryPanelData() {
  return storiesData
}

export function getFloatingNotifications() {
  return storiesData.notifications || []
}

export function getTeamsData() {
  return teamsData.teams || []
}

export function getQAConfig() {
  return {
    sourceLabel: qaData.sourceLabel,
    disclaimer: qaData.disclaimer,
    suggestedQuestions: qaData.suggestedQuestions,
    entries: qaData.entries,
  }
}

/**
 * Checks FastAPI backend /health status.
 */
export async function fetchBackendHealth() {
  try {
    const data = await fetchBackendJson('/health', {
      method: 'GET',
      headers: { Accept: 'application/json' },
    })
    return {
      reachable: true,
      ...data,
    }
  } catch {
    return {
      reachable: false,
      status: 'offline',
      mode: 'local-offline-fallback',
      gemini_configured: false,
    }
  }
}

/**
 * Fetches story entries & suggested questions from GET /api/stories,
 * falling back to local JSON if the backend is offline.
 */
export async function fetchBackendStories(matchId = matchData.matchId) {
  try {
    const query = matchId ? `?match_id=${encodeURIComponent(matchId)}` : ''
    return await fetchBackendJson(`/api/stories${query}`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
    })
  } catch {
    return null
  }
}

export async function fetchEncounterBackstory(
  encounterId = 'enc-bgms-s5-gf-d1-m6-jonny-compound'
) {
  try {
    return await fetchBackendJson(
      `/api/encounters/${encodeURIComponent(encounterId)}/backstory`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
      }
    )
  } catch {
    return null
  }
}

/**
 * Searches stories, teams, and predefined Q&A entries from local JSON.
 */
export function searchKnowledgeBase(query) {
  const normalized = query.trim().toLowerCase()
  if (!normalized) return []

  const results = []

  for (const item of storiesData.storyItems) {
    const haystack = `${item.title} ${item.summary} ${item.details} ${item.category}`.toLowerCase()
    if (haystack.includes(normalized)) {
      results.push({
        id: `story-${item.id}`,
        type: 'Story',
        title: item.title,
        subtitle: item.classificationLabel,
        targetView: 'match-center',
      })
    }
  }

  for (const entry of qaData.entries) {
    const haystack = `${entry.question} ${entry.answer}`.toLowerCase()
    if (haystack.includes(normalized)) {
      results.push({
        id: `qa-${entry.id}`,
        type: 'Ask RivalIQ',
        title: entry.question,
        subtitle: entry.classification,
        targetView: 'match-center',
        questionToAsk: entry.question,
      })
    }
  }

  for (const team of teamsData.teams) {
    const haystack = `${team.name} ${team.shortTag} ${team.erangelDropZone} ${team.storySummary}`.toLowerCase()
    if (haystack.includes(normalized)) {
      results.push({
        id: `team-${team.id}`,
        type: 'Team',
        title: team.name,
        subtitle: `Drop: ${team.erangelDropZone}`,
        targetView: 'teams',
      })
    }
  }

  return results.slice(0, 6)
}

function buildOfflineLocalFallback(userQuestion) {
  const cleanQuery = userQuestion.trim()
  const lower = cleanQuery.toLowerCase()

  const exactMatch = qaData.entries.find(
    (entry) => entry.question.toLowerCase() === lower
  )

  let matchedEntry = exactMatch || null
  if (!matchedEntry) {
    let bestScore = 0
    for (const entry of qaData.entries) {
      let score = 0
      for (const kw of entry.keywords) {
        if (lower.includes(kw)) {
          score += kw.includes(' ') ? 2 : 1
        }
      }
      if (score > bestScore) {
        bestScore = score
        matchedEntry = entry
      }
    }
    if (bestScore < 2) {
      matchedEntry = null
    }
  }

  if (matchedEntry) {
    return {
      matched: true,
      mode: 'local-offline-fallback',
      providerLabel: 'Demo Fallback (Offline Local JSON — Backend Unreachable)',
      classification: matchedEntry.classification,
      answer: matchedEntry.answer,
      sources: (matchedEntry.sources || []).map((title, idx) => ({
        story_id: `${matchedEntry.id}-${idx}`,
        title,
        origin: 'RivalIQ Local Curated JSON',
        claim_type: matchedEntry.classification.toLowerCase().includes('attributed')
          ? 'attributed_claim'
          : 'reported_fact',
        status_label: matchedEntry.classification,
      })),
      disclaimer:
        'FastAPI backend is not reachable right now. Showing grounded answer from local JSON demo fallback.',
    }
  }

  return {
    matched: false,
    mode: 'local-offline-fallback',
    providerLabel: 'Demo Fallback (Offline Local JSON — Backend Unreachable)',
    classification: 'Information Not Available • Local Fallback',
    answer:
      'This information is not available in the current local knowledge base. Start the FastAPI backend for full Gemini-grounded Q&A, or try one of the suggested topics below (Jonny Compound, Aaru\'s proposal, OG\'s drop context, or Atanki vs Goblin).',
    sources: [],
    disclaimer:
      'FastAPI backend is not reachable right now. No live LLM call was made.',
  }
}

/**
 * Sends a question to POST /api/chat on the FastAPI backend,
 * falling back cleanly to local curated JSON if the backend server is offline.
 */
export async function askClutchIQ(
  userQuestion,
  matchId = matchData.matchId,
  sportId = null
) {
  const cleanQuery = userQuestion.trim()
  if (!cleanQuery) {
    return buildOfflineLocalFallback('')
  }

  try {
    const data = await fetchBackendJson('/api/chat', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        question: cleanQuery,
        match_id: matchId,
        sport_id: sportId,
      }),
    })

    return {
      matched: true,
      mode: data.mode,
      providerLabel: data.provider_label,
      classification: data.classification,
      answer: data.answer,
      sections: Array.isArray(data.sections) ? data.sections : [],
      sources: Array.isArray(data.sources) ? data.sources : [],
      disclaimer: data.disclaimer,
    }
  } catch (err) {
    console.warn('[RivalIQ] FastAPI backend unreachable; using offline local JSON fallback.', err)
    return buildOfflineLocalFallback(cleanQuery)
  }
}

export async function submitSourceForIngestion(payload) {
  return await fetchBackendJson('/api/ingestion/extract', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  })
}

export async function fetchIngestionCandidates(reviewStatus = 'pending') {
  const query = reviewStatus ? `?review_status=${encodeURIComponent(reviewStatus)}` : ''
  return await fetchBackendJson(`/api/ingestion/candidates${query}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  })
}

export async function approveIngestionCandidate(candidateId) {
  return await fetchBackendJson(
    `/api/ingestion/candidates/${encodeURIComponent(candidateId)}/approve`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
    }
  )
}

export async function rejectIngestionCandidate(candidateId) {
  return await fetchBackendJson(
    `/api/ingestion/candidates/${encodeURIComponent(candidateId)}/reject`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
    }
  )
}

export async function fetchManagementCatalog() {
  return await fetchBackendJson('/api/manage/catalog', {
    method: 'GET',
    headers: { Accept: 'application/json' },
  })
}

export async function createTournament(payload) {
  return await fetchBackendJson('/api/tournaments', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  })
}

export async function createMatch(payload) {
  return await fetchBackendJson('/api/matches', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  })
}

export async function fetchManagedEncounters(matchId = null, curationStatus = null) {
  const params = new URLSearchParams()
  if (matchId) params.set('match_id', matchId)
  if (curationStatus) params.set('curation_status', curationStatus)
  const qs = params.toString() ? `?${params.toString()}` : ''
  return await fetchBackendJson(`/api/manage/encounters${qs}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  })
}

export async function createManagedEncounter(payload) {
  return await fetchBackendJson('/api/manage/encounters', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  })
}

export async function approveManagedEncounter(encounterId, reviewNotes = null) {
  return await fetchBackendJson(
    `/api/manage/encounters/${encodeURIComponent(encounterId)}/approve`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ action: 'approve', review_notes: reviewNotes }),
    }
  )
}

export async function rejectManagedEncounter(encounterId, reviewNotes = null) {
  return await fetchBackendJson(
    `/api/manage/encounters/${encodeURIComponent(encounterId)}/reject`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ action: 'reject', review_notes: reviewNotes }),
    }
  )
}

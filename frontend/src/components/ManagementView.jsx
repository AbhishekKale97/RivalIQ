import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  ArrowRight,
  Calendar,
  Check,
  CheckCircle2,
  Clock,
  Database,
  Layers,
  Plus,
  ShieldCheck,
  Trophy,
  X,
} from 'lucide-react'
import {
  approveManagedEncounter,
  createManagedEncounter,
  createMatch,
  createTournament,
  fetchManagedEncounters,
  fetchManagementCatalog,
  rejectManagedEncounter,
} from '../services/clutchService'
import './ManagementView.css'

function toggleSelection(list, id) {
  return list.includes(id) ? list.filter((item) => item !== id) : [...list, id]
}

export default function ManagementView({ onGoToMatchCenter, onEncountersUpdated }) {
  const [catalog, setCatalog] = useState(null)
  const [managedEncounters, setManagedEncounters] = useState([])
  const [statusBanner, setStatusBanner] = useState(null)
  const [loading, setLoading] = useState(true)
  const [busyKey, setBusyKey] = useState(null)

  const [selectedTournamentId, setSelectedTournamentId] = useState('')
  const [selectedMatchId, setSelectedMatchId] = useState('')
  const [curationFilter, setCurationFilter] = useState('all')

  // Tournament form state
  const [tourneySportId, setTourneySportId] = useState('')
  const [tourneyName, setTourneyName] = useState('')
  const [tourneySeason, setTourneySeason] = useState('')
  const [tourneyStage, setTourneyStage] = useState('')

  // Match form state
  const [matchLabel, setMatchLabel] = useState('')
  const [matchDuration, setMatchDuration] = useState('')
  const [matchBroadcastInfo, setMatchBroadcastInfo] = useState('')
  const [matchVideoId, setMatchVideoId] = useState('')
  const [matchTeamIds, setMatchTeamIds] = useState([])

  // Encounter form state
  const [encTeams, setEncTeams] = useState([])
  const [encPlayers, setEncPlayers] = useState([])
  const [encStartLabel, setEncStartLabel] = useState('')
  const [encEndLabel, setEncEndLabel] = useState('')
  const [encOrigin, setEncOrigin] = useState('manual_curated')
  const [encIncidentIds, setEncIncidentIds] = useState([])
  const [encSourceIds, setEncSourceIds] = useState([])
  const [encNoStoryReason, setEncNoStoryReason] = useState('')

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [cat, encList] = await Promise.all([
        fetchManagementCatalog(),
        fetchManagedEncounters(),
      ])
      setCatalog(cat)
      setManagedEncounters(encList || [])
      setTourneySportId((prev) => prev || cat?.sports?.[0]?.sport_id || '')
      setSelectedTournamentId(
        (prev) => prev || cat?.tournaments?.[0]?.tournament?.tournament_id || ''
      )
      setSelectedMatchId((prev) => prev || cat?.matches?.[0]?.match_id || '')
    } catch (err) {
      setStatusBanner({
        kind: 'error',
        message: err?.message || 'Unable to load management catalog from FastAPI.',
      })
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    Promise.all([fetchManagementCatalog(), fetchManagedEncounters()])
      .then(([cat, encList]) => {
        if (!active) return
        setCatalog(cat)
        setManagedEncounters(encList || [])
        setTourneySportId((prev) => prev || cat?.sports?.[0]?.sport_id || '')
        setSelectedTournamentId(
          (prev) => prev || cat?.tournaments?.[0]?.tournament?.tournament_id || ''
        )
        setSelectedMatchId((prev) => prev || cat?.matches?.[0]?.match_id || '')
      })
      .catch((err) => {
        if (!active) return
        setStatusBanner({
          kind: 'error',
          message: err?.message || 'Unable to load management catalog from FastAPI.',
        })
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const selectedTournament = useMemo(
    () =>
      catalog?.tournaments?.find(
        (item) => item.tournament.tournament_id === selectedTournamentId
      )?.tournament || null,
    [catalog, selectedTournamentId]
  )

  const tournamentMatches = useMemo(() => {
    if (!catalog?.matches) return []
    if (!selectedTournamentId) return catalog.matches
    return catalog.matches.filter((m) => m.tournament_id === selectedTournamentId)
  }, [catalog, selectedTournamentId])

  const selectedMatch = useMemo(
    () => catalog?.matches?.find((m) => m.match_id === selectedMatchId) || null,
    [catalog, selectedMatchId]
  )

  const activeTournamentSportId = selectedTournament?.sport_id || ''
  const activeMatchSportId =
    selectedMatch?.sport_id || selectedTournament?.sport_id || ''

  const teamsForTournament = useMemo(() => {
    if (!catalog?.teams) return []
    if (!activeTournamentSportId) return catalog.teams
    return catalog.teams.filter((t) => t.sport_id === activeTournamentSportId)
  }, [catalog, activeTournamentSportId])

  const teamsForMatchEncounter = useMemo(() => {
    if (!catalog?.teams) return []
    if (selectedMatch?.team_ids?.length) {
      return catalog.teams.filter((t) => selectedMatch.team_ids.includes(t.team_id))
    }
    if (!activeMatchSportId) return catalog.teams
    return catalog.teams.filter((t) => t.sport_id === activeMatchSportId)
  }, [catalog, selectedMatch, activeMatchSportId])

  const playersForMatchEncounter = useMemo(() => {
    if (!catalog?.people) return []
    const allowedTeamIds = new Set(teamsForMatchEncounter.map((t) => t.team_id))
    return catalog.people.filter((p) => {
      if (activeMatchSportId && p.sport_id && p.sport_id !== activeMatchSportId) {
        return false
      }
      if (allowedTeamIds.size > 0 && p.associated_teams?.length) {
        return p.associated_teams.some((tid) => allowedTeamIds.has(tid))
      }
      return true
    })
  }, [catalog, teamsForMatchEncounter, activeMatchSportId])

  const incidentsForMatch = useMemo(() => {
    if (!catalog?.incidents) return []
    if (!activeMatchSportId) return catalog.incidents
    return catalog.incidents.filter((i) => i.sport_id === activeMatchSportId)
  }, [catalog, activeMatchSportId])

  const filteredManagedEncounters = useMemo(() => {
    return managedEncounters.filter((item) => {
      if (curationFilter !== 'all' && item.encounter.curation_status !== curationFilter) {
        return false
      }
      return true
    })
  }, [managedEncounters, curationFilter])

  const handleSelectTournament = (tid) => {
    setSelectedTournamentId(tid)
    setMatchTeamIds([])
    const firstMatch = catalog?.matches?.find((m) => m.tournament_id === tid)
    if (firstMatch) {
      setSelectedMatchId(firstMatch.match_id)
      setEncTeams([])
      setEncPlayers([])
      setEncIncidentIds([])
    }
  }

  const handleSelectMatch = (mid) => {
    setSelectedMatchId(mid)
    setEncTeams([])
    setEncPlayers([])
    setEncIncidentIds([])
  }

  const handleCreateTournament = async (e) => {
    e.preventDefault()
    if (!tourneySportId || !tourneyName.trim()) return
    setBusyKey('create-tournament')
    setStatusBanner(null)
    try {
      const created = await createTournament({
        sport_id: tourneySportId,
        name: tourneyName.trim(),
        season: tourneySeason.trim() || null,
        stage: tourneyStage.trim() || null,
      })
      setStatusBanner({
        kind: 'success',
        message: `Created tournament "${created.name}" (${created.tournament_id}).`,
      })
      setTourneyName('')
      setTourneySeason('')
      setTourneyStage('')
      await loadWorkspaceData()
      setSelectedTournamentId(created.tournament_id)
    } catch (err) {
      setStatusBanner({ kind: 'error', message: err?.message || 'Tournament creation failed.' })
    } finally {
      setBusyKey(null)
    }
  }

  const handleCreateMatch = async (e) => {
    e.preventDefault()
    if (!selectedTournamentId || !matchLabel.trim()) return
    setBusyKey('create-match')
    setStatusBanner(null)
    try {
      const durationNum = matchDuration.trim() ? Number(matchDuration.trim()) : null
      const res = await createMatch({
        tournament_id: selectedTournamentId,
        match_label: matchLabel.trim(),
        team_ids: matchTeamIds,
        duration_seconds: Number.isFinite(durationNum) ? durationNum : null,
        broadcast_info: matchBroadcastInfo.trim() || null,
        video_provider: matchVideoId.trim() ? 'youtube' : null,
        video_id: matchVideoId.trim() || null,
      })
      setStatusBanner({ kind: 'success', message: res.message })
      setMatchLabel('')
      setMatchDuration('')
      setMatchBroadcastInfo('')
      setMatchVideoId('')
      setMatchTeamIds([])
      await loadWorkspaceData()
      setSelectedMatchId(res.match.match_id)
      if (onEncountersUpdated) {
        onEncountersUpdated()
      }
    } catch (err) {
      setStatusBanner({ kind: 'error', message: err?.message || 'Match creation failed.' })
    } finally {
      setBusyKey(null)
    }
  }

  const handleCreateEncounter = async (e) => {
    e.preventDefault()
    if (!selectedMatchId) return
    setBusyKey('create-encounter')
    setStatusBanner(null)
    try {
      const res = await createManagedEncounter({
        match_id: selectedMatchId,
        sport_id: activeMatchSportId || null,
        involved_teams: encTeams,
        involved_players: encPlayers,
        timestamp_label: encStartLabel.trim() || null,
        end_timestamp_label: encEndLabel.trim() || null,
        timestamp_origin: encOrigin,
        related_incident_ids: encIncidentIds,
        source_ids: encSourceIds,
        no_story_reason: encNoStoryReason.trim() || null,
      })
      const warnSuffix = res.validation?.warnings?.length
        ? ` Note: ${res.validation.warnings.join(' ')}`
        : ''
      setStatusBanner({
        kind: 'success',
        message: `${res.message}${warnSuffix}`,
      })
      setEncStartLabel('')
      setEncEndLabel('')
      setEncIncidentIds([])
      setEncSourceIds([])
      setEncNoStoryReason('')
      await loadWorkspaceData()
    } catch (err) {
      setStatusBanner({ kind: 'error', message: err?.message || 'Encounter creation failed.' })
    } finally {
      setBusyKey(null)
    }
  }

  const handleReviewEncounter = async (encounterId, action) => {
    setBusyKey(`review-${encounterId}`)
    setStatusBanner(null)
    try {
      const res =
        action === 'approve'
          ? await approveManagedEncounter(encounterId)
          : await rejectManagedEncounter(encounterId)
      setStatusBanner({ kind: 'success', message: res.message })
      await loadWorkspaceData()
      if (onEncountersUpdated) {
        onEncountersUpdated()
      }
    } catch (err) {
      setStatusBanner({ kind: 'error', message: err?.message || 'Review action failed.' })
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <div className="subview">
      <div className="subview-hero">
        <div>
          <span className="subview-eyebrow">
            <Database size={13} /> Curator Data Studio
          </span>
          <h1 className="subview-title">Tournament &amp; Encounter Management</h1>
          <p className="subview-desc">
            Create competitions, matches, and manually curated encounters across any registered
            sport or game. Only validated and approved encounters appear on the public Match
            Center timeline.
          </p>
        </div>
        <button type="button" className="subview-cta" onClick={onGoToMatchCenter}>
          <span>View Match Center</span>
          <ArrowRight size={15} />
        </button>
      </div>

      {statusBanner && (
        <div className={`ingestion-banner is-${statusBanner.kind}`}>
          {statusBanner.kind === 'error' ? <AlertCircle size={15} /> : <CheckCircle2 size={15} />}
          <span>{statusBanner.message}</span>
        </div>
      )}

      {loading && !catalog ? (
        <div className="info-tile">Loading registered sports, tournaments, and encounters...</div>
      ) : (
        <>
          <div className="subview-grid subview-grid--2">
            {/* Tournament Management */}
            <section className="subview-panel" aria-label="Tournament management">
              <div className="subview-panel__header">
                <h2>
                  <Trophy size={16} className="inline-icon" /> Tournaments &amp; Competitions
                </h2>
                <span className="subview-pill">
                  {catalog?.tournaments?.length || 0} Registered
                </span>
              </div>

              <form className="mgmt-form" onSubmit={handleCreateTournament}>
                <div className="mgmt-row">
                  <select
                    className="ingestion-input"
                    value={tourneySportId}
                    onChange={(e) => setTourneySportId(e.target.value)}
                    aria-label="Tournament sport"
                    required
                  >
                    {(catalog?.sports || []).map((sport) => (
                      <option key={sport.sport_id} value={sport.sport_id}>
                        {sport.name} ({sport.category})
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="Season / Year (e.g. 2026)"
                    value={tourneySeason}
                    onChange={(e) => setTourneySeason(e.target.value)}
                  />
                </div>
                <div className="mgmt-row">
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="Tournament / Competition name"
                    value={tourneyName}
                    onChange={(e) => setTourneyName(e.target.value)}
                    required
                  />
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="Stage (optional)"
                    value={tourneyStage}
                    onChange={(e) => setTourneyStage(e.target.value)}
                  />
                </div>
                <button
                  type="submit"
                  className="subview-cta"
                  disabled={busyKey === 'create-tournament' || !tourneyName.trim()}
                >
                  <Plus size={14} /> Create Tournament
                </button>
              </form>

              <div className="mgmt-list">
                {(catalog?.tournaments || []).map(({ tournament, match_count }) => (
                  <button
                    key={tournament.tournament_id}
                    type="button"
                    className={`mgmt-select-card ${
                      selectedTournamentId === tournament.tournament_id ? 'is-selected' : ''
                    }`}
                    onClick={() => handleSelectTournament(tournament.tournament_id)}
                  >
                    <div>
                      <strong>{tournament.name}</strong>
                      <span>
                        {tournament.sport_id}
                        {tournament.season ? ` · ${tournament.season}` : ''}
                      </span>
                    </div>
                    <span className="subview-pill">{match_count} Matches</span>
                  </button>
                ))}
              </div>
            </section>

            {/* Match Management */}
            <section className="subview-panel" aria-label="Match management">
              <div className="subview-panel__header">
                <h2>
                  <Calendar size={16} className="inline-icon" /> Matches in Selected Tournament
                </h2>
                <span className="subview-pill">
                  {selectedTournament ? selectedTournament.name : 'Select tournament'}
                </span>
              </div>

              <form className="mgmt-form" onSubmit={handleCreateMatch}>
                <div className="mgmt-row">
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="Match label (e.g. Qualifier 1)"
                    value={matchLabel}
                    onChange={(e) => setMatchLabel(e.target.value)}
                    required
                  />
                  <input
                    type="number"
                    min="1"
                    className="ingestion-input"
                    placeholder="Duration (seconds, optional)"
                    value={matchDuration}
                    onChange={(e) => setMatchDuration(e.target.value)}
                  />
                </div>
                <div className="mgmt-row">
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="Broadcast info / stream note (optional)"
                    value={matchBroadcastInfo}
                    onChange={(e) => setMatchBroadcastInfo(e.target.value)}
                  />
                  <input
                    type="text"
                    className="ingestion-input"
                    placeholder="YouTube Video ID (optional)"
                    value={matchVideoId}
                    onChange={(e) => setMatchVideoId(e.target.value)}
                  />
                </div>

                {teamsForTournament.length > 0 && (
                  <div className="mgmt-chips-block">
                    <span className="mgmt-chips-label">Participants</span>
                    <div className="mgmt-chips">
                      {teamsForTournament.map((team) => (
                        <button
                          key={team.team_id}
                          type="button"
                          className={`mgmt-chip ${
                            matchTeamIds.includes(team.team_id) ? 'is-active' : ''
                          }`}
                          onClick={() =>
                            setMatchTeamIds((prev) => toggleSelection(prev, team.team_id))
                          }
                        >
                          {team.name}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <button
                  type="submit"
                  className="subview-cta"
                  disabled={
                    busyKey === 'create-match' || !selectedTournamentId || !matchLabel.trim()
                  }
                >
                  <Plus size={14} /> Add Match
                </button>
              </form>

              <div className="mgmt-list">
                {tournamentMatches.map((m) => (
                  <button
                    key={m.match_id}
                    type="button"
                    className={`mgmt-select-card ${
                      selectedMatchId === m.match_id ? 'is-selected' : ''
                    }`}
                    onClick={() => handleSelectMatch(m.match_id)}
                  >
                    <div>
                      <strong>{m.match_label || m.match_id}</strong>
                      <span>
                        {(m.team_ids || []).join(' vs ') || 'Open roster'}
                        {m.duration_seconds ? ` · ${m.duration_seconds}s` : ''}
                      </span>
                    </div>
                    <span className="subview-pill">{m.sport_id || activeTournamentSportId}</span>
                  </button>
                ))}
              </div>
            </section>
          </div>

          {/* Encounter Curation Form */}
          <section className="subview-panel" aria-label="Curate encounter">
            <div className="subview-panel__header">
              <h2>
                <Layers size={16} className="inline-icon" /> Add Match Encounter (Pending Review)
              </h2>
              <span className="subview-pill">
                Match: {selectedMatch ? selectedMatch.match_label || selectedMatch.match_id : 'None'}
              </span>
            </div>

            <form className="mgmt-form" onSubmit={handleCreateEncounter}>
              <div className="mgmt-row mgmt-row--4">
                <input
                  type="text"
                  className="ingestion-input"
                  placeholder="Start (MM:SS or H:MM:SS)"
                  value={encStartLabel}
                  onChange={(e) => setEncStartLabel(e.target.value)}
                  required
                />
                <input
                  type="text"
                  className="ingestion-input"
                  placeholder="End timestamp (optional)"
                  value={encEndLabel}
                  onChange={(e) => setEncEndLabel(e.target.value)}
                />
                <select
                  className="ingestion-input"
                  value={encOrigin}
                  onChange={(e) => setEncOrigin(e.target.value)}
                  aria-label="Timestamp origin"
                >
                  <option value="manual_curated">Manually Curated Timestamp</option>
                  <option value="automatic_detected">Automatically Obtained Timestamp</option>
                </select>
                <input
                  type="text"
                  className="ingestion-input"
                  placeholder="No-story note (if no rivalry history)"
                  value={encNoStoryReason}
                  onChange={(e) => setEncNoStoryReason(e.target.value)}
                />
              </div>

              <div className="mgmt-selectors-grid">
                <div className="mgmt-chips-block">
                  <span className="mgmt-chips-label">Involved Teams</span>
                  <div className="mgmt-chips">
                    {teamsForMatchEncounter.map((team) => (
                      <button
                        key={team.team_id}
                        type="button"
                        className={`mgmt-chip ${encTeams.includes(team.team_id) ? 'is-active' : ''}`}
                        onClick={() => setEncTeams((prev) => toggleSelection(prev, team.team_id))}
                      >
                        {team.name}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="mgmt-chips-block">
                  <span className="mgmt-chips-label">Involved Players</span>
                  <div className="mgmt-chips">
                    {playersForMatchEncounter.map((person) => (
                      <button
                        key={person.person_id}
                        type="button"
                        className={`mgmt-chip ${
                          encPlayers.includes(person.person_id) ? 'is-active' : ''
                        }`}
                        onClick={() =>
                          setEncPlayers((prev) => toggleSelection(prev, person.person_id))
                        }
                      >
                        {person.name}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="mgmt-chips-block">
                  <span className="mgmt-chips-label">Linked Historical Incidents</span>
                  <div className="mgmt-chips">
                    {incidentsForMatch.map((inc) => (
                      <button
                        key={inc.incident_id}
                        type="button"
                        className={`mgmt-chip ${
                          encIncidentIds.includes(inc.incident_id) ? 'is-active' : ''
                        }`}
                        onClick={() =>
                          setEncIncidentIds((prev) => toggleSelection(prev, inc.incident_id))
                        }
                      >
                        {inc.title}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="mgmt-chips-block">
                  <span className="mgmt-chips-label">Source References</span>
                  <div className="mgmt-chips">
                    {(catalog?.sources || []).map((src) => (
                      <button
                        key={src.source_id}
                        type="button"
                        className={`mgmt-chip ${
                          encSourceIds.includes(src.source_id) ? 'is-active' : ''
                        }`}
                        onClick={() =>
                          setEncSourceIds((prev) => toggleSelection(prev, src.source_id))
                        }
                      >
                        {src.title}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <button
                type="submit"
                className="subview-cta"
                disabled={busyKey === 'create-encounter' || !selectedMatchId || !encStartLabel.trim()}
              >
                <Clock size={14} /> Validate &amp; Queue Encounter
              </button>
            </form>
          </section>

          {/* Encounter Review & Validation Queue */}
          <section className="subview-panel" aria-label="Encounter review queue">
            <div className="subview-panel__header">
              <h2>
                <ShieldCheck size={16} className="inline-icon" /> Encounter Validation &amp; Review
              </h2>
              <div className="mgmt-filter-tabs">
                {['all', 'pending', 'approved', 'rejected'].map((status) => (
                  <button
                    key={status}
                    type="button"
                    className={`mgmt-chip ${curationFilter === status ? 'is-active' : ''}`}
                    onClick={() => setCurationFilter(status)}
                  >
                    {status}
                  </button>
                ))}
              </div>
            </div>

            <div className="candidate-queue">
              {filteredManagedEncounters.map(({ encounter, validation }) => (
                <div key={encounter.encounter_id} className="candidate-card">
                  <div className="archive-item-head">
                    <span className={`subview-pill mgmt-status is-${encounter.curation_status}`}>
                      {encounter.curation_status}
                    </span>
                    <span className="subview-pill">
                      {encounter.is_curated_manual_timestamp
                        ? 'Manual Curated Timestamp'
                        : 'Automatic Timestamp'}
                    </span>
                    <span className="archive-cat">
                      {encounter.sport_id} · {encounter.match_label || encounter.match_id} ·{' '}
                      {encounter.timestamp_label || encounter.timestamp || 'Unset'}
                    </span>
                  </div>

                  <div className="candidate-meta">
                    <span>ID: {encounter.encounter_id}</span>
                    <span>Teams: {(encounter.involved_teams || []).join(', ') || 'None'}</span>
                    <span>Players: {(encounter.involved_players || []).join(', ') || 'None'}</span>
                    <span>
                      Incidents: {encounter.related_incident_ids?.length || 0} · Sources:{' '}
                      {encounter.source_ids?.length || 0}
                    </span>
                  </div>

                  {encounter.no_story_reason && (
                    <p className="info-tile__note">No-story note: {encounter.no_story_reason}</p>
                  )}

                  {!validation.valid && validation.errors?.length > 0 && (
                    <div className="candidate-dup-warn">
                      <AlertCircle size={13} /> {validation.errors.join(' ')}
                    </div>
                  )}

                  {validation.warnings?.length > 0 && (
                    <p className="info-tile__note">{validation.warnings.join(' ')}</p>
                  )}

                  <div className="candidate-actions">
                    {encounter.curation_status !== 'approved' &&
                      encounter.curation_status !== 'rejected' && (
                        <button
                          type="button"
                          className="cand-btn cand-btn--approve"
                          disabled={
                            busyKey === `review-${encounter.encounter_id}` || !validation.valid
                          }
                          onClick={() => handleReviewEncounter(encounter.encounter_id, 'approve')}
                        >
                          <Check size={14} /> Approve to Timeline
                        </button>
                      )}
                    {encounter.curation_status !== 'rejected' && (
                      <button
                        type="button"
                        className="cand-btn cand-btn--reject"
                        disabled={busyKey === `review-${encounter.encounter_id}`}
                        onClick={() => handleReviewEncounter(encounter.encounter_id, 'reject')}
                      >
                        <X size={14} /> Reject
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  )
}

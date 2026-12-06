import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { BookOpen, Calendar, ChevronDown, ChevronUp, ExternalLink, Sparkles, X } from 'lucide-react'
import AskClutchIQ from './components/AskClutchIQ'
import Header from './components/Header'
import ManagementView from './components/ManagementView'
import MatchBanner from './components/MatchBanner'
import { SettingsView, StoryArchiveView } from './components/SecondaryViews'
import Sidebar from './components/Sidebar'
import SportMatchSelector from './components/SportMatchSelector'
import StoryNotification from './components/StoryNotification'
import StoryPanel from './components/StoryPanel'
import Timeline from './components/Timeline'
import VideoPlayer from './components/VideoPlayer'
import {
  askClutchIQ,
  fetchBackendHealth,
  fetchBackendStories,
  fetchManagementCatalog,
  fetchMatchEncounters,
  getMatchContext,
  getMatchEvents,
  getQAConfig,
  getStoryPanelData,
  mapBackendEncountersToTimelineEvents,
} from './services/clutchService'
import {
  buildMatchOptionsFromCatalog,
  buildSportOptionsFromCatalog,
  buildStoryPanelForMatch,
  filterMatchesBySport,
} from './utils/matchCatalog'
import { createStoryEngineState, evaluateStoryEvents } from './utils/storyEngine'
import { PLAYER_STATES } from './utils/youtubeApi'
import './App.css'

function createSportWelcomeMessage(sport) {
  const label = sport?.fullName || sport?.label || 'this sport'
  return {
    id: `welcome-sport-${sport?.sportId || 'generic'}`,
    role: 'assistant',
    classification: 'Knowledge Base Context',
    text: `Ask any question about ${label} rivalries from RivalIQ's verified knowledge base.`,
    sources: [],
  }
}

function createWelcomeMessage(activeMatch) {
  const leftName = activeMatch?.teams?.left?.name || 'Team 1'
  const rightName = activeMatch?.teams?.right?.name || 'Team 2'
  const stageName = activeMatch?.stage || activeMatch?.tournament || 'this match'
  return {
    id: `welcome-${activeMatch?.matchId || 'default'}`,
    role: 'assistant',
    classification: 'Match Context',
    text: `Ask any question about ${leftName} vs ${rightName} in ${stageName}.`,
    sources: [],
  }
}

function isValidHttpUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return false
  try {
    const parsed = new URL(rawUrl)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

function isStudioPath() {
  if (typeof window === 'undefined') return false
  const path = window.location.pathname.toLowerCase()
  return path === '/studio' || path.startsWith('/studio/')
}

export default function App() {
  const defaultMatch = getMatchContext()
  const defaultStoriesData = getStoryPanelData()
  const qaConfig = getQAConfig()

  const [catalogSports, setCatalogSports] = useState([])
  const [matchOptions, setMatchOptions] = useState(() => [defaultMatch])
  const [selectedSportId, setSelectedSportId] = useState(defaultMatch.sportId || 'bgmi')
  const [selectedMatchId, setSelectedMatchId] = useState(defaultMatch.matchId)
  const [selectedMatchBySport, setSelectedMatchBySport] = useState(() => ({
    [defaultMatch.sportId || 'bgmi']: defaultMatch.matchId,
  }))

  const sportOptions = useMemo(
    () => buildSportOptionsFromCatalog(catalogSports, matchOptions),
    [catalogSports, matchOptions]
  )

  const matchesForSport = useMemo(
    () => filterMatchesBySport(matchOptions, selectedSportId),
    [matchOptions, selectedSportId]
  )

  const activeSport =
    sportOptions.find((s) => s.sportId === selectedSportId) || sportOptions[0] || null

  const activeMatch = useMemo(() => {
    if (matchesForSport.length === 0) return null
    return (
      matchesForSport.find((m) => m.matchId === selectedMatchId) ||
      matchesForSport[0]
    )
  }, [matchesForSport, selectedMatchId])

  const match = activeMatch || defaultMatch

  const minSeconds = match.video?.defaultStartSeconds ?? 0
  const maxSeconds = match.video?.defaultEndSeconds ?? 300

  const [isStudioMode, setIsStudioMode] = useState(isStudioPath)
  const [studioView, setStudioView] = useState('management')
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)

  // Video segment bounds (fan playback only; curator management lives in /studio)
  const appliedStart = minSeconds
  const appliedEnd = maxSeconds

  // Live YouTube IFrame API playback state
  const [currentTime, setCurrentTime] = useState(minSeconds)
  const [playerState, setPlayerState] = useState(PLAYER_STATES.UNSTARTED)
  const playerStateRef = useRef(PLAYER_STATES.UNSTARTED)
  const currentTimeRef = useRef(minSeconds)
  const [segmentEnded, setSegmentEnded] = useState(false)
  const [seekRequest, setSeekRequest] = useState(null)

  // Event-driven multi-encounter story notification state
  const engineStateRef = useRef(createStoryEngineState(minSeconds))
  const [timelineEvents, setTimelineEvents] = useState(() =>
    getMatchEvents(defaultMatch.matchId)
  )
  const [triggeredEventIds, setTriggeredEventIds] = useState(() => new Set())
  const [activeEvent, setActiveEvent] = useState(
    () => getMatchEvents(defaultMatch.matchId)[0] || null
  )
  const [storyData, setStoryData] = useState(defaultStoriesData)
  const [notificationVisible, setNotificationVisible] = useState(false)
  const [backstoryExpanded, setBackstoryExpanded] = useState(false)
  const [autoShowOnEnter, setAutoShowOnEnter] = useState(false)

  // Ask RivalIQ thread state + backend health (exposed to /studio SettingsView only)
  const [backendHealth, setBackendHealth] = useState({
    reachable: false,
    mode: 'local-offline-fallback',
    gemini_configured: false,
  })
  const [suggestedQuestions, setSuggestedQuestions] = useState(
    qaConfig.suggestedQuestions
  )
  const [chatLoading, setChatLoading] = useState(false)
  const [chatMessages, setChatMessages] = useState(() => [
    createWelcomeMessage(defaultMatch),
  ])

  useEffect(() => {
    const onPopState = () => {
      setIsStudioMode(isStudioPath())
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  const applyEncountersPayload = useCallback((encountersPayload) => {
    if (!encountersPayload) return
    const dynamicEvents = mapBackendEncountersToTimelineEvents(encountersPayload)
    setTimelineEvents(dynamicEvents)
    const firstCardEvent = dynamicEvents.find((e) => e.show_card !== false) || null
    setActiveEvent(firstCardEvent)
  }, [])

  const loadCatalogOptions = useCallback(async () => {
    try {
      const catalog = await fetchManagementCatalog()
      setCatalogSports(Array.isArray(catalog?.sports) ? catalog.sports : [])
      const options = buildMatchOptionsFromCatalog(catalog, defaultMatch)
      if (options.length > 0) {
        setMatchOptions(options)
      }
    } catch {
      // Backend offline; keep local default match fallback
    }
  }, [defaultMatch])

  useEffect(() => {
    const onFocusRefresh = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        return
      }
      loadCatalogOptions()
    }
    window.addEventListener('focus', onFocusRefresh)
    document.addEventListener('visibilitychange', onFocusRefresh)
    return () => {
      window.removeEventListener('focus', onFocusRefresh)
      document.removeEventListener('visibilitychange', onFocusRefresh)
    }
  }, [loadCatalogOptions])

  useEffect(() => {
    const stateNow = playerStateRef.current
    if (stateNow === PLAYER_STATES.UNSTARTED || stateNow === PLAYER_STATES.CUED) {
      currentTimeRef.current = appliedStart
      setCurrentTime(appliedStart)
      engineStateRef.current = createStoryEngineState(appliedStart)
    }
  }, [appliedStart, activeMatch?.matchId])

  useEffect(() => {
    let active = true
    Promise.allSettled([fetchBackendHealth(), fetchManagementCatalog()]).then(
      ([healthRes, catalogRes]) => {
        if (!active) return
        if (healthRes.status === 'fulfilled' && healthRes.value) {
          setBackendHealth(healthRes.value)
        }
        if (catalogRes.status === 'fulfilled' && catalogRes.value) {
          setCatalogSports(
            Array.isArray(catalogRes.value.sports) ? catalogRes.value.sports : []
          )
          const options = buildMatchOptionsFromCatalog(
            catalogRes.value,
            defaultMatch
          )
          if (options.length > 0) {
            setMatchOptions(options)
          }
        }
      }
    )
    return () => {
      active = false
    }
  }, [defaultMatch])

  const activeMatchRef = useRef(activeMatch)
  useEffect(() => {
    activeMatchRef.current = activeMatch
  }, [activeMatch])

  const [matchReloadKey, setMatchReloadKey] = useState(0)
  const activeMatchId = activeMatch?.matchId || null

  useEffect(() => {
    const targetMatch = activeMatchRef.current
    if (!activeMatchId || !targetMatch) return
    let active = true
    Promise.all([
      fetchBackendStories(activeMatchId),
      fetchMatchEncounters(activeMatchId),
    ]).then(([storiesPayload, encountersPayload]) => {
      if (!active) return
      setStoryData(buildStoryPanelForMatch(storiesPayload, targetMatch, defaultStoriesData))
      if (storiesPayload?.stories?.length > 0 && storiesPayload?.suggested_questions?.length) {
        setSuggestedQuestions(storiesPayload.suggested_questions)
      } else if (storiesPayload) {
        setSuggestedQuestions([])
      } else if (activeMatchId === defaultMatch.matchId) {
        setSuggestedQuestions(qaConfig.suggestedQuestions)
      } else {
        setSuggestedQuestions([])
      }

      if (encountersPayload) {
        applyEncountersPayload(encountersPayload)
      } else {
        const localEvents = getMatchEvents(activeMatchId)
        setTimelineEvents(localEvents)
        setActiveEvent(localEvents.find((e) => e.show_card !== false) || null)
      }
    })
    return () => {
      active = false
    }
  }, [activeMatchId, matchReloadKey, defaultMatch.matchId, defaultStoriesData, qaConfig.suggestedQuestions, applyEncountersPayload])

  const refreshMatchAndCatalog = useCallback(async () => {
    await loadCatalogOptions()
    const encountersPayload = await fetchMatchEncounters(match.matchId)
    applyEncountersPayload(encountersPayload)
  }, [loadCatalogOptions, match.matchId, applyEncountersPayload])

  const resetPlaybackForMatch = useCallback(
    (nextMatch) => {
      if (!nextMatch) {
        setNotificationVisible(false)
        setBackstoryExpanded(false)
        return
      }
      const nextStart = nextMatch.video?.defaultStartSeconds ?? 0
      setSelectedMatchId(nextMatch.matchId)
      setSelectedMatchBySport((prev) => ({
        ...prev,
        [nextMatch.sportId || 'bgmi']: nextMatch.matchId,
      }))
      setCurrentTime(nextStart)
      currentTimeRef.current = nextStart
      setPlayerState(PLAYER_STATES.UNSTARTED)
      playerStateRef.current = PLAYER_STATES.UNSTARTED
      setSegmentEnded(false)
      setSeekRequest(null)
      setNotificationVisible(false)
      setBackstoryExpanded(false)
      engineStateRef.current = createStoryEngineState(nextStart)
      setTriggeredEventIds(new Set())
      const fallbackEvents = getMatchEvents(nextMatch.matchId)
      setTimelineEvents(fallbackEvents)
      setActiveEvent(fallbackEvents.find((e) => e.show_card !== false) || null)
      setStoryData(buildStoryPanelForMatch(null, nextMatch, defaultStoriesData))
      setSuggestedQuestions(
        nextMatch.matchId === defaultMatch.matchId ? qaConfig.suggestedQuestions : []
      )
      setChatMessages([createWelcomeMessage(nextMatch)])
    },
    [defaultMatch.matchId, defaultStoriesData, qaConfig.suggestedQuestions]
  )

  const handleSelectMatch = useCallback(
    (nextMatchId) => {
      const nextMatch =
        matchOptions.find((m) => m.matchId === nextMatchId) || defaultMatch
      if (nextMatch.sportId) {
        setSelectedSportId(nextMatch.sportId)
      }
      resetPlaybackForMatch(nextMatch)
      if (nextMatch.matchId === activeMatchId) {
        setMatchReloadKey((k) => k + 1)
      }
      loadCatalogOptions()
    },
    [matchOptions, defaultMatch, activeMatchId, resetPlaybackForMatch, loadCatalogOptions]
  )

  const handleSelectSport = useCallback(
    (nextSportId) => {
      setSelectedSportId(nextSportId)
      const candidates = filterMatchesBySport(matchOptions, nextSportId)
      if (candidates.length === 0) {
        resetPlaybackForMatch(null)
        const targetSport = sportOptions.find((s) => s.sportId === nextSportId) || {
          sportId: nextSportId,
          label: nextSportId,
        }
        setSuggestedQuestions([])
        setChatMessages([createSportWelcomeMessage(targetSport)])
        loadCatalogOptions()
        return
      }
      const rememberedId = selectedMatchBySport[nextSportId]
      const targetMatch =
        candidates.find((m) => m.matchId === rememberedId) || candidates[0]
      resetPlaybackForMatch(targetMatch)
      loadCatalogOptions()
    },
    [matchOptions, selectedMatchBySport, sportOptions, resetPlaybackForMatch, loadCatalogOptions]
  )

  const runStoryEngine = useCallback(
    (timeValue, isPlayingNow) => {
      const { nextState, activeEventToShow, shouldHideCard } = evaluateStoryEvents({
        state: engineStateRef.current,
        events: timelineEvents,
        currentTime: timeValue,
        isPlaying: isPlayingNow,
        segmentStart: appliedStart,
        segmentEnd: appliedEnd,
      })

      engineStateRef.current = nextState
      setTriggeredEventIds(new Set(nextState.triggeredIds))

      if (activeEventToShow) {
        setActiveEvent(activeEventToShow)
        setNotificationVisible(true)
      } else if (shouldHideCard) {
        setNotificationVisible(false)
      }
    },
    [timelineEvents, appliedStart, appliedEnd]
  )

  const handleTimeUpdate = useCallback(
    (timeValue) => {
      currentTimeRef.current = timeValue
      setCurrentTime(timeValue)
      if (timeValue < appliedEnd - 0.5) {
        setSegmentEnded(false)
      }
      runStoryEngine(timeValue, playerStateRef.current === PLAYER_STATES.PLAYING)
    },
    [appliedEnd, runStoryEngine]
  )

  const handlePlayerStateChange = useCallback(
    (nextState) => {
      playerStateRef.current = nextState
      setPlayerState(nextState)
      if (nextState === PLAYER_STATES.PLAYING) {
        setSegmentEnded(false)
        runStoryEngine(currentTimeRef.current, true)
      }
    },
    [runStoryEngine]
  )

  const handleSegmentEndReached = useCallback(() => {
    setSegmentEnded(true)
    playerStateRef.current = PLAYER_STATES.ENDED
    setPlayerState(PLAYER_STATES.ENDED)
  }, [])

  const handleSeek = useCallback(
    (targetSeconds, autoPlay = false) => {
      currentTimeRef.current = targetSeconds
      setCurrentTime(targetSeconds)
      setSegmentEnded(false)
      setSeekRequest({ time: targetSeconds, autoPlay, nonce: Date.now() })
      runStoryEngine(
        targetSeconds,
        autoPlay || playerStateRef.current === PLAYER_STATES.PLAYING
      )
    },
    [runStoryEngine]
  )

  const handleReplaySegment = useCallback(() => {
    engineStateRef.current = createStoryEngineState(appliedStart)
    setTriggeredEventIds(new Set())
    handleSeek(appliedStart, true)
  }, [appliedStart, handleSeek])

  const handleAskQuestion = async (questionText) => {
    const trimmed = questionText.trim()
    if (!trimmed || chatLoading) return

    const userMsg = {
      id: `u-${Date.now()}`,
      role: 'user',
      text: trimmed,
    }

    setChatMessages((prev) => [...prev, userMsg])
    setChatLoading(true)

    try {
      const targetMatchId = activeMatch ? activeMatch.matchId : null
      const result = await askClutchIQ(trimmed, targetMatchId, selectedSportId)
      if (result.mode === 'gemini' || result.mode === 'demo-fallback') {
        setBackendHealth((prev) => ({
          ...prev,
          reachable: true,
          mode: result.mode,
          gemini_configured: result.mode === 'gemini',
        }))
      }
      const botMsg = {
        id: `a-${Date.now() + 1}`,
        role: 'assistant',
        sourceLabel: result.providerLabel || 'RivalIQ Companion',
        classification: result.classification,
        text: result.answer,
        sections: result.sections || [],
        sources: result.sources,
      }
      setChatMessages((prev) => [...prev, botMsg])
    } finally {
      setChatLoading(false)
    }
  }

  const handleResetSegment = () => {
    setCurrentTime(minSeconds)
    setSegmentEnded(false)
    engineStateRef.current = createStoryEngineState(minSeconds)
    setTriggeredEventIds(new Set())
  }

  const handleExitStudio = () => {
    setIsStudioMode(false)
    setMobileMenuOpen(false)
    if (window.location.pathname !== '/') {
      window.history.pushState({}, '', '/')
    }
    loadCatalogOptions()
    if (autoShowOnEnter && activeMatch) {
      const cardEvent = timelineEvents.find((e) => e.show_card !== false)
      if (cardEvent) {
        setActiveEvent(cardEvent)
        setNotificationVisible(true)
      }
    }
  }

  const handleToggleStoryContext = () => {
    if (!notificationVisible) {
      const reachedWithCard = [...timelineEvents]
        .reverse()
        .find((e) => e.timestamp <= currentTime && e.show_card !== false)
      const fallbackCard = reachedWithCard || timelineEvents.find((e) => e.show_card !== false)
      if (!fallbackCard) {
        setNotificationVisible(false)
        return
      }
      setActiveEvent(fallbackCard)
    }
    setNotificationVisible((prev) => !prev)
  }

  const activeSources = activeEvent?.story_card?.sources || []
  const hasAnyStoryCard = timelineEvents.some((e) => e.show_card !== false)
  const cardVisibleNow = notificationVisible && activeEvent?.show_card !== false

  return (
    <div className="app-shell">
      {isStudioMode && (
        <Sidebar
          activeView={studioView}
          onSelectView={setStudioView}
          onExitStudio={handleExitStudio}
          mobileOpen={mobileMenuOpen}
          onCloseMobile={() => setMobileMenuOpen(false)}
        />
      )}

      <div className="app-workspace">
        <Header
          esportsTitle={
            activeMatch
              ? match.esportsTitle
              : activeSport?.fullName || activeSport?.label || 'RivalIQ'
          }
          tournament={activeMatch ? match.tournament : null}
          isStudioMode={isStudioMode}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onExitStudio={handleExitStudio}
        />

        <main className="app-content">
          {!isStudioMode && (
            <div className="match-center">
              <SportMatchSelector
                sports={sportOptions}
                selectedSportId={selectedSportId}
                onSelectSport={handleSelectSport}
                matches={matchesForSport}
                selectedMatchId={activeMatch?.matchId || ''}
                onSelectMatch={handleSelectMatch}
              />

              {activeMatch ? (
                <>
                  <MatchBanner match={match} />

                  <div className="match-center__grid">
                    <div className="match-center__primary">
                      <VideoPlayer
                        video={match.video}
                        appliedStart={appliedStart}
                        appliedEnd={appliedEnd}
                        currentTime={currentTime}
                        playerState={playerState}
                        segmentEnded={segmentEnded}
                        seekRequest={seekRequest}
                        notificationVisible={notificationVisible}
                        hasStoryContext={hasAnyStoryCard}
                        onTimeUpdate={handleTimeUpdate}
                        onPlayerStateChange={handlePlayerStateChange}
                        onSegmentEndReached={handleSegmentEndReached}
                        onToggleStoryContext={handleToggleStoryContext}
                        onResetSegment={handleResetSegment}
                        onReplaySegment={handleReplaySegment}
                      />

                      <Timeline
                        appliedStart={appliedStart}
                        appliedEnd={appliedEnd}
                        currentTime={currentTime}
                        events={timelineEvents}
                        triggeredEventIds={triggeredEventIds}
                        onSeek={(sec) => handleSeek(sec, false)}
                      />
                    </div>

                    <div className="match-center__secondary">
                      <StoryNotification
                        event={activeEvent}
                        storyCard={activeEvent?.story_card || null}
                        visible={cardVisibleNow}
                        backstoryExpanded={backstoryExpanded}
                        onDismiss={() => setNotificationVisible(false)}
                        onExploreBackstory={() => setBackstoryExpanded((prev) => !prev)}
                      />

                      {!cardVisibleNow && (
                        <section className="backstory-standby-card" aria-label="Rivalry story standby">
                          <p className="backstory-standby-card__text">
                            {hasAnyStoryCard
                              ? 'Rivalry story cards appear automatically during key moments in the match.'
                              : 'No published rivalry story cards are available for this match yet.'}
                          </p>
                          <div className="backstory-standby-card__actions">
                            {hasAnyStoryCard && (
                              <button
                                type="button"
                                className="backstory-btn backstory-btn--secondary"
                                onClick={handleToggleStoryContext}
                              >
                                <Sparkles size={14} />
                                <span>Show Story Card</span>
                              </button>
                            )}
                            <button
                              type="button"
                              className="backstory-btn backstory-btn--primary"
                              onClick={() => setBackstoryExpanded((prev) => !prev)}
                              aria-expanded={backstoryExpanded}
                            >
                              <BookOpen size={14} />
                              <span>Explore Full Backstory</span>
                              {backstoryExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                            </button>
                          </div>
                        </section>
                      )}

                      {backstoryExpanded && (
                        <section className="backstory-drawer" aria-label="Full backstory and sources">
                          <div className="backstory-drawer__header">
                            <div className="backstory-drawer__title">
                              <BookOpen size={15} />
                              <span>Full Backstory &amp; Sources</span>
                            </div>
                            <button
                              type="button"
                              className="backstory-drawer__close"
                              onClick={() => setBackstoryExpanded(false)}
                              aria-label="Close full backstory panel"
                            >
                              <X size={15} />
                            </button>
                          </div>

                          {activeSources.length > 0 && (
                            <div className="backstory-drawer__sources">
                              <div className="backstory-drawer__section-label">Verified Sources</div>
                              <ul className="backstory-drawer__source-list">
                                {activeSources.map((src) => {
                                  const hasUrl =
                                    src.source_origin === 'original_external' && isValidHttpUrl(src.url)
                                  return (
                                    <li key={src.source_id} className="backstory-drawer__source-item">
                                      <span
                                        className={`backstory-origin-tag ${
                                          hasUrl ? 'is-external' : 'is-curated'
                                        }`}
                                      >
                                        {hasUrl ? 'Original Source' : 'Curated Context'}
                                      </span>
                                      {hasUrl ? (
                                        <a
                                          href={src.url}
                                          target="_blank"
                                          rel="noreferrer"
                                          className="backstory-source-link"
                                        >
                                          <span>{src.title}</span>
                                          <ExternalLink size={12} />
                                        </a>
                                      ) : (
                                        <span>{src.title}</span>
                                      )}
                                      <span className="backstory-source-pub">— {src.publisher}</span>
                                    </li>
                                  )
                                })}
                              </ul>
                            </div>
                          )}

                          <StoryPanel key={match.matchId} storyData={storyData} />

                          <AskClutchIQ
                            messages={chatMessages}
                            isLoading={chatLoading}
                            suggestedQuestions={suggestedQuestions}
                            onAskQuestion={handleAskQuestion}
                          />
                        </section>
                      )}
                    </div>
                  </div>
                </>
              ) : (
                <div className="sport-empty-grid">
                  <section className="sport-empty-state" aria-label="No registered matches">
                    <div className="sport-empty-state__icon" aria-hidden="true">
                      <Calendar size={22} />
                    </div>
                    <h2 className="sport-empty-state__title">
                      No {activeSport?.label || 'sport'} video encounters registered yet
                    </h2>
                    <p className="sport-empty-state__desc">
                      Historical rivalry information is available through Ask RivalIQ, while timestamped video stories require a registered encounter.
                    </p>
                    {sportOptions.find((s) => s.matchCount > 0) && (
                      <button
                        type="button"
                        className="sport-empty-state__btn"
                        onClick={() => {
                          const firstReady = sportOptions.find((s) => s.matchCount > 0)
                          if (firstReady) handleSelectSport(firstReady.sportId)
                        }}
                      >
                        <span>
                          Browse {sportOptions.find((s) => s.matchCount > 0).label} matches
                        </span>
                      </button>
                    )}
                  </section>

                  <AskClutchIQ
                    messages={chatMessages}
                    isLoading={chatLoading}
                    suggestedQuestions={suggestedQuestions}
                    onAskQuestion={handleAskQuestion}
                  />
                </div>
              )}
            </div>
          )}

          {isStudioMode && studioView === 'management' && (
            <ManagementView
              onGoToMatchCenter={handleExitStudio}
              onEncountersUpdated={refreshMatchAndCatalog}
            />
          )}

          {isStudioMode && studioView === 'story-archive' && (
            <StoryArchiveView
              storyData={storyData}
              onGoToMatchCenter={handleExitStudio}
            />
          )}

          {isStudioMode && studioView === 'settings' && (
            <SettingsView
              autoShowSetting={autoShowOnEnter}
              onToggleAutoShowSetting={() => setAutoShowOnEnter((prev) => !prev)}
              backendHealth={backendHealth}
            />
          )}
        </main>
      </div>
    </div>
  )
}

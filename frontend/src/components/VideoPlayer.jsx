import { useEffect, useRef, useState } from 'react'
import {
  ExternalLink,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  Sparkles,
} from 'lucide-react'
import { formatDuration, formatSecondsToHMS } from '../utils/timeFormat'
import {
  SEEK_SETTLE_TIMEOUT_MS,
  evaluatePendingSeekSample,
  shouldClampToSegmentStart,
  shouldTriggerSegmentEnd,
} from '../utils/videoPlayback'
import { loadYouTubeIframeAPI, mapYTState, PLAYER_STATES } from '../utils/youtubeApi'
import './VideoPlayer.css'

export default function VideoPlayer({
  video,
  appliedStart,
  appliedEnd,
  currentTime,
  playerState,
  segmentEnded,
  seekRequest,
  notificationVisible,
  hasStoryContext = true,
  onTimeUpdate,
  onPlayerStateChange,
  onSegmentEndReached,
  onToggleStoryContext,
  onResetSegment,
  onReplaySegment,
}) {
  const hostRef = useRef(null)
  const playerRef = useRef(null)
  const pendingSeekRef = useRef(null)
  const initialClampAttemptedRef = useRef(false)
  const segmentEndedEmittedRef = useRef(false)
  const lastEmittedStateRef = useRef(null)
  const lastEmittedTimeRef = useRef(null)

  const safeStart = Math.max(0, Math.floor(Number(appliedStart) || 0))
  const safeEnd = Math.max(safeStart, Math.floor(Number(appliedEnd) || safeStart + 300))
  const segmentKey = `${video?.videoId || 'none'}-${safeStart}-${safeEnd}`
  const [readyForKey, setReadyForKey] = useState(null)
  const [fallbackForKey, setFallbackForKey] = useState(null)
  const playerReady = readyForKey === segmentKey
  const apiFallback = fallbackForKey === segmentKey

  // Keep latest callbacks and bounds in refs inside an effect so YT.Player handlers stay current
  const callbacksRef = useRef({
    onTimeUpdate,
    onPlayerStateChange,
    onSegmentEndReached,
  })
  const boundsRef = useRef({ appliedStart: safeStart, appliedEnd: safeEnd })

  useEffect(() => {
    callbacksRef.current = {
      onTimeUpdate,
      onPlayerStateChange,
      onSegmentEndReached,
    }
    boundsRef.current = { appliedStart: safeStart, appliedEnd: safeEnd }
  }, [onTimeUpdate, onPlayerStateChange, onSegmentEndReached, safeStart, safeEnd])

  // Initialize / re-initialize YT.Player ONLY when videoId or segment bounds change
  useEffect(() => {
    if (!video?.videoId) return
    let cancelled = false
    let pollTimer = null

    pendingSeekRef.current = null
    initialClampAttemptedRef.current = false
    segmentEndedEmittedRef.current = false
    lastEmittedStateRef.current = null
    lastEmittedTimeRef.current = null

    const emitStateIfChanged = (nextState) => {
      if (lastEmittedStateRef.current !== nextState) {
        lastEmittedStateRef.current = nextState
        callbacksRef.current.onPlayerStateChange(nextState)
      }
    }

    const emitTimeUpdate = (nextTime) => {
      lastEmittedTimeRef.current = nextTime
      callbacksRef.current.onTimeUpdate(nextTime)
    }

    loadYouTubeIframeAPI()
      .then((YT) => {
        if (cancelled || !hostRef.current) return

        // Clear any previous instance
        if (playerRef.current && typeof playerRef.current.destroy === 'function') {
          try {
            playerRef.current.destroy()
          } catch {
            // Ignore cleanup errors
          }
          playerRef.current = null
        }

        // Create a dedicated mount node inside hostRef so YT can replace it cleanly
        hostRef.current.innerHTML = ''
        const mountEl = document.createElement('div')
        hostRef.current.appendChild(mountEl)

        const player = new YT.Player(mountEl, {
          videoId: video.videoId,
          playerVars: {
            start: safeStart,
            end: safeEnd,
            rel: 0,
            modestbranding: 1,
            playsinline: 1,
            enablejsapi: 1,
            origin: window.location.origin,
          },
          events: {
            onReady: () => {
              if (cancelled) return
              setReadyForKey(segmentKey)
              emitTimeUpdate(safeStart)
              emitStateIfChanged(PLAYER_STATES.CUED)
            },
            onStateChange: (event) => {
              if (cancelled) return
              const nextState = mapYTState(event.data)
              emitStateIfChanged(nextState)

              try {
                const t = Number(event.target.getCurrentTime())
                if (!Number.isFinite(t) || t <= 0) return

                const nowMs = Date.now()
                const pendingEval = evaluatePendingSeekSample(
                  pendingSeekRef.current,
                  t,
                  nowMs
                )
                pendingSeekRef.current = pendingEval.pendingSeek
                if (pendingEval.shouldIgnoreSample) {
                  return
                }

                const { appliedStart: startBound } = boundsRef.current
                if (
                  shouldClampToSegmentStart({
                    isPlaying: nextState === PLAYER_STATES.PLAYING,
                    sampleTime: t,
                    startBound,
                    pendingSeek: pendingSeekRef.current,
                    initialClampAttempted: initialClampAttemptedRef.current,
                  })
                ) {
                  initialClampAttemptedRef.current = true
                  pendingSeekRef.current = {
                    target: startBound,
                    expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS,
                  }
                  event.target.seekTo(startBound, true)
                  emitTimeUpdate(startBound)
                  return
                }

                if (
                  nextState === PLAYER_STATES.PLAYING ||
                  lastEmittedTimeRef.current === null ||
                  Math.abs(t - lastEmittedTimeRef.current) >= 0.2
                ) {
                  emitTimeUpdate(t)
                }
              } catch {
                // Ignore transient YT API read issues
              }
            },
            onError: () => {
              if (cancelled) return
              setFallbackForKey(segmentKey)
            },
          },
        })

        playerRef.current = player

        pollTimer = setInterval(() => {
          if (cancelled || !playerRef.current) return
          if (typeof playerRef.current.getCurrentTime !== 'function') return

          try {
            const stateCode =
              typeof playerRef.current.getPlayerState === 'function'
                ? playerRef.current.getPlayerState()
                : -1
            const mappedState = mapYTState(stateCode)
            if (mappedState !== PLAYER_STATES.UNSTARTED) {
              emitStateIfChanged(mappedState)
            }

            const time = Number(playerRef.current.getCurrentTime())
            if (!Number.isFinite(time) || time <= 0) return

            const nowMs = Date.now()
            const pendingEval = evaluatePendingSeekSample(
              pendingSeekRef.current,
              time,
              nowMs
            )
            pendingSeekRef.current = pendingEval.pendingSeek
            if (pendingEval.shouldIgnoreSample) {
              return
            }

            const { appliedEnd: endBound, appliedStart: startBound } = boundsRef.current
            const isPlayingNow = mappedState === PLAYER_STATES.PLAYING

            if (
              shouldTriggerSegmentEnd({
                isPlaying: isPlayingNow,
                sampleTime: time,
                endBound,
                pendingSeek: pendingSeekRef.current,
                segmentEndedEmitted: segmentEndedEmittedRef.current,
              })
            ) {
              segmentEndedEmittedRef.current = true
              pendingSeekRef.current = {
                target: endBound,
                expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS,
              }
              playerRef.current.pauseVideo()
              playerRef.current.seekTo(endBound, true)
              emitTimeUpdate(endBound)
              emitStateIfChanged(PLAYER_STATES.ENDED)
              callbacksRef.current.onSegmentEndReached()
              return
            }

            if (
              shouldClampToSegmentStart({
                isPlaying: isPlayingNow,
                sampleTime: time,
                startBound,
                pendingSeek: pendingSeekRef.current,
                initialClampAttempted: initialClampAttemptedRef.current,
              })
            ) {
              initialClampAttemptedRef.current = true
              pendingSeekRef.current = {
                target: startBound,
                expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS,
              }
              playerRef.current.seekTo(startBound, true)
              emitTimeUpdate(startBound)
              return
            }

            if (
              isPlayingNow ||
              lastEmittedTimeRef.current === null ||
              Math.abs(time - lastEmittedTimeRef.current) >= 0.2
            ) {
              emitTimeUpdate(time)
            }
          } catch {
            // Ignore transient read errors during teardown
          }
        }, 250)
      })
      .catch(() => {
        if (!cancelled) {
          setFallbackForKey(segmentKey)
        }
      })

    return () => {
      cancelled = true
      if (pollTimer) clearInterval(pollTimer)
      if (playerRef.current && typeof playerRef.current.destroy === 'function') {
        try {
          playerRef.current.destroy()
        } catch {
          // Ignore teardown errors
        }
        playerRef.current = null
      }
    }
  }, [video?.videoId, safeStart, safeEnd, segmentKey])

  // Respond to external seek requests (timeline click, event marker click, replay)
  useEffect(() => {
    if (!seekRequest || !playerRef.current) return
    const { time, autoPlay } = seekRequest
    segmentEndedEmittedRef.current = false
    if (time >= boundsRef.current.appliedStart - 1) {
      initialClampAttemptedRef.current = true
    }
    pendingSeekRef.current = {
      target: time,
      expiresAt: Date.now() + SEEK_SETTLE_TIMEOUT_MS,
    }
    if (typeof playerRef.current.seekTo === 'function') {
      try {
        playerRef.current.seekTo(time, true)
        if (autoPlay && typeof playerRef.current.playVideo === 'function') {
          playerRef.current.playVideo()
        }
      } catch {
        // Ignore if player isn't ready yet
      }
    }
  }, [seekRequest])

  const handleTogglePlayPause = () => {
    const player = playerRef.current
    if (!player || typeof player.getPlayerState !== 'function') return

    if (segmentEnded) {
      onReplaySegment()
      return
    }

    if (playerState === PLAYER_STATES.PLAYING) {
      player.pauseVideo()
    } else {
      player.playVideo()
    }
  }

  const embedFallbackSrc = video?.videoId
    ? `https://www.youtube.com/embed/${video.videoId}?start=${safeStart}&end=${safeEnd}&rel=0&modestbranding=1`
    : null
  const directWatchUrl = video?.watchUrl
    ? `${video.watchUrl}${video.watchUrl.includes('?') ? '&' : '?'}t=${Math.floor(currentTime || safeStart)}s`
    : null
  const isCustomRange =
    safeStart !== video.defaultStartSeconds || safeEnd !== video.defaultEndSeconds

  const statusLabel = segmentEnded
    ? 'Finished'
    : playerState === PLAYER_STATES.PLAYING
      ? 'Playing'
      : playerState === PLAYER_STATES.BUFFERING
        ? 'Buffering'
        : playerState === PLAYER_STATES.PAUSED
          ? 'Paused'
          : playerReady
            ? 'Ready'
            : 'Loading'

  return (
    <section className="video-card" aria-label="Match broadcast video player">
      <div className="video-card__header">
        <div className="video-card__title-wrap">
          <div className="video-card__eyebrow">
            <span
              className={`video-card__signal-dot ${
                playerState === PLAYER_STATES.PLAYING ? 'is-live' : ''
              }`}
            />
            <span>Match Stream · {statusLabel}</span>
          </div>
          <h3 className="video-card__title">
            {formatSecondsToHMS(appliedStart)} – {formatSecondsToHMS(appliedEnd)}
            <span className="video-card__duration">
              ({formatDuration(appliedEnd - appliedStart)})
            </span>
          </h3>
        </div>

        <div className="video-card__actions">
          {!apiFallback && (
            <button
              type="button"
              className="video-action-btn video-action-btn--play"
              onClick={handleTogglePlayPause}
              disabled={!playerReady}
              title={segmentEnded ? 'Replay segment from start' : 'Play or pause segment'}
            >
              {!playerReady ? (
                <Loader2 size={14} className="spin-icon" />
              ) : segmentEnded ? (
                <RotateCcw size={14} />
              ) : playerState === PLAYER_STATES.PLAYING ? (
                <Pause size={14} />
              ) : (
                <Play size={14} />
              )}
              <span>
                {segmentEnded
                  ? 'Replay'
                  : playerState === PLAYER_STATES.PLAYING
                    ? 'Pause'
                    : 'Play'}
              </span>
            </button>
          )}

          {hasStoryContext && (
            <button
              type="button"
              className={`story-trigger-btn ${notificationVisible ? 'is-active' : ''}`}
              onClick={onToggleStoryContext}
            >
              <Sparkles size={15} />
              <span>{notificationVisible ? 'Hide Story Context' : 'Show Story Context'}</span>
            </button>
          )}

          {isCustomRange && (
            <button
              type="button"
              className="video-action-btn"
              onClick={onResetSegment}
              title="Reset to full 4:53:16 – 4:57:54 segment"
            >
              <RotateCcw size={14} />
              <span>Full Segment</span>
            </button>
          )}

          {directWatchUrl && (
            <a
              href={directWatchUrl}
              target="_blank"
              rel="noreferrer"
              className="video-action-btn"
            >
              <ExternalLink size={14} />
              <span>YouTube</span>
            </a>
          )}
        </div>
      </div>

      <div className="video-card__frame-wrap">
        {!video?.videoId ? (
          <div className="video-card__empty">
            No broadcast video is available for this match yet.
          </div>
        ) : apiFallback ? (
          <iframe
            key={`fallback-${segmentKey}`}
            className="video-card__iframe"
            src={embedFallbackSrc}
            title="Match broadcast video player"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
            allowFullScreen
          />
        ) : (
          <div ref={hostRef} key={segmentKey} className="video-card__yt-host" />
        )}
      </div>

      <div className="video-card__footer">
        <div className="video-card__note">
          <span>Playback time: {formatSecondsToHMS(currentTime)}</span>
        </div>
        <div className="video-card__bounds">
          <Play size={12} />
          <span>
            {formatSecondsToHMS(appliedStart)} – {formatSecondsToHMS(appliedEnd)}
          </span>
        </div>
      </div>
    </section>
  )
}

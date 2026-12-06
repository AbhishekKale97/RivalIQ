import { useEffect, useRef } from 'react'
import { loadYouTubeAPI, PLAYER_STATES } from '../utils/youtube'

export default function YouTubePlayer({
  videoId,
  startSeconds = 0,
  seekRequest,
  onTimeUpdate,
  onDurationChange,
  onPlayStateChange,
}) {
  const hostRef = useRef(null)
  const playerRef = useRef(null)
  const callbacksRef = useRef({ onTimeUpdate, onDurationChange, onPlayStateChange })

  useEffect(() => {
    callbacksRef.current = { onTimeUpdate, onDurationChange, onPlayStateChange }
  }, [onTimeUpdate, onDurationChange, onPlayStateChange])

  useEffect(() => {
    if (!videoId) return undefined
    let cancelled = false
    let poll = null

    loadYouTubeAPI()
      .then((YT) => {
        if (cancelled || !hostRef.current) return
        if (playerRef.current && typeof playerRef.current.destroy === 'function') {
          try {
            playerRef.current.destroy()
          } catch {
            // Ignore cleanup issues
          }
        }
        hostRef.current.innerHTML = ''
        const mount = document.createElement('div')
        hostRef.current.appendChild(mount)

        const player = new YT.Player(mount, {
          videoId,
          playerVars: {
            start: startSeconds > 0 ? Math.floor(startSeconds) : undefined,
            rel: 0,
            modestbranding: 1,
            playsinline: 1,
            enablejsapi: 1,
            origin: window.location.origin,
          },
          events: {
            onReady: (e) => {
              if (cancelled) return
              const dur = Number(e.target.getDuration?.()) || 0
              if (dur > 0) callbacksRef.current.onDurationChange?.(dur)
            },
            onStateChange: (e) => {
              if (cancelled) return
              const isPlaying = e.data === PLAYER_STATES.PLAYING
              callbacksRef.current.onPlayStateChange?.(isPlaying)
              const t = Number(e.target.getCurrentTime?.())
              if (Number.isFinite(t)) {
                callbacksRef.current.onTimeUpdate?.(t)
              }
              const dur = Number(e.target.getDuration?.()) || 0
              if (dur > 0) callbacksRef.current.onDurationChange?.(dur)
            },
          },
        })
        playerRef.current = player

        poll = setInterval(() => {
          if (cancelled || !playerRef.current) return
          try {
            const pState = playerRef.current.getPlayerState?.()
            const t = Number(playerRef.current.getCurrentTime?.())
            if (Number.isFinite(t)) {
              callbacksRef.current.onTimeUpdate?.(t)
            }
            if (pState !== undefined) {
              callbacksRef.current.onPlayStateChange?.(pState === PLAYER_STATES.PLAYING)
            }
            const dur = Number(playerRef.current.getDuration?.()) || 0
            if (dur > 0) callbacksRef.current.onDurationChange?.(dur)
          } catch {
            // Ignore transient YT API errors
          }
        }, 300)
      })
      .catch(() => {
        // Fallback handled gracefully by direct link / iframe if YT script blocked
      })

    return () => {
      cancelled = true
      if (poll) clearInterval(poll)
      if (playerRef.current && typeof playerRef.current.destroy === 'function') {
        try {
          playerRef.current.destroy()
        } catch {
          // Ignore destroy failure
        }
        playerRef.current = null
      }
    }
  }, [videoId, startSeconds])

  useEffect(() => {
    if (!seekRequest || !playerRef.current) return
    try {
      playerRef.current.seekTo?.(seekRequest.seconds, true)
    } catch {
      // Ignore if not ready
    }
  }, [seekRequest])

  return (
    <div className="video-shell">
      <div className="video-frame" ref={hostRef} aria-label="Match video player" />
    </div>
  )
}

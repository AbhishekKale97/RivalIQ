/**
 * Singleton loader for the YouTube IFrame Player API.
 * Resolves with window.YT once ready, or rejects on timeout/script load error.
 */

let apiPromise = null

export function loadYouTubeIframeAPI(timeoutMs = 10000) {
  if (typeof window === 'undefined') {
    return Promise.reject(new Error('Window unavailable'))
  }

  if (window.YT && typeof window.YT.Player === 'function') {
    return Promise.resolve(window.YT)
  }

  if (apiPromise) {
    return apiPromise
  }

  apiPromise = new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error('YouTube IFrame API load timed out'))
    }, timeoutMs)

    const previousReady = window.onYouTubeIframeAPIReady
    window.onYouTubeIframeAPIReady = () => {
      clearTimeout(timer)
      if (typeof previousReady === 'function') {
        try {
          previousReady()
        } catch {
          // Ignore errors from any prior hook
        }
      }
      resolve(window.YT)
    }

    const existingScript = document.querySelector(
      'script[src="https://www.youtube.com/iframe_api"]'
    )

    if (!existingScript) {
      const script = document.createElement('script')
      script.src = 'https://www.youtube.com/iframe_api'
      script.async = true
      script.onerror = () => {
        clearTimeout(timer)
        apiPromise = null
        reject(new Error('Failed to load YouTube IFrame API script'))
      }
      document.head.appendChild(script)
    }
  })

  return apiPromise
}

export const PLAYER_STATES = {
  UNSTARTED: 'unstarted',
  ENDED: 'ended',
  PLAYING: 'playing',
  PAUSED: 'paused',
  BUFFERING: 'buffering',
  CUED: 'cued',
}

export function mapYTState(ytCode) {
  switch (ytCode) {
    case 0:
      return PLAYER_STATES.ENDED
    case 1:
      return PLAYER_STATES.PLAYING
    case 2:
      return PLAYER_STATES.PAUSED
    case 3:
      return PLAYER_STATES.BUFFERING
    case 5:
      return PLAYER_STATES.CUED
    default:
      return PLAYER_STATES.UNSTARTED
  }
}

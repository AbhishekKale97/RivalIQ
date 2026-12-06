/**
 * Formats an integer number of seconds into H:MM:SS (or M:SS when < 1 hour).
 * Example: 17596 -> "4:53:16"
 */
export function formatSecondsToHMS(totalSeconds) {
  const safe = Math.max(0, Math.floor(Number(totalSeconds) || 0))
  const hours = Math.floor(safe / 3600)
  const minutes = Math.floor((safe % 3600) / 60)
  const seconds = safe % 60

  const mm = String(minutes).padStart(2, '0')
  const ss = String(seconds).padStart(2, '0')

  if (hours > 0) {
    return `${hours}:${mm}:${ss}`
  }
  return `${minutes}:${ss}`
}

/**
 * Formats a short duration in seconds into "Xm Ys".
 */
export function formatDuration(seconds) {
  const safe = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(safe / 60)
  const secs = safe % 60
  if (mins === 0) return `${secs}s`
  return `${mins}m ${String(secs).padStart(2, '0')}s`
}

/**
 * Clamps a numeric value between min and max.
 */
export function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max)
}

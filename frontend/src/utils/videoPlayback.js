/**
 * Pure playback synchronization guards for the YouTube IFrame Player wrapper.
 *
 * Prevents repeated seekTo() calls when YouTube briefly reports ~0:00–0:01
 * during initial buffering/seeking to a non-zero segment start, while still
 * allowing explicit user timeline seeks and segment-end detection.
 */

export const SEEK_SETTLE_TIMEOUT_MS = 5000
export const SEEK_SETTLE_TOLERANCE_SECONDS = 3

/**
 * Updates pending seek state when a new playback time sample arrives.
 * Returns { pendingSeek, shouldIgnoreSample }.
 */
export function evaluatePendingSeekSample(pendingSeek, sampleTime, nowMs) {
  if (!pendingSeek) {
    return { pendingSeek: null, shouldIgnoreSample: false }
  }

  if (
    Number.isFinite(sampleTime) &&
    Math.abs(sampleTime - pendingSeek.target) <= SEEK_SETTLE_TOLERANCE_SECONDS
  ) {
    return { pendingSeek: null, shouldIgnoreSample: false }
  }

  if (nowMs < pendingSeek.expiresAt) {
    return { pendingSeek, shouldIgnoreSample: true }
  }

  return { pendingSeek: null, shouldIgnoreSample: false }
}

/**
 * Decides whether the player should issue a single guarded initial start-segment seek.
 * Guarantees seekTo(startBound) cannot run repeatedly inside the 250ms polling loop.
 */
export function shouldClampToSegmentStart({
  isPlaying,
  sampleTime,
  startBound,
  pendingSeek,
  initialClampAttempted,
}) {
  if (!isPlaying || initialClampAttempted || pendingSeek) {
    return false
  }
  if (!Number.isFinite(sampleTime) || !Number.isFinite(startBound)) {
    return false
  }
  return startBound > 1 && sampleTime < startBound - 2
}

/**
 * Decides whether playback has reached or passed the configured segment end.
 */
export function shouldTriggerSegmentEnd({
  isPlaying,
  sampleTime,
  endBound,
  pendingSeek,
  segmentEndedEmitted,
}) {
  if (!isPlaying || segmentEndedEmitted || pendingSeek) {
    return false
  }
  if (!Number.isFinite(sampleTime) || !Number.isFinite(endBound)) {
    return false
  }
  return sampleTime >= endBound - 0.15
}

import test from 'node:test'
import assert from 'node:assert/strict'
import {
  SEEK_SETTLE_TIMEOUT_MS,
  evaluatePendingSeekSample,
  shouldClampToSegmentStart,
  shouldTriggerSegmentEnd,
} from '../src/utils/videoPlayback.js'

test('guarded initial segment clamp issues at most one seekTo and never loops at ~0:01', () => {
  const startBound = 1123 // 18:43 (RNTX vs Vasista Miramar Pecado)
  const endBound = 1330 // 22:10
  let pendingSeek = null
  let initialClampAttempted = false
  let segmentEndedEmitted = false
  let seekCount = 0
  const reportedTimes = []

  // Simulate 160 polling ticks (40 seconds at 250ms per tick)
  for (let tick = 0; tick < 160; tick += 1) {
    const nowMs = tick * 250
    // Simulate YouTube reporting ~0:01 (0.4s..1.2s) for the first 1.5s while buffering/seeking to 1123s
    let sampleTime
    if (tick < 6) {
      sampleTime = 0.2 * (tick + 1)
    } else {
      sampleTime = startBound + (tick - 6) * 0.25
    }

    const pendingEval = evaluatePendingSeekSample(pendingSeek, sampleTime, nowMs)
    pendingSeek = pendingEval.pendingSeek
    if (pendingEval.shouldIgnoreSample) {
      continue
    }

    if (
      shouldClampToSegmentStart({
        isPlaying: true,
        sampleTime,
        startBound,
        pendingSeek,
        initialClampAttempted,
      })
    ) {
      initialClampAttempted = true
      pendingSeek = { target: startBound, expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS }
      seekCount += 1
      reportedTimes.push(startBound)
      continue
    }

    assert.equal(
      shouldTriggerSegmentEnd({
        isPlaying: true,
        sampleTime,
        endBound,
        pendingSeek,
        segmentEndedEmitted,
      }),
      false
    )

    reportedTimes.push(sampleTime)
  }

  // seekTo was called at most once (not repeatedly every 250ms)
  assert.equal(seekCount, 1)
  // Video played continuously past 35 seconds into the segment without restarting to 0:01
  assert.ok(reportedTimes.length > 120)
  assert.equal(reportedTimes[0], startBound)
  const lastReported = reportedTimes[reportedTimes.length - 1]
  assert.ok(lastReported >= startBound + 35, `Expected continuous playback >= 35s, got ${lastReported}`)
  for (let i = 1; i < reportedTimes.length; i += 1) {
    assert.ok(reportedTimes[i] >= reportedTimes[i - 1], 'Playback time must progress monotonically')
  }
})

test('even if YouTube stays near 0:01 past settle timeout, clamp never re-triggers in an endless loop', () => {
  const startBound = 17596
  let pendingSeek = null
  let initialClampAttempted = false
  let seekCount = 0

  for (let tick = 0; tick < 60; tick += 1) {
    const nowMs = tick * 250
    const sampleTime = 1.0 // Stuck at 0:01

    const pendingEval = evaluatePendingSeekSample(pendingSeek, sampleTime, nowMs)
    pendingSeek = pendingEval.pendingSeek
    if (pendingEval.shouldIgnoreSample) {
      continue
    }

    if (
      shouldClampToSegmentStart({
        isPlaying: true,
        sampleTime,
        startBound,
        pendingSeek,
        initialClampAttempted,
      })
    ) {
      initialClampAttempted = true
      pendingSeek = { target: startBound, expiresAt: nowMs + SEEK_SETTLE_TIMEOUT_MS }
      seekCount += 1
    }
  }

  assert.equal(seekCount, 1)
})

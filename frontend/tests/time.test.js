import { describe, expect, it } from 'vitest'
import { relativeTime } from '../src/lib/time'

const NOW = new Date('2026-07-03T12:00:00Z').getTime()

/** ISO timestamp `seconds` before NOW. */
function secondsAgo(seconds) {
  return new Date(NOW - seconds * 1000).toISOString()
}

describe('relativeTime', () => {
  it('returns an em dash for null/undefined input', () => {
    expect(relativeTime(null, NOW)).toBe('—')
    expect(relativeTime(undefined, NOW)).toBe('—')
  })

  it('returns "just now" for timestamps less than 5 seconds old', () => {
    expect(relativeTime(secondsAgo(0), NOW)).toBe('just now')
    expect(relativeTime(secondsAgo(4), NOW)).toBe('just now')
  })

  it('formats seconds below one minute', () => {
    expect(relativeTime(secondsAgo(5), NOW)).toBe('5s ago')
    expect(relativeTime(secondsAgo(59), NOW)).toBe('59s ago')
  })

  it('formats minutes below one hour', () => {
    expect(relativeTime(secondsAgo(60), NOW)).toBe('1m ago')
    expect(relativeTime(secondsAgo(59 * 60), NOW)).toBe('59m ago')
  })

  it('formats hours below one day', () => {
    expect(relativeTime(secondsAgo(60 * 60), NOW)).toBe('1h ago')
    expect(relativeTime(secondsAgo(23 * 60 * 60), NOW)).toBe('23h ago')
  })

  it('formats days beyond 24 hours', () => {
    expect(relativeTime(secondsAgo(24 * 60 * 60), NOW)).toBe('1d ago')
    expect(relativeTime(secondsAgo(3 * 24 * 60 * 60), NOW)).toBe('3d ago')
  })

  it('never goes negative for future timestamps (clock skew)', () => {
    expect(relativeTime(secondsAgo(-30), NOW)).toBe('just now')
  })
})

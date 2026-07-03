import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MonitorTable from '../src/components/MonitorTable.vue'

/** Fixture monitor with sensible defaults; override per test. */
function makeMonitor(overrides = {}) {
  return {
    id: 1,
    url: 'https://example.com',
    name: 'Example',
    status: 'up',
    last_status_code: 200,
    last_response_time_ms: 132.5,
    last_checked_at: '2026-07-03T10:15:00Z',
    last_error: null,
    uptime_24h: 99.6,
    recent_checks: [],
    ...overrides,
  }
}

function okCheck(overrides = {}) {
  return {
    ok: true,
    status_code: 200,
    response_time_ms: 132.5,
    error: null,
    checked_at: '2026-07-03T10:15:00Z',
    ...overrides,
  }
}

function failedCheck(overrides = {}) {
  return {
    ok: false,
    status_code: null,
    response_time_ms: null,
    error: 'Connection timed out',
    checked_at: '2026-07-03T10:16:00Z',
    ...overrides,
  }
}

function mountTable(monitors) {
  return mount(MonitorTable, { props: { monitors, loading: false } })
}

describe('MonitorTable uptime and recent checks', () => {
  it('shows the 24h uptime with one decimal in a chip', () => {
    const wrapper = mountTable([makeMonitor({ uptime_24h: 99.6 })])

    expect(wrapper.find('.uptime-chip').text()).toBe('99.6%')
  })

  it('shows an em dash when uptime_24h is null (no checks yet)', () => {
    const wrapper = mountTable([
      makeMonitor({ uptime_24h: null, status: 'pending' }),
    ])

    expect(wrapper.find('.uptime-chip').text()).toBe('—')
    expect(wrapper.find('.tick-bar').exists()).toBe(false)
  })

  it('renders one tick per recent check, colored by outcome, oldest first', () => {
    const wrapper = mountTable([
      makeMonitor({
        recent_checks: [okCheck(), failedCheck(), okCheck()],
      }),
    ])

    const ticks = wrapper.findAll('.tick')
    expect(ticks).toHaveLength(3)
    expect(ticks[0].classes()).toContain('ok')
    expect(ticks[1].classes()).toContain('fail')
    expect(ticks[2].classes()).toContain('ok')
  })

  it('puts status code, response time and check time in the tick tooltip', () => {
    const wrapper = mountTable([makeMonitor({ recent_checks: [okCheck()] })])

    const title = wrapper.find('.tick').attributes('title')
    expect(title).toContain('200')
    expect(title).toContain('132.5 ms')
    // Locale-formatted time varies by environment — just require the parts.
    expect(title.split(' · ')).toHaveLength(3)
  })

  it('falls back to the error message in the tooltip for a failed check', () => {
    const wrapper = mountTable([
      makeMonitor({ status: 'down', recent_checks: [failedCheck()] }),
    ])

    const title = wrapper.find('.tick').attributes('title')
    expect(title).toContain('Connection timed out')
    expect(title).toContain('—')
  })

  it('tolerates monitors without the new fields (backward compatibility)', () => {
    const monitor = makeMonitor()
    delete monitor.uptime_24h
    delete monitor.recent_checks

    const wrapper = mountTable([monitor])

    expect(wrapper.find('.uptime-chip').text()).toBe('—')
    expect(wrapper.find('.tick-bar').exists()).toBe(false)
  })
})

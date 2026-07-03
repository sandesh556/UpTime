import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { deleteMonitor, getMonitors } from '../src/api'
import App from '../src/App.vue'
import AddMonitorForm from '../src/components/AddMonitorForm.vue'
import MonitorTable from '../src/components/MonitorTable.vue'

vi.mock('../src/api', () => ({
  getMonitors: vi.fn(),
  deleteMonitor: vi.fn(),
  createMonitor: vi.fn(),
}))

/**
 * Controllable stand-in for the browser EventSource, which jsdom does not
 * implement. Tests drive the SSE lifecycle by calling open()/error()/emit().
 */
class FakeEventSource {
  static instances = []

  constructor(url) {
    this.url = url
    this.listeners = {}
    this.onopen = null
    this.onerror = null
    this.close = vi.fn()
    FakeEventSource.instances.push(this)
  }

  addEventListener(type, handler) {
    this.listeners[type] = handler
  }

  emit(type) {
    this.listeners[type]?.()
  }

  open() {
    this.onopen?.()
  }

  error() {
    this.onerror?.()
  }
}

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

/** Mount App and wait for the initial refresh to settle. */
async function mountApp() {
  const wrapper = mount(App)
  await flushPromises()
  return wrapper
}

function lastEventSource() {
  return FakeEventSource.instances.at(-1)
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  FakeEventSource.instances = []
  globalThis.EventSource = FakeEventSource
  getMonitors.mockResolvedValue([])
})

afterEach(() => {
  vi.useRealTimers()
  delete globalThis.EventSource
})

describe('App data loading', () => {
  it('fetches monitors on mount and passes them to the table', async () => {
    const rows = [makeMonitor(), makeMonitor({ id: 2, status: 'down' })]
    getMonitors.mockResolvedValue(rows)

    const wrapper = mount(App)
    // The table shows its loading state until the first fetch resolves.
    expect(wrapper.findComponent(MonitorTable).props('loading')).toBe(true)
    await flushPromises()

    expect(getMonitors).toHaveBeenCalledTimes(1)
    const table = wrapper.findComponent(MonitorTable)
    expect(table.props('monitors')).toEqual(rows)
    expect(table.props('loading')).toBe(false)
    expect(wrapper.find('.refreshed').text()).toContain('Last refreshed')
  })

  it('shows summary chips per status and hides zero counts', async () => {
    getMonitors.mockResolvedValue([
      makeMonitor({ id: 1, status: 'up' }),
      makeMonitor({ id: 2, status: 'up' }),
      makeMonitor({ id: 3, status: 'down' }),
    ])

    const wrapper = await mountApp()

    const chips = wrapper.findAll('.chip')
    expect(chips.map((chip) => chip.text())).toEqual(['2 up', '1 down'])
    expect(wrapper.find('.chip.pending').exists()).toBe(false)
  })

  it('renders no summary at all while there are no monitors', async () => {
    const wrapper = await mountApp()

    expect(wrapper.find('.summary').exists()).toBe(false)
  })

  it('shows the error banner on fetch failure and clears it on recovery', async () => {
    getMonitors.mockRejectedValueOnce(new Error('API is down'))

    const wrapper = await mountApp()

    const banner = wrapper.find('.error-banner')
    expect(banner.exists()).toBe(true)
    expect(banner.text()).toBe('API is down')

    // The next poll succeeds (beforeEach default) and clears the banner.
    await vi.advanceTimersByTimeAsync(5000)
    await flushPromises()
    expect(wrapper.find('.error-banner').exists()).toBe(false)
  })

  it('falls back to a generic message when the fetch error has none', async () => {
    getMonitors.mockRejectedValueOnce(new Error(''))

    const wrapper = await mountApp()

    expect(wrapper.find('.error-banner').text()).toBe(
      'Could not reach the API.'
    )
  })
})

describe('App live updates over SSE', () => {
  it('connects to /api/events and flips the indicator on open and error', async () => {
    const wrapper = await mountApp()

    const source = lastEventSource()
    expect(source.url).toBe('/api/events')
    expect(wrapper.find('.live-indicator').text()).toBe('polling')

    source.open()
    await flushPromises()
    expect(wrapper.find('.live-indicator').text()).toBe('live')
    expect(wrapper.find('.live-indicator').classes()).toContain('live')

    source.error()
    await flushPromises()
    expect(wrapper.find('.live-indicator').text()).toBe('polling')
    expect(wrapper.find('.live-indicator').classes()).not.toContain('live')
  })

  it('coalesces a burst of refresh events into a single debounced fetch', async () => {
    await mountApp()
    expect(getMonitors).toHaveBeenCalledTimes(1)

    const source = lastEventSource()
    source.emit('refresh')
    source.emit('refresh')
    source.emit('refresh')

    // Nothing fires until the 300ms debounce window has fully elapsed.
    await vi.advanceTimersByTimeAsync(299)
    expect(getMonitors).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(1)
    expect(getMonitors).toHaveBeenCalledTimes(2)

    // A later lone event triggers exactly one more fetch.
    source.emit('refresh')
    await vi.advanceTimersByTimeAsync(300)
    expect(getMonitors).toHaveBeenCalledTimes(3)
  })

  it('polls every 5s by default and relaxes to 30s while SSE is live', async () => {
    await mountApp()
    expect(getMonitors).toHaveBeenCalledTimes(1)

    // Fallback cadence before the stream opens.
    await vi.advanceTimersByTimeAsync(5000)
    expect(getMonitors).toHaveBeenCalledTimes(2)

    const source = lastEventSource()
    source.open()

    // Live cadence: nothing at the old 5s mark, one fetch at 30s.
    await vi.advanceTimersByTimeAsync(5000)
    expect(getMonitors).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(25000)
    expect(getMonitors).toHaveBeenCalledTimes(3)

    // A stream error drops back to the fast fallback cadence.
    source.error()
    await vi.advanceTimersByTimeAsync(5000)
    expect(getMonitors).toHaveBeenCalledTimes(4)
  })

  it('skips SSE entirely when EventSource is unavailable', async () => {
    delete globalThis.EventSource

    const wrapper = await mountApp()

    expect(FakeEventSource.instances).toHaveLength(0)
    expect(wrapper.find('.live-indicator').text()).toBe('polling')

    // Polling still keeps the dashboard fresh.
    await vi.advanceTimersByTimeAsync(5000)
    expect(getMonitors).toHaveBeenCalledTimes(2)
  })
})

describe('App child component events', () => {
  it('deletes a monitor and refreshes the list', async () => {
    getMonitors
      .mockResolvedValueOnce([makeMonitor()])
      .mockResolvedValueOnce([])
    deleteMonitor.mockResolvedValue(null)

    const wrapper = await mountApp()

    wrapper.findComponent(MonitorTable).vm.$emit('delete', 1)
    await flushPromises()

    expect(deleteMonitor).toHaveBeenCalledWith(1)
    expect(getMonitors).toHaveBeenCalledTimes(2)
    expect(wrapper.findComponent(MonitorTable).props('monitors')).toEqual([])
  })

  it('surfaces a delete failure in the error banner', async () => {
    deleteMonitor.mockRejectedValue(new Error('Monitor not found'))

    const wrapper = await mountApp()

    wrapper.findComponent(MonitorTable).vm.$emit('delete', 99)
    await flushPromises()

    expect(wrapper.find('.error-banner').text()).toBe('Monitor not found')
    // The failed delete must not trigger a refresh.
    expect(getMonitors).toHaveBeenCalledTimes(1)
  })

  it('falls back to a generic message when the delete error has none', async () => {
    deleteMonitor.mockRejectedValue(new Error(''))

    const wrapper = await mountApp()

    wrapper.findComponent(MonitorTable).vm.$emit('delete', 1)
    await flushPromises()

    expect(wrapper.find('.error-banner').text()).toBe(
      'Failed to delete monitor.'
    )
  })

  it('refreshes when the add form reports a new monitor', async () => {
    const wrapper = await mountApp()

    wrapper.findComponent(AddMonitorForm).vm.$emit('added')
    await flushPromises()

    expect(getMonitors).toHaveBeenCalledTimes(2)
  })
})

describe('App teardown', () => {
  it('stops polling, drops pending refreshes and closes the stream on unmount', async () => {
    const wrapper = await mountApp()
    const source = lastEventSource()

    // Leave a debounced refresh pending to prove unmount cancels it.
    source.emit('refresh')
    wrapper.unmount()

    expect(source.close).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(30000)
    expect(getMonitors).toHaveBeenCalledTimes(1)
  })
})

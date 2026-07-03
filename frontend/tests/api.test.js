import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMonitor, deleteMonitor, getMonitors } from '../src/api'

/** Build a minimal fetch Response stand-in. */
function fakeResponse({ ok = true, status = 200, json } = {}) {
  return {
    ok,
    status,
    json: json ?? (() => Promise.resolve({})),
  }
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api', () => {
  it('returns parsed JSON on a successful request', async () => {
    const monitors = [{ id: 1, url: 'https://example.com', status: 'up' }]
    fetch.mockResolvedValue(
      fakeResponse({ json: () => Promise.resolve(monitors) })
    )

    await expect(getMonitors()).resolves.toEqual(monitors)
    expect(fetch).toHaveBeenCalledWith('/api/monitors', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('posts the monitor payload when creating', async () => {
    fetch.mockResolvedValue(
      fakeResponse({ status: 201, json: () => Promise.resolve({ id: 2 }) })
    )

    await createMonitor({ url: 'https://example.com', name: '' })

    const [path, options] = fetch.mock.calls[0]
    expect(path).toBe('/api/monitors')
    expect(options.method).toBe('POST')
    expect(JSON.parse(options.body)).toEqual({
      url: 'https://example.com',
      name: null,
    })
  })

  it('includes interval_seconds only when an interval is provided', async () => {
    fetch.mockResolvedValue(
      fakeResponse({ status: 201, json: () => Promise.resolve({ id: 3 }) })
    )

    await createMonitor({
      url: 'https://example.com',
      name: '',
      intervalSeconds: 120,
    })

    const [, options] = fetch.mock.calls[0]
    expect(JSON.parse(options.body)).toEqual({
      url: 'https://example.com',
      name: null,
      interval_seconds: 120,
    })
  })

  it('returns null for a 204 No Content response', async () => {
    fetch.mockResolvedValue(fakeResponse({ status: 204 }))

    await expect(deleteMonitor(7)).resolves.toBeNull()
    expect(fetch).toHaveBeenCalledWith('/api/monitors/7', {
      headers: { 'Content-Type': 'application/json' },
      method: 'DELETE',
    })
  })

  it('surfaces a string "detail" from an error response (409 duplicate)', async () => {
    fetch.mockResolvedValue(
      fakeResponse({
        ok: false,
        status: 409,
        json: () =>
          Promise.resolve({ detail: 'Monitor with this URL already exists' }),
      })
    )

    await expect(createMonitor({ url: 'https://example.com' })).rejects.toThrow(
      'Monitor with this URL already exists'
    )
  })

  it('surfaces detail[0].msg from a FastAPI 422 validation error array', async () => {
    // Regression test: FastAPI 422 puts a LIST in "detail", not a string.
    fetch.mockResolvedValue(
      fakeResponse({
        ok: false,
        status: 422,
        json: () =>
          Promise.resolve({
            detail: [
              { loc: ['body', 'url'], msg: 'URL scheme should be http or https' },
            ],
          }),
      })
    )

    await expect(createMonitor({ url: 'ftp://example.com' })).rejects.toThrow(
      'URL scheme should be http or https'
    )
  })

  it('falls back to a generic message when the error body is not JSON', async () => {
    fetch.mockResolvedValue(
      fakeResponse({
        ok: false,
        status: 502,
        json: () => Promise.reject(new SyntaxError('Unexpected token')),
      })
    )

    await expect(getMonitors()).rejects.toThrow(
      'Request failed with status 502'
    )
  })
})

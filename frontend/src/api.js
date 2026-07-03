const BASE = '/api'

/**
 * Perform a request and parse the JSON response.
 * On a non-2xx response, throw an Error using the API's "detail" message
 * when available.
 */
async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`
    try {
      const body = await response.json()
      if (body && typeof body.detail === 'string') {
        message = body.detail
      } else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
        // FastAPI validation errors (422) put a list of issues in "detail".
        message = body.detail[0].msg
      }
    } catch {
      // Non-JSON error body — keep the generic message.
    }
    throw new Error(message)
  }

  if (response.status === 204) {
    return null
  }
  return response.json()
}

export function getMonitors() {
  return request('/monitors')
}

export function createMonitor({ url, name }) {
  return request('/monitors', {
    method: 'POST',
    body: JSON.stringify({ url, name: name || null }),
  })
}

export function deleteMonitor(id) {
  return request(`/monitors/${id}`, { method: 'DELETE' })
}

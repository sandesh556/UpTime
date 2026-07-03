<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { deleteMonitor, getMonitors } from './api'
import AddMonitorForm from './components/AddMonitorForm.vue'
import MonitorTable from './components/MonitorTable.vue'

// Polling is the safety net: slow while SSE is live, fast when it is not.
const POLL_MS_SSE = 30000
const POLL_MS_FALLBACK = 5000
const REFRESH_DEBOUNCE_MS = 300

const monitors = ref([])
const apiError = ref('')
const lastUpdated = ref(null)
const loading = ref(true)
const sseLive = ref(false)

let pollTimer = null
let debounceTimer = null
let eventSource = null

/** Status counts for the header chips; zero-count statuses are hidden. */
const summary = computed(() => {
  const counts = { up: 0, down: 0, pending: 0 }
  for (const monitor of monitors.value) {
    if (monitor.status in counts) counts[monitor.status] += 1
  }
  return Object.entries(counts)
    .filter(([, count]) => count > 0)
    .map(([status, count]) => ({ status, count }))
})

async function refresh() {
  try {
    monitors.value = await getMonitors()
    apiError.value = ''
    lastUpdated.value = new Date()
  } catch (err) {
    apiError.value = err.message || 'Could not reach the API.'
  } finally {
    loading.value = false
  }
}

async function handleAdded() {
  await refresh()
}

async function handleDelete(id) {
  try {
    await deleteMonitor(id)
    await refresh()
  } catch (err) {
    apiError.value = err.message || 'Failed to delete monitor.'
  }
}

function setPolling(intervalMs) {
  clearInterval(pollTimer)
  pollTimer = setInterval(refresh, intervalMs)
}

/** Coalesce bursts of SSE events into a single refresh. */
function scheduleRefresh() {
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(refresh, REFRESH_DEBOUNCE_MS)
}

/**
 * Live updates over SSE (GET /api/events), with polling as the fallback.
 * Guarded because jsdom (unit tests) does not implement EventSource.
 */
function connectEvents() {
  if (typeof EventSource === 'undefined') return
  eventSource = new EventSource('/api/events')
  eventSource.addEventListener('refresh', scheduleRefresh)
  eventSource.onopen = () => {
    sseLive.value = true
    setPolling(POLL_MS_SSE)
  }
  eventSource.onerror = () => {
    // EventSource reconnects on its own; poll at full speed meanwhile.
    sseLive.value = false
    setPolling(POLL_MS_FALLBACK)
  }
}

onMounted(() => {
  refresh()
  setPolling(POLL_MS_FALLBACK)
  connectEvents()
})

onUnmounted(() => {
  clearInterval(pollTimer)
  clearTimeout(debounceTimer)
  if (eventSource) eventSource.close()
})

function formatTime(date) {
  return date.toLocaleTimeString()
}
</script>

<template>
  <div class="page">
    <header class="header">
      <div>
        <h1 class="title">UpTime</h1>
        <p class="tagline">Simple uptime monitoring for your URLs</p>
      </div>
      <div class="header-meta">
        <div v-if="summary.length" class="summary">
          <span
            v-for="chip in summary"
            :key="chip.status"
            class="chip"
            :class="chip.status"
          >
            {{ chip.count }} {{ chip.status }}
          </span>
        </div>
        <div class="meta-row">
          <span class="live-indicator" :class="{ live: sseLive }">
            <span class="live-dot" />
            {{ sseLive ? 'live' : 'polling' }}
          </span>
          <span v-if="lastUpdated" class="refreshed">
            Last refreshed {{ formatTime(lastUpdated) }}
          </span>
        </div>
      </div>
    </header>

    <div v-if="apiError" class="error-banner" role="alert">
      {{ apiError }}
    </div>

    <AddMonitorForm @added="handleAdded" />

    <MonitorTable :monitors="monitors" :loading="loading" @delete="handleDelete" />

    <footer class="footer">
      Checks run in the background — the dashboard updates live over SSE, with
      polling as a fallback.
    </footer>
  </div>
</template>

<style scoped>
.page {
  max-width: 900px;
  margin: 0 auto;
  padding: 2rem 1.25rem 3rem;
}

.header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
  margin-bottom: 1.5rem;
}

.title {
  margin: 0;
  font-size: 1.75rem;
  color: var(--accent-dark);
  letter-spacing: -0.02em;
}

.tagline {
  margin: 0.15rem 0 0;
  color: var(--text-muted);
  font-size: 0.95rem;
}

.header-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.4rem;
}

.summary {
  display: flex;
  gap: 0.4rem;
  flex-wrap: wrap;
}

/* Styled to match the StatusBadge pills. */
.chip {
  display: inline-flex;
  align-items: center;
  padding: 0.2rem 0.6rem;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.chip.up {
  background: var(--up-bg);
  color: var(--up);
}

.chip.down {
  background: var(--down-bg);
  color: var(--down);
}

.chip.pending {
  background: var(--pending-bg);
  color: var(--pending);
}

.meta-row {
  display: flex;
  align-items: center;
  gap: 0.6rem;
}

.live-indicator {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  color: var(--text-muted);
  font-size: 0.8rem;
}

.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--pending);
}

.live-indicator.live .live-dot {
  background: var(--up);
}

.refreshed {
  color: var(--text-muted);
  font-size: 0.8rem;
}

.error-banner {
  background: var(--down-bg);
  color: var(--down);
  border: 1px solid #fecaca;
  border-radius: 8px;
  padding: 0.65rem 1rem;
  margin-bottom: 1rem;
  font-size: 0.9rem;
}

.footer {
  margin-top: 2rem;
  text-align: center;
  color: var(--text-muted);
  font-size: 0.8rem;
}
</style>

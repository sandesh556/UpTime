<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { deleteMonitor, getMonitors } from './api'
import AddMonitorForm from './components/AddMonitorForm.vue'
import MonitorTable from './components/MonitorTable.vue'

const monitors = ref([])
const apiError = ref('')
const lastUpdated = ref(null)
const loading = ref(true)

let pollTimer = null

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

onMounted(() => {
  refresh()
  pollTimer = setInterval(refresh, 5000)
})

onUnmounted(() => {
  clearInterval(pollTimer)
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
      <span v-if="lastUpdated" class="refreshed">
        Last refreshed {{ formatTime(lastUpdated) }}
      </span>
    </header>

    <div v-if="apiError" class="error-banner" role="alert">
      {{ apiError }}
    </div>

    <AddMonitorForm @added="handleAdded" />

    <MonitorTable :monitors="monitors" :loading="loading" @delete="handleDelete" />

    <footer class="footer">
      Checks run in the background — the dashboard refreshes every 5 seconds.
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

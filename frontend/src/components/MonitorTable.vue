<script setup>
import { relativeTime } from '../lib/time'
import StatusBadge from './StatusBadge.vue'

defineProps({
  monitors: { type: Array, required: true },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['delete'])

function formatResponseTime(ms) {
  return ms == null ? '—' : `${ms} ms`
}

function confirmDelete(monitor) {
  const label = monitor.name || monitor.url
  if (globalThis.confirm(`Delete monitor "${label}"? Its check history will be removed.`)) {
    emit('delete', monitor.id)
  }
}
</script>

<template>
  <div class="table-card">
    <table class="table">
      <thead>
        <tr>
          <th>Status</th>
          <th>Monitor</th>
          <th>HTTP</th>
          <th>Response time</th>
          <th>Last checked</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-if="monitors.length === 0">
          <td class="empty" colspan="6">
            {{ loading ? 'Loading monitors…' : 'No monitors yet — add your first URL above.' }}
          </td>
        </tr>
        <tr v-for="monitor in monitors" :key="monitor.id">
          <td>
            <StatusBadge :status="monitor.status" :error="monitor.last_error" />
          </td>
          <td>
            <div v-if="monitor.name" class="name">{{ monitor.name }}</div>
            <a class="url" :href="monitor.url" target="_blank" rel="noopener noreferrer">
              {{ monitor.url }}
            </a>
          </td>
          <td>{{ monitor.last_status_code ?? '—' }}</td>
          <td>{{ formatResponseTime(monitor.last_response_time_ms) }}</td>
          <td>{{ relativeTime(monitor.last_checked_at) }}</td>
          <td class="actions">
            <button class="delete" type="button" @click="confirmDelete(monitor)">
              Delete
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.table-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow-x: auto;
}

.table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}

th {
  text-align: left;
  padding: 0.7rem 1rem;
  color: var(--text-muted);
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  border-bottom: 1px solid var(--border);
}

td {
  padding: 0.7rem 1rem;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}

tbody tr:last-child td {
  border-bottom: none;
}

.empty {
  text-align: center;
  color: var(--text-muted);
  padding: 2rem 1rem;
}

.name {
  font-weight: 600;
}

.url {
  font-size: 0.8rem;
  color: var(--text-muted);
  word-break: break-all;
}

.actions {
  text-align: right;
}

.delete {
  padding: 0.35rem 0.75rem;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface);
  color: var(--down);
  font-size: 0.8rem;
}

.delete:hover {
  background: var(--down-bg);
  border-color: #fecaca;
}
</style>

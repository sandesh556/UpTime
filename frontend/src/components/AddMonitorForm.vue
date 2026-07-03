<script setup>
import { ref } from 'vue'
import { createMonitor } from '../api'

const emit = defineEmits(['added'])

const url = ref('')
const name = ref('')
const interval = ref('')
const error = ref('')
const submitting = ref(false)

function normalizeUrl(value) {
  const trimmed = value.trim()
  if (trimmed && !/^https?:\/\//i.test(trimmed)) {
    return `https://${trimmed}`
  }
  return trimmed
}

async function submit() {
  const finalUrl = normalizeUrl(url.value)
  if (!finalUrl) return

  const payload = { url: finalUrl, name: name.value.trim() }
  // The interval is optional: include it only when the user filled it in,
  // and always as an integer number of seconds.
  const rawInterval = String(interval.value).trim()
  if (rawInterval !== '') {
    const parsed = Number.parseInt(rawInterval, 10)
    if (Number.isFinite(parsed)) {
      payload.intervalSeconds = parsed
    }
  }

  submitting.value = true
  error.value = ''
  try {
    await createMonitor(payload)
    url.value = ''
    name.value = ''
    interval.value = ''
    emit('added')
  } catch (err) {
    error.value = err.message || 'Failed to add monitor.'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <form class="add-form" @submit.prevent="submit">
    <div class="fields">
      <input
        v-model="url"
        class="input url-input"
        type="text"
        placeholder="example.com or https://example.com"
        aria-label="URL to monitor"
        required
      />
      <input
        v-model="name"
        class="input name-input"
        type="text"
        placeholder="Name (optional)"
        aria-label="Monitor name"
      />
      <label class="interval-field">
        <span class="interval-label">Interval (s)</span>
        <input
          v-model="interval"
          class="input interval-input"
          type="number"
          min="10"
          max="3600"
          step="1"
          placeholder="60"
          aria-label="Check interval in seconds"
        />
      </label>
      <button class="submit" type="submit" :disabled="submitting">
        {{ submitting ? 'Adding…' : 'Add monitor' }}
      </button>
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
  </form>
</template>

<style scoped>
.add-form {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 1rem;
  margin-bottom: 1.25rem;
}

.fields {
  display: flex;
  gap: 0.6rem;
  flex-wrap: wrap;
}

.input {
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 0.95rem;
}

.input:focus {
  outline: 2px solid var(--accent);
  outline-offset: -1px;
  border-color: var(--accent);
}

.url-input {
  flex: 2 1 240px;
}

.name-input {
  flex: 1 1 160px;
}

.interval-field {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
}

.interval-label {
  color: var(--text-muted);
  font-size: 0.85rem;
  white-space: nowrap;
}

.interval-input {
  width: 5.5rem;
}

.submit {
  padding: 0.55rem 1.1rem;
  border: none;
  border-radius: 8px;
  background: var(--accent);
  color: #fff;
  font-weight: 600;
}

.submit:hover:not(:disabled) {
  background: var(--accent-dark);
}

.submit:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.form-error {
  margin: 0.6rem 0 0;
  color: var(--down);
  font-size: 0.85rem;
}
</style>

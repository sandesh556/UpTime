<script setup>
import { ref } from 'vue'
import { createMonitor } from '../api'

const emit = defineEmits(['added'])

const url = ref('')
const name = ref('')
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

  submitting.value = true
  error.value = ''
  try {
    await createMonitor({ url: finalUrl, name: name.value.trim() })
    url.value = ''
    name.value = ''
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

<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: { type: String, required: true },
  error: { type: String, default: null },
})

const tooltip = computed(() =>
  props.status === 'down' && props.error ? props.error : undefined
)
</script>

<template>
  <span class="badge" :class="status" :title="tooltip">
    <span v-if="status !== 'pending'" class="dot" />
    {{ status.toUpperCase() }}
  </span>
</template>

<style scoped>
.badge {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.2rem 0.6rem;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.badge.up {
  background: var(--up-bg);
  color: var(--up);
}

.badge.down {
  background: var(--down-bg);
  color: var(--down);
}

.badge.pending {
  background: var(--pending-bg);
  color: var(--pending);
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse 2s ease-in-out infinite;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}
</style>

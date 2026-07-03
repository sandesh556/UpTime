// k6 load-test suite for the UpTime dashboard, exercising the real user
// paths through the nginx proxy. Seed monitors first with ./seed.sh.
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:3000';

export const options = {
  scenarios: {
    // Many browser sessions polling the dashboard list.
    dashboard_poll: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '10s', target: 50 },
        { duration: '40s', target: 50 },
        { duration: '10s', target: 0 },
      ],
      exec: 'dashboardPoll',
    },
    // Users opening a monitor's recent-check history.
    history: {
      executor: 'constant-vus',
      vus: 10,
      duration: '60s',
      exec: 'history',
    },
    // Create/delete churn: exercises the write path and the
    // immediate-first-check task spawn under load.
    churn: {
      executor: 'constant-vus',
      vus: 2,
      duration: '60s',
      exec: 'churn',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    'http_req_duration{scenario:dashboard_poll}': ['p(95)<200'],
    'http_req_duration{scenario:history}': ['p(95)<400'],
    'http_req_duration{scenario:churn}': ['p(95)<400'],
  },
  summaryTrendStats: ['avg', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export function setup() {
  const res = http.get(`${BASE}/api/monitors`);
  if (res.status !== 200) {
    throw new Error(`GET ${BASE}/api/monitors returned ${res.status} — is the stack up?`);
  }
  const monitors = res.json();
  if (!Array.isArray(monitors) || monitors.length < 5) {
    const found = Array.isArray(monitors) ? monitors.length : 0;
    throw new Error(`Need at least 5 seeded monitors, found ${found} — run ./seed.sh first.`);
  }
  return { ids: monitors.map((m) => m.id) };
}

export function dashboardPoll() {
  const res = http.get(`${BASE}/api/monitors`);
  check(res, {
    'monitors: status 200': (r) => r.status === 200,
    'monitors: body is JSON array': (r) => {
      try {
        return Array.isArray(r.json());
      } catch (e) {
        return false;
      }
    },
  });
  sleep(0.5);
}

export function history(data) {
  const id = data.ids[Math.floor(Math.random() * data.ids.length)];
  const res = http.get(`${BASE}/api/monitors/${id}/checks?limit=50`);
  check(res, { 'checks: status 200': (r) => r.status === 200 });
  sleep(1);
}

export function churn() {
  const payload = JSON.stringify({ url: `http://uptime-loadtarget/?churn=${__VU}-${__ITER}` });
  const created = http.post(`${BASE}/api/monitors`, payload, {
    headers: { 'Content-Type': 'application/json' },
  });
  check(created, { 'create: status 201': (r) => r.status === 201 });
  if (created.status === 201) {
    const deleted = http.del(`${BASE}/api/monitors/${created.json().id}`);
    check(deleted, { 'delete: status 204': (r) => r.status === 204 });
  }
  sleep(2);
}

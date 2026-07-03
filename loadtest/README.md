# Load test (k6)

Prerequisites: the stack is running (`docker compose up`) and [k6](https://k6.io) is installed.
```sh
./seed.sh                # start internal nginx target + create 30 monitors
k6 run k6-dashboard.js   # run the load test (~60s)
./cleanup.sh             # delete seeded monitors + remove target container
```

Scenarios (all through the nginx proxy, like a real browser would):
- `dashboard_poll` — ramps 0→50 VUs polling `GET /api/monitors` (many open dashboards)
- `history` — 10 VUs fetching `GET /api/monitors/{id}/checks?limit=50` (history views)
- `churn` — 2 VUs doing `POST` + `DELETE` monitor (write path + first-check task spawn)

Set `BASE_URL` to target another host (default `http://localhost:3000`), e.g. `BASE_URL=http://host:3000 ./seed.sh`.

# UpTime browser E2E tests

Selenium + pytest suite that drives the dashboard through a containerized
Chromium attached to the app's compose network.

## Setup

```sh
docker run -d --name uptime-selenium --network uptime_default -p 4444:4444 --shm-size=2g selenium/standalone-chromium:latest
pip install -r e2e/requirements.txt
```

## Run

```sh
python3 -m pytest e2e -v
```

Env overrides: `SELENIUM_URL` (default `http://localhost:4444`),
`E2E_UI_URL` (URL the *containerized browser* loads, default `http://frontend`),
`E2E_API_URL` (host-side API for setup/cleanup, default `http://localhost:3000/api`).

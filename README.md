# agent-on-call-fastapi

FastAPI integration example for [Agent On-Call](https://github.com/plivo-hackathon-26/paglu) — server-side error tracking
with token-based ingest. The Python SDK source lives in
[`agent_on_call/`](agent_on_call/) right next to the example so the demo
runs end-to-end with one command and zero extra setup.

## Run it

```bash
# 1. Generate an ingest key in the Agent On-Call dashboard:
#    Services → New service → "Generate ingest key" (shown exactly once).
#
# 2. Run the demo. PEP 723 inline metadata in fastapi_demo.py tells uv
#    to install FastAPI + uvicorn + the bundled SDK on first run.

AOC_INGEST_KEY="aoc_srv_..." \
AOC_BACKEND_URL="https://agent-on-call.go.portr.dev" \
  uv run fastapi_demo.py
```

Then exercise it:

```bash
curl http://localhost:8000/healthy           # 200 — SDK is silent
curl http://localhost:8000/users/42          # 200 — route template captured, nothing sent
AOC_ENABLE_BOOM=1 curl http://localhost:8000/boom
                                             # 500 - crash bundle posted to the dashboard
curl http://localhost:8000/manual-capture    # 200 — captures + suppresses an exception
```

The dashboard should show the Service + a crash with the FastAPI route
template, the parsed Python frames, and the redacted traceback.

## Why no traffic on successful requests?

Server traffic visibility is APM/metrics territory — not what Agent
On-Call is for. The middleware is invisible until something breaks, then
emits exactly one bundle per crash. No per-request session writes, no
high-RPS amplification.

## SDK layout

```
fastapi_demo.py        — runnable example (PEP 723 metadata)
pyproject.toml         — agent-on-call package definition
agent_on_call/         — SDK source
  __init__.py          — init(), capture_exception()
  asgi.py              — AgentOnCallASGIMiddleware
  _bundle.py           — CrashBundle / SessionEndBundle builders
  _client.py           — HTTP transport, global config
  _redaction.py        — bearer/token scrub, key denylist
  _types.py            — TypedDicts mirroring the backend wire shape
tests/                 — pytest suite (22 tests)
```

## Tests

```bash
uv sync --extra dev
uv run pytest
```

## License

MIT — see the parent project for licensing terms.

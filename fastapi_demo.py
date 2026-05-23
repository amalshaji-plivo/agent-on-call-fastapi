# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "fastapi>=0.111",
#   "uvicorn[standard]>=0.30",
#   "agent-on-call",
# ]
#
# [tool.uv.sources]
# agent-on-call = { path = ".", editable = true }
# ///
"""FastAPI smoke app for the Agent On-Call Python SDK.

Run with uv (PEP 723 inline metadata pulls FastAPI + uvicorn + the
bundled SDK in one shot — no separate `pip install` step):

    AOC_INGEST_KEY="aoc_srv_..." \\
    AOC_BACKEND_URL="https://agent-on-call.go.portr.dev" \\
      uv run fastapi_demo.py

Then hit the routes:

    curl http://localhost:8000/healthy        # 200 — no network traffic from the SDK
    AOC_ENABLE_BOOM=1 curl http://localhost:8000/boom
                                               # 500 - sends a crash bundle (ZeroDivisionError)
    curl http://localhost:8000/users/42       # 200 — route template captured but nothing sent

The dashboard at $AOC_BACKEND_URL should show a crash under the Service
you registered (after hitting /boom or /manual-capture).
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI, HTTPException

import agent_on_call


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(
            f"Missing required environment variable: {name}. "
            "Generate an ingest key in the dashboard (Services → Generate ingest key)."
        )
    return value


agent_on_call.init(
    service="agent-on-call-demo-fastapi",
    framework="fastapi",
    ingest_key=_required_env("AOC_INGEST_KEY"),
    backend_url=os.environ.get("AOC_BACKEND_URL", "https://agent-on-call.go.portr.dev"),
    environment=os.environ.get("AOC_ENV", "production"),
    release=os.environ.get("AOC_RELEASE"),
    debug=True,
)


app = FastAPI(title="Agent On-Call demo (FastAPI)")
# Install the middleware as the outermost layer so it sees any exception
# that bubbles past route handlers and inner middlewares.
app.add_middleware(agent_on_call.AgentOnCallASGIMiddleware)


@app.get("/healthy")
async def healthy() -> dict[str, bool]:
    """Trivial success path. The middleware emits a session-end bundle."""
    return {"ok": True}


@app.get("/users/{user_id}")
async def get_user(user_id: int) -> dict[str, object]:
    """Demonstrates a route template: the middleware records the matched
    template (``/users/{user_id}``) as ``session.route``, not the
    concrete path. That keeps the dashboard's crash grouping useful."""
    return {"id": user_id, "name": f"user-{user_id}"}


@app.get("/boom")
async def boom() -> dict[str, object]:
    """Raises ZeroDivisionError when explicitly enabled. The middleware
    sends a crash bundle to /api/v1/reports (with traceback + parsed
    frames in the metadata) and then re-raises so FastAPI returns the
    usual 500."""
    if os.environ.get("AOC_ENABLE_BOOM") != "1":
        raise HTTPException(status_code=404, detail="Not found")
    return {"answer": 1 / 0}


@app.get("/manual-capture")
async def manual_capture() -> dict[str, object]:
    """Captures + suppresses an exception via the synchronous API. Useful
    for background jobs or anywhere the ASGI middleware doesn't reach."""
    try:
        raise RuntimeError("captured manually, response stays 200")
    except RuntimeError as exc:
        agent_on_call.capture_exception(exc, context={"caller": "demo"})
    return {"captured": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), log_level="info")

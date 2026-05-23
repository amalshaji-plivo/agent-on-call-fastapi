from __future__ import annotations

import importlib
import sys

import pytest


def _load_demo(monkeypatch: pytest.MonkeyPatch, *, environment: str):
    monkeypatch.setenv("AOC_INGEST_KEY", "aoc_srv_t")
    monkeypatch.setenv("AOC_BACKEND_URL", "http://backend")
    monkeypatch.setenv("AOC_ENV", environment)
    if "fastapi_demo" in sys.modules:
        return importlib.reload(sys.modules["fastapi_demo"])
    return importlib.import_module("fastapi_demo")


@pytest.mark.asyncio
async def test_boom_route_is_disabled_in_production(monkeypatch):
    demo = _load_demo(monkeypatch, environment="production")

    assert await demo.boom() == {"disabled": True}


@pytest.mark.asyncio
async def test_boom_route_still_crashes_outside_production(monkeypatch):
    demo = _load_demo(monkeypatch, environment="dev")

    with pytest.raises(ZeroDivisionError):
        await demo.boom()

from __future__ import annotations

import importlib

from fastapi.testclient import TestClient


def test_boom_route_does_not_raise(monkeypatch):
    monkeypatch.setenv("AOC_INGEST_KEY", "aoc_srv_t")
    demo = importlib.import_module("fastapi_demo")

    response = TestClient(demo.app).get("/boom")

    assert response.status_code == 200
    assert response.json() == {"answer": 42}

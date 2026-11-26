"""Фикстуры: in-memory Keitaro (httpx.MockTransport) и отдельная SQLite-база на тест."""
import itertools
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db, make_engine
from app.keitaro import KeitaroClient
from app.main import app, keitaro


class FakeKeitaro:
    def __init__(self):
        self.ids = itertools.count(100)
        self.offers = [
            {"id": 18001, "name": "18001 Detoxin [HAIR-CL]", "country": ["CL"], "state": "active"},
            {"id": 18002, "name": "18002 Fungiclean [PARASITE-TH]", "country": ["TH"], "state": "active"},
            {"id": 18003, "name": "18003 Oxys [BEAUTY-BE]", "country": ["BE"], "state": "active"},
            {"id": 18004, "name": "18004 Miaflow [BEAUTY-RO]", "country": ["RO"], "state": "active"},
        ]
        self.campaigns: dict[int, dict] = {}
        self.streams: dict[int, dict] = {}
        self.requests: list[tuple[str, str, dict | None]] = []
        self.fail_stream_create = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/admin_api/v1")
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        m = request.method
        parts = path.strip("/").split("/")

        if request.headers.get("Api-Key") != "test-key":
            return httpx.Response(401, json={"error": "Unauthorized"})
        if path == "/offers":
            return httpx.Response(200, json=self.offers)
        if path == "/groups":
            return httpx.Response(200, json=[{"id": 10332, "name": "FORTESTS"}])
        if path == "/domains":
            return httpx.Response(200, json=[{"id": 1813, "name": "kt-emulator.test"}])
        if path == "/traffic_sources":
            return httpx.Response(200, json=[{"id": 836, "name": "FORTESTS"}])
        if path == "/campaigns" and m == "GET":
            return httpx.Response(200, json=list(self.campaigns.values()))
        if path == "/campaigns" and m == "POST":
            cid = next(self.ids)
            self.campaigns[cid] = {"id": cid, "alias": f"a{cid}", "state": "active", **body}
            return httpx.Response(200, json=self.campaigns[cid])
        if parts[0] == "campaigns" and len(parts) == 2:
            cid = int(parts[1])
            if cid not in self.campaigns:
                return httpx.Response(404, json={"error": "Not found"})
            if m == "DELETE":
                self.streams = {k: v for k, v in self.streams.items() if v["campaign_id"] != cid}
                return httpx.Response(200, json=self.campaigns.pop(cid))
            return httpx.Response(200, json=self.campaigns[cid])
        if parts[0] == "campaigns" and parts[2:] == ["streams"]:
            cid = int(parts[1])
            items = [s for s in self.streams.values() if s["campaign_id"] == cid]
            return httpx.Response(200, json=sorted(items, key=lambda s: s["position"]))
        if path == "/streams" and m == "POST":
            if self.fail_stream_create:
                return httpx.Response(500, json={"error": "boom"})
            sid = next(self.ids)
            self.streams[sid] = {"id": sid, "filters": [], "offers": [], **body}
            return httpx.Response(200, json=self.streams[sid])
        if parts[0] == "streams" and len(parts) == 2:
            sid = int(parts[1])
            if sid not in self.streams:
                return httpx.Response(404, json={"error": "Not found"})
            if m == "PUT":
                self.streams[sid].update(body)
            return httpx.Response(200, json=self.streams[sid])
        return httpx.Response(404, json={"error": f"unknown {m} {path}"})


@pytest.fixture
def fake_kt():
    return FakeKeitaro()


@pytest.fixture
def client(fake_kt, tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def db_override():
        with Session() as s:
            yield s

    kt = KeitaroClient("https://kt.test/admin_api/v1", "test-key", transport=httpx.MockTransport(fake_kt.handler))
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[keitaro] = lambda: kt
    yield TestClient(app)
    app.dependency_overrides.clear()

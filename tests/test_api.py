def create(client, **overrides):
    payload = {"name": "campaign1", "geo": "mx, au", "offer_id": 18001, **overrides}
    return client.post("/api/campaigns", json=payload)


def test_create_campaign_builds_two_streams(client, fake_kt):
    r = create(client)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["name"] == "test_fomenko_campaign1"
    assert data["geo"] == ["MX", "AU"]

    camp = fake_kt.campaigns[data["id"]]
    assert (camp["domain_id"], camp["group_id"], camp["traffic_source_id"]) == (1813, 10332, 836)

    geo, offers = sorted(
        (s for s in fake_kt.streams.values() if s["campaign_id"] == data["id"]), key=lambda s: s["position"]
    )
    assert geo["action_payload"] == "https://google.com"
    assert geo["filters"] == [{"name": "country", "mode": "accept", "payload": ["MX", "AU"]}]
    assert offers["offers"] == [{"offer_id": 18001, "share": 100, "state": "active"}]


def test_prefix_not_duplicated(client):
    assert create(client, name="test_fomenko_x").json()["name"] == "test_fomenko_x"


def test_bad_geo_rejected(client):
    assert create(client, geo="Mexico").status_code == 422


def test_unknown_offer_rejected(client, fake_kt):
    r = create(client, offer_id=1)
    assert r.status_code == 400
    assert not fake_kt.campaigns


def test_campaign_rolled_back_if_stream_fails(client, fake_kt):
    fake_kt.fail_stream_create = True
    r = create(client)
    assert r.status_code == 502
    assert fake_kt.campaigns == {}


def test_offer_search(client):
    r = client.get("/api/offers", params={"q": "oxys"})
    assert [o["id"] for o in r.json()] == [18003]
    r = client.get("/api/offers", params={"q": "18002"})
    assert [o["id"] for o in r.json()] == [18002]


def test_editor_add_remove_bring_back_flow(client, fake_kt):
    cid = create(client).json()["id"]
    streams = client.get(f"/api/campaigns/{cid}/streams").json()["streams"]
    offer_stream = next(s for s in streams if s["is_offer_stream"])
    sid = offer_stream["id"]
    assert [(o["offer_id"], o["share"]) for o in offer_stream["offers"]] == [(18001, 100)]

    # добавили два оффера → 34/33/33
    draft = [{"offer_id": i} for i in (18001, 18002, 18003)]
    preview = client.post("/api/shares/rebalance", json={"offers": draft}).json()
    assert [o["share"] for o in preview] == [34, 33, 33]
    r = client.put(f"/api/streams/{sid}/offers", json={"offers": preview})
    assert r.status_code == 200, r.text
    assert fake_kt.streams[sid]["offers"] == [
        {"offer_id": 18001, "share": 34, "state": "active"},
        {"offer_id": 18002, "share": 33, "state": "active"},
        {"offer_id": 18003, "share": 33, "state": "active"},
    ]

    # удалили 18002 и закрепили 18003 на 30 → 70/0/30; в KT уходят только активные
    draft = [
        {"offer_id": 18001},
        {"offer_id": 18002, "removed": True},
        {"offer_id": 18003, "share": 30, "pinned": True},
    ]
    r = client.put(f"/api/streams/{sid}/offers", json={"offers": draft})
    assert r.status_code == 200, r.text
    assert fake_kt.streams[sid]["offers"] == [
        {"offer_id": 18001, "share": 70, "state": "active"},
        {"offer_id": 18003, "share": 30, "state": "active"},
    ]

    # после перезагрузки редактор помнит удалённый оффер и закрепление
    view = client.get(f"/api/campaigns/{cid}/streams").json()["streams"]
    rows = {o["offer_id"]: o for o in next(s for s in view if s["id"] == sid)["offers"]}
    assert rows[18002]["removed"] and rows[18002]["share"] == 0
    assert rows[18003]["pinned"] and rows[18003]["share"] == 30
    assert rows[18001]["share"] == 70


def test_push_rejects_bad_sum(client, fake_kt):
    cid = create(client).json()["id"]
    sid = next(s for s in fake_kt.streams.values() if s["campaign_id"] == cid and s.get("offers"))["id"]
    before = list(fake_kt.streams[sid]["offers"])
    draft = [{"offer_id": 18001, "share": 50, "pinned": True}, {"offer_id": 18002, "share": 20, "pinned": True}]
    r = client.put(f"/api/streams/{sid}/offers", json={"offers": draft})
    assert r.status_code == 400
    assert fake_kt.streams[sid]["offers"] == before


def test_offers_changed_in_keitaro_are_shown_as_is(client, fake_kt):
    cid = create(client).json()["id"]
    sid = next(s for s in fake_kt.streams.values() if s["campaign_id"] == cid and s.get("offers"))["id"]
    # кто-то поменял поток прямо в Keitaro
    fake_kt.streams[sid]["offers"] = [
        {"offer_id": 18004, "share": 60, "state": "active"},
        {"offer_id": 18001, "share": 40, "state": "active"},
    ]
    view = client.get(f"/api/campaigns/{cid}/streams").json()["streams"]
    rows = next(s for s in view if s["id"] == sid)["offers"]
    assert [(o["offer_id"], o["share"], o["removed"]) for o in rows] == [(18004, 60, False), (18001, 40, False)]

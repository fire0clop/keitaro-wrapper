from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app import services
from app.config import Settings, get_settings
from app.db import get_db
from app.keitaro import KeitaroClient, KeitaroError, get_keitaro
from app.models import Campaign
from app.schemas import CampaignCreate, CampaignCreated, CampaignStreams, OfferState, ShareRequest, StreamView
from app.shares import ShareError

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Keitaro wrapper", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def keitaro() -> KeitaroClient:
    return get_keitaro()


@app.exception_handler(KeitaroError)
async def keitaro_error(_: Request, exc: KeitaroError):
    status = 404 if exc.status == 404 else 502
    return JSONResponse({"detail": f"Keitaro ответил {exc.status}: {exc.message}"}, status_code=status)


@app.exception_handler(ShareError)
@app.exception_handler(services.BadRequest)
async def bad_request(_: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# ------------------------------------------------------------------ pages


@app.get("/", include_in_schema=False)
def index_page():
    return FileResponse(STATIC / "index.html")


@app.get("/campaigns/{campaign_id}", include_in_schema=False)
def editor_page(campaign_id: int):
    return FileResponse(STATIC / "editor.html")


# ------------------------------------------------------------------ справочники


@app.get("/api/config")
def config(kt: KeitaroClient = Depends(keitaro), settings: Settings = Depends(get_settings)):
    return {
        "prefix": settings.campaign_prefix,
        "admin_url": settings.keitaro_admin_url,
        "defaults": {
            "domain_id": settings.default_domain_id,
            "group_id": settings.default_group_id,
            "traffic_source_id": settings.default_traffic_source_id,
        },
        "domains": [{"id": d["id"], "name": d["name"]} for d in kt.domains()],
        "groups": [{"id": g["id"], "name": g["name"]} for g in kt.groups()],
        "traffic_sources": [{"id": t["id"], "name": t["name"]} for t in kt.traffic_sources()],
    }


@app.get("/api/offers")
def search_offers(
    q: str = "",
    limit: int = Query(20, ge=1, le=200),
    kt: KeitaroClient = Depends(keitaro),
):
    """Поиск оффера для автокомплита: по id или по подстроке названия (без учёта регистра)."""
    q = q.strip().lower()
    result = []
    for o in kt.offers():
        if o.get("state", "active") != "active":
            continue
        if q and q not in str(o["id"]) and q not in o["name"].lower():
            continue
        result.append({"id": o["id"], "name": o["name"], "country": o.get("country") or []})
        if len(result) >= limit:
            break
    return result


# ------------------------------------------------------------------ кампании


@app.get("/api/campaigns")
def list_campaigns(
    kt: KeitaroClient = Depends(keitaro),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    local = {c.kt_campaign_id: c for c in db.query(Campaign).all()}
    out = []
    for c in kt.list_campaigns():
        mine = local.get(c["id"])
        out.append(
            {
                "id": c["id"],
                "name": c["name"],
                "alias": c.get("alias"),
                "state": c.get("state"),
                "group": c.get("group"),
                "domain": c.get("domain"),
                "updated_at": c.get("updated_at"),
                "geo": mine.geo if mine else None,
                "created_here": mine is not None,
                "admin_url": services.admin_campaign_url(settings, c["id"]),
            }
        )
    return out


@app.post("/api/campaigns", response_model=CampaignCreated, status_code=201)
def create_campaign(
    data: CampaignCreate,
    kt: KeitaroClient = Depends(keitaro),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    row = services.create_campaign(data, kt, db, settings)
    return CampaignCreated(
        id=row.kt_campaign_id,
        name=row.name,
        alias=row.alias,
        geo=row.geo,
        geo_stream_id=row.geo_stream_id,
        offer_stream_id=row.offer_stream_id,
        admin_url=services.admin_campaign_url(settings, row.kt_campaign_id),
    )


@app.get("/api/campaigns/{campaign_id}/streams", response_model=CampaignStreams, response_model_by_alias=True)
def campaign_streams(
    campaign_id: int,
    kt: KeitaroClient = Depends(keitaro),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    campaign = kt.get_campaign(campaign_id)
    catalog = services.offer_index(kt)
    streams = [services.stream_view(s, db, catalog) for s in kt.list_streams(campaign_id)]
    return CampaignStreams(
        campaign={k: campaign.get(k) for k in ("id", "name", "alias", "state", "domain", "group")},
        streams=streams,
        admin_url=services.admin_campaign_url(settings, campaign_id),
    )


# ------------------------------------------------------------------ офферы потока


@app.post("/api/shares/rebalance", response_model=list[OfferState])
def rebalance(req: ShareRequest):
    """Пересчёт долей без записи в Keitaro — фронт зовёт его на каждое изменение черновика."""
    return services.rebalance_states(req.offers)


@app.put("/api/streams/{stream_id}/offers", response_model=StreamView, response_model_by_alias=True)
def push_offers(
    stream_id: int,
    req: ShareRequest,
    kt: KeitaroClient = Depends(keitaro),
    db: Session = Depends(get_db),
):
    """Push to KT: записывает состав офферов потока в Keitaro и сохраняет закрепления/удалённые в БД."""
    return services.push_stream(stream_id, req.offers, kt, db)

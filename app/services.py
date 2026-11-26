"""Бизнес-логика: создание кампании и редактирование офферов потока."""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.keitaro import KeitaroClient, KeitaroError
from app.models import Campaign, PushLog, StreamOffer
from app.schemas import CampaignCreate, OfferRow, OfferState, StreamView
from app.shares import OfferShare, rebalance, validate_for_push


class BadRequest(ValueError):
    """Ошибка во входных данных — отдаём пользователю как 400."""


def admin_campaign_url(settings: Settings, campaign_id: int) -> str:
    return f"{settings.keitaro_admin_url}#!/campaign/{campaign_id}/main"


def with_prefix(name: str, prefix: str) -> str:
    return name if not prefix or name.startswith(prefix) else prefix + name


def offer_index(kt: KeitaroClient) -> dict[int, dict]:
    return {o["id"]: o for o in kt.offers()}


# ---------------------------------------------------------------- создание


def create_campaign(data: CampaignCreate, kt: KeitaroClient, db: Session, settings: Settings) -> Campaign:
    offers = offer_index(kt)
    if data.offer_id not in offers:
        raise BadRequest(f"Оффер {data.offer_id} не найден в Keitaro")

    domain_id = data.domain_id or settings.default_domain_id
    group_id = data.group_id or settings.default_group_id
    source_id = data.traffic_source_id or settings.default_traffic_source_id
    _ensure_exists(kt.domains(), domain_id, "Домен")
    _ensure_exists(kt.groups(), group_id, "Группа")
    _ensure_exists(kt.traffic_sources(), source_id, "Источник")

    name = with_prefix(data.name, settings.campaign_prefix)
    campaign = kt.create_campaign(
        {
            "name": name,
            "type": "position",  # потоки проверяются по порядку: сначала гео, потом офферы
            "state": "active",
            "domain_id": domain_id,
            "group_id": group_id,
            "traffic_source_id": source_id,
            "cost_type": "CPC",
        }
    )
    cid = campaign["id"]
    try:
        geo_stream = kt.create_stream(
            {
                "campaign_id": cid,
                "name": f"Geo {','.join(data.geo)} → Google",
                "type": "regular",
                "schema": "redirect",
                "action_type": "http",
                "action_payload": settings.geo_redirect_url,
                "position": 1,
                "state": "active",
                "filters": [{"name": "country", "mode": "accept", "payload": data.geo}],
            }
        )
        offer_stream = kt.create_stream(
            {
                "campaign_id": cid,
                "name": "Offers",
                "type": "default",
                "schema": "landings",
                "position": 2,
                "state": "active",
                "offers": [{"offer_id": data.offer_id, "share": 100, "state": "active"}],
            }
        )
    except KeitaroError:
        # Не оставляем в трекере полусозданную кампанию без потоков.
        try:
            kt.delete_campaign(cid)
        except KeitaroError:
            pass
        raise

    row = Campaign(
        kt_campaign_id=cid,
        name=name,
        alias=campaign.get("alias"),
        geo=data.geo,
        offer_id=data.offer_id,
        domain_id=domain_id,
        group_id=group_id,
        traffic_source_id=source_id,
        geo_stream_id=geo_stream["id"],
        offer_stream_id=offer_stream["id"],
    )
    db.add(row)
    db.add(StreamOffer(kt_stream_id=offer_stream["id"], kt_campaign_id=cid, offer_id=data.offer_id, share=100))
    db.commit()
    return row


def _ensure_exists(items: list[dict], item_id: int | None, label: str) -> None:
    if item_id is None:
        raise BadRequest(f"{label} не выбран")
    if not any(i["id"] == item_id for i in items):
        raise BadRequest(f"{label} с id {item_id} не найден в Keitaro")


# ---------------------------------------------------------------- редактор


def is_offer_stream(stream: dict) -> bool:
    return stream.get("schema") == "landings" or bool(stream.get("offers"))


def merge_offers(stream: dict, saved: list[StreamOffer], catalog: dict[int, dict]) -> list[OfferRow]:
    """Состав потока = офферы из Keitaro (истина) + удалённые из нашей БД (для Bring back).
    Флаг pinned берём из БД; долю — всегда из Keitaro."""
    by_id = {s.offer_id: s for s in saved}
    rows: list[OfferRow] = []
    seen: set[int] = set()
    for o in stream.get("offers") or []:
        oid = o["offer_id"]
        seen.add(oid)
        local = by_id.get(oid)
        rows.append(_row(oid, int(o.get("share") or 0), bool(local and local.pinned), False, catalog))
    for s in saved:
        if s.removed and s.offer_id not in seen:
            rows.append(_row(s.offer_id, 0, False, True, catalog))
    return rows


def _row(oid: int, share: int, pinned: bool, removed: bool, catalog: dict[int, dict]) -> OfferRow:
    info = catalog.get(oid, {})
    return OfferRow(
        offer_id=oid,
        share=share,
        pinned=pinned,
        removed=removed,
        name=info.get("name", f"#{oid} (нет в каталоге)"),
        country=info.get("country") or [],
    )


def stream_view(stream: dict, db: Session, catalog: dict[int, dict]) -> StreamView:
    offer_stream = is_offer_stream(stream)
    offers: list[OfferRow] = []
    if offer_stream:
        saved = db.scalars(select(StreamOffer).where(StreamOffer.kt_stream_id == stream["id"])).all()
        offers = merge_offers(stream, list(saved), catalog)
    return StreamView(
        id=stream["id"],
        name=stream.get("name", ""),
        position=stream.get("position"),
        state=stream.get("state"),
        type=stream.get("type"),
        schema=stream.get("schema"),
        action_type=stream.get("action_type"),
        action_payload=stream.get("action_payload"),
        filters=stream.get("filters") or [],
        is_offer_stream=offer_stream,
        offers=offers,
    )


def rebalance_states(states: list[OfferState]) -> list[OfferState]:
    shares = [OfferShare(**s.model_dump()) for s in states]
    rebalance(shares)
    return [OfferState(**vars(s)) for s in shares]


def push_stream(stream_id: int, states: list[OfferState], kt: KeitaroClient, db: Session) -> StreamView:
    catalog = offer_index(kt)
    for s in states:
        if s.offer_id not in catalog:
            raise BadRequest(f"Оффер {s.offer_id} не найден в Keitaro")

    shares = [OfferShare(**s.model_dump()) for s in states]
    rebalance(shares)
    validate_for_push(shares)

    stream = kt.get_stream(stream_id)
    payload = [{"offer_id": s.offer_id, "share": s.share, "state": "active"} for s in shares if not s.removed]
    updated = kt.update_stream(stream_id, {"offers": payload})

    db.execute(delete(StreamOffer).where(StreamOffer.kt_stream_id == stream_id))
    for s in shares:
        db.add(
            StreamOffer(
                kt_stream_id=stream_id,
                kt_campaign_id=stream["campaign_id"],
                offer_id=s.offer_id,
                share=s.share,
                pinned=s.pinned,
                removed=s.removed,
            )
        )
    db.add(PushLog(kt_stream_id=stream_id, offers=payload))
    db.commit()
    return stream_view(updated, db, catalog)

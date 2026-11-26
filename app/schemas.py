import re

from pydantic import BaseModel, Field, field_validator

GEO_RE = re.compile(r"^[A-Z]{2}$")


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    geo: list[str] = Field(min_length=1, description="ISO-коды стран, например ['MX', 'AU']")
    offer_id: int
    domain_id: int | None = None
    group_id: int | None = None
    traffic_source_id: int | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Название не может быть пустым")
        return v

    @field_validator("geo", mode="before")
    @classmethod
    def parse_geo(cls, v):
        if isinstance(v, str):
            v = re.split(r"[\s,;]+", v)
        codes: list[str] = []
        for code in v:
            code = str(code).strip().upper()
            if not code:
                continue
            if not GEO_RE.match(code):
                raise ValueError(f"«{code}» — не двухбуквенный код страны")
            if code not in codes:
                codes.append(code)
        return codes


class CampaignCreated(BaseModel):
    id: int
    name: str
    alias: str | None
    geo: list[str]
    geo_stream_id: int
    offer_stream_id: int
    admin_url: str


class OfferState(BaseModel):
    offer_id: int
    share: int = 0
    pinned: bool = False
    removed: bool = False


class OfferRow(OfferState):
    name: str = ""
    country: list[str] = []


class ShareRequest(BaseModel):
    offers: list[OfferState]


class StreamView(BaseModel):
    id: int
    name: str
    position: int | None = None
    state: str | None = None
    type: str | None = None
    schema_: str | None = Field(default=None, alias="schema")
    action_type: str | None = None
    action_payload: str | None = None
    filters: list[dict] = []
    is_offer_stream: bool
    offers: list[OfferRow] = []

    model_config = {"populate_by_name": True}


class CampaignStreams(BaseModel):
    campaign: dict
    streams: list[StreamView]
    admin_url: str

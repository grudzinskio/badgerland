"""Response models. They also document the API at /docs."""

from typing import Any

from pydantic import BaseModel, Field


class ParcelSummary(BaseModel):
    id: int = Field(description="BadgerLand parcel id (matches the `id` property in the vector tiles)")
    parcel_id: str | None = Field(description="County parcel ID (PARCELID)")
    state_id: str | None = Field(description="Statewide parcel ID (STATEID)")
    owner_name_1: str | None
    owner_name_2: str | None
    site_address: str | None
    county_name: str | None
    gis_acres: float | None
    likely_public: bool = Field(description="Rule-based public-owner flag (placeholder for the ML classifier)")
    center: tuple[float, float] = Field(description="[lon, lat] of a point inside the parcel")
    bbox: tuple[float, float, float, float] = Field(description="[west, south, east, north]")


class ParcelDetail(ParcelSummary):
    place_name: str | None = Field(description="Municipality")
    prop_class: str | None = Field(description="Property class (PROPCLASS)")
    aux_class: str | None = Field(description="Auxiliary class, e.g. X1 federal, X2 state, X3 county (AUXCLASS)")
    tax_roll_year: str | None
    geometry: dict[str, Any] | None = Field(
        default=None, description="GeoJSON MultiPolygon, only when ?geometry=true"
    )


class SearchResponse(BaseModel):
    query: str
    results: list[ParcelSummary]
    has_more: bool = Field(description="True when more matches exist beyond `limit`")


class ParcelsAtPoint(BaseModel):
    lon: float
    lat: float
    parcels: list[ParcelSummary]


class Health(BaseModel):
    status: str
    database: str

"""Response models. They also document the API at /docs."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Activity(str, Enum):
    hunting = "hunting"
    fishing = "fishing"
    trapping = "trapping"
    passive_use = "passive_use"


class PropertySummary(BaseModel):
    id: int = Field(description="DNR PROP_NAME_CODE (`prop_name_code` in the vector tiles)")
    name: str
    prop_code: int | None = Field(description="DNR acquisition project code")
    admin_code: str | None = Field(description="Administering DNR program, e.g. NF, WM, PR")
    admin_program: str | None = Field(description="admin_code spelled out")
    parcels: int = Field(description="Number of DNR land parcels in the property")
    gis_acres: float | None
    hunting_acres: float
    fishing_acres: float
    trapping_acres: float
    passive_use_acres: float
    center: tuple[float, float] = Field(description="[lon, lat] of a point inside the property")
    bbox: tuple[float, float, float, float] = Field(description="[west, south, east, north]")


class PropertyDetail(PropertySummary):
    owned_acres: float = Field(description="DNR owned (fee simple)")
    easement_acres: float = Field(description="DNR easement on private land")
    leased_hunting_acres: float = Field(description="Leased public hunting ground")
    other_lease_acres: float = Field(description="Other DNR leases")
    geometry: dict[str, Any] | None = Field(
        default=None, description="Merged outline (simplified to ~10 m) as GeoJSON, only when ?geometry=true"
    )


class NearbyProperty(PropertySummary):
    distance_km: float = Field(description="Distance to the nearest qualifying land in the property; 0 if inside")


class PropertySearchResponse(BaseModel):
    query: str
    results: list[PropertySummary]
    has_more: bool


class NearbyResponse(BaseModel):
    lon: float
    lat: float
    radius_km: float
    activity: Activity | None
    results: list[NearbyProperty]
    has_more: bool


class LandParcel(BaseModel):
    id: int = Field(description="`id` of the DNR parcel (matches the vector tiles)")
    property_id: int | None
    property_name: str | None
    interest_type: str | None = Field(description="DNR owned, easement, or lease type")
    passive_use_allowed: bool
    fishing_allowed: bool
    hunting_allowed: bool
    trapping_allowed: bool
    gis_acres: float | None
    admin_program: str | None


class LandAtPoint(BaseModel):
    lon: float
    lat: float
    on_dnr_land: bool
    parcels: list[LandParcel]


class Health(BaseModel):
    status: str
    database: str

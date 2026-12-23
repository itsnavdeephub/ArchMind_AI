"""Schemas for site location, surveyed plot entry, photo uploads, wind, and sun path."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from archmind.models.common import (
    NonEmptyStr,
    PlotSide,
    PosLengthMm,
    StrictBaseModel,
    VerificationStatus,
)

LEGAL_BOUNDARY_NOTICE = (
    "Map outlines are for approximate location and orientation only and are NOT legal plot boundaries. "
    "Use manually entered surveyed dimensions from a licensed surveyor."
)


class SiteLocation(StrictBaseModel):
    """Map location and true-north orientation reference (never a legal boundary)."""

    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)
    north_direction_deg: float = Field(
        default=0.0,
        ge=0.0,
        lt=360.0,
        description="True North bearing clockwise from plot +Y axis (0 means +Y is North).",
    )
    timezone_offset_hours: float = Field(default=0.0, ge=-12.0, le=14.0)
    map_source: str = Field(
        default="OpenStreetMap (reference only)",
        max_length=200,
    )
    map_is_legal_boundary: Literal[False] = False
    legal_boundary_notice: str = LEGAL_BOUNDARY_NOTICE


class SurveyedPlotInput(StrictBaseModel):
    """Manually entered surveyed plot dimensions stored strictly in integer mm."""

    width_mm: PosLengthMm
    depth_mm: PosLengthMm
    road_side: PlotSide
    survey_reference: str | None = Field(default=None, max_length=200)
    survey_date: date | None = None
    source_status: VerificationStatus = VerificationStatus.UNVERIFIED
    notes: str | None = Field(default=None, max_length=500)


class SitePhoto(StrictBaseModel):
    """Metadata record for a validated uploaded site photo."""

    id: str
    filename: str
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int = Field(strict=True, gt=0)
    sha256: str
    caption: str | None = Field(default=None, max_length=300)
    uploaded_at: datetime


class WindRecord(StrictBaseModel):
    """Prevailing wind record loaded from a licensed weather data file."""

    source: NonEmptyStr
    license: NonEmptyStr
    effective_date: date | None = None
    status: VerificationStatus
    station_name: str | None = None
    prevailing_from_deg: float | None = Field(
        default=None,
        ge=0.0,
        lt=360.0,
        description="Meteorological compass bearing FROM which wind blows (0=N, 90=E, 180=S, 270=W).",
    )
    prevailing_sector: str | None = None
    avg_speed_ms: float | None = Field(default=None, ge=0.0)
    notes: str | None = None


class SunPosition(StrictBaseModel):
    """Sun direction and elevation at one local timestamp."""

    timestamp_local: str
    azimuth_deg: float = Field(description="True compass bearing clockwise from North (0=N, 90=E, 180=S, 270=W).")
    altitude_deg: float = Field(description="Solar elevation angle above horizon in degrees.")
    is_above_horizon: bool


class RoomSunExposure(StrictBaseModel):
    """Computed direct sun exposure summary for one enclosed room on a specific date."""

    room_id: str
    room_name: str
    room_type: str
    floor_index: int
    date_iso: str
    window_sides_compass: list[str] = Field(default_factory=list)
    sunlit_samples: int
    total_daylight_samples: int
    sunlit_fraction: float
    peak_sun_time_local: str | None = None
    peak_sun_azimuth_deg: float | None = None
    peak_sun_altitude_deg: float | None = None
    summary: str


class SiteSunReport(StrictBaseModel):
    """Combined sun-path, per-room exposure, and licensed wind report for a site."""

    latitude_deg: float
    longitude_deg: float
    north_direction_deg: float
    timezone_offset_hours: float
    date_iso: str
    samples: list[SunPosition]
    rooms: list[RoomSunExposure]
    wind: WindRecord
    map_is_legal_boundary: Literal[False] = False
    legal_boundary_notice: str = LEGAL_BOUNDARY_NOTICE

"""Real-world site context parsers: Nominatim geocoding, Overpass roads/buildings, Open-Meteo weather."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from archmind.models.common import PlotSide, StrictBaseModel
from archmind.site.solar import bearing_to_sector


class GeocodeCandidate(StrictBaseModel):
    display_name: str
    latitude_deg: float
    longitude_deg: float
    place_type: str = "place"


class NearbyBuilding(StrictBaseModel):
    id: str
    name: str | None = None
    coords: list[tuple[float, float]]  # [lat, lon]
    bearing_deg: float
    distance_m: float
    side: PlotSide


class NearbyRoad(StrictBaseModel):
    id: str
    name: str | None = None
    highway: str | None = None
    coords: list[tuple[float, float]]  # [lat, lon]
    bearing_deg: float
    distance_m: float
    side: PlotSide


class SiteContextReport(StrictBaseModel):
    latitude_deg: float
    longitude_deg: float
    radius_m: int
    source: str = "OpenStreetMap Overpass API"
    map_is_legal_boundary: bool = False
    buildings: list[NearbyBuilding]
    roads: list[NearbyRoad]
    detected_road_side: PlotSide | None = None
    nearest_road_name: str | None = None
    nearest_road_distance_m: float | None = None
    neighbor_shadow_sides: list[PlotSide]
    summary: str


class LiveWeatherReport(StrictBaseModel):
    latitude_deg: float
    longitude_deg: float
    elevation_m: float | None = None
    prevailing_from_deg: float | None = None
    prevailing_sector: str | None = None
    avg_wind_speed_ms: float | None = None
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    sample_hours: int = 0
    source: str = "Open-Meteo Weather & Elevation API"
    license: str = "CC BY 4.0 (https://open-meteo.com/)"
    retrieved_at: str
    status: str = "OBSERVED_FORECAST"


def _equirect_offset_m(lat0: float, lon0: float, lat1: float, lon1: float) -> tuple[float, float]:
    """Return (east_m, north_m) from origin (lat0, lon0) to (lat1, lon1)."""
    r_earth = 6_371_000.0
    dlat = math.radians(lat1 - lat0)
    dlon = math.radians(lon1 - lon0)
    north_m = dlat * r_earth
    east_m = dlon * r_earth * math.cos(math.radians(lat0))
    return east_m, north_m


def _bearing_to_plot_side(bearing_deg: float) -> PlotSide:
    b = bearing_deg % 360.0
    if b < 45 or b >= 315:
        return PlotSide.NORTH
    if b < 135:
        return PlotSide.EAST
    if b < 225:
        return PlotSide.SOUTH
    return PlotSide.WEST


def _nearest_point_metrics(
    lat0: float,
    lon0: float,
    coords: list[tuple[float, float]],
) -> tuple[float, float]:
    """Return distance (m) and true bearing (deg) from origin to the closest point along way segments."""
    pts = [_equirect_offset_m(lat0, lon0, clat, clon) for clat, clon in coords]
    best_dist = float("inf")
    best_bearing = 0.0

    def _consider(ex: float, ny: float) -> None:
        nonlocal best_dist, best_bearing
        dist = math.hypot(ex, ny)
        if dist < best_dist:
            best_dist = dist
            best_bearing = math.degrees(math.atan2(ex, ny)) % 360.0

    for ex, ny in pts:
        _consider(ex, ny)
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        vx, vy = bx - ax, by - ay
        denom = vx * vx + vy * vy
        if denom <= 1e-9:
            continue
        t = max(0.0, min(1.0, -(ax * vx + ay * vy) / denom))
        _consider(ax + t * vx, ay + t * vy)
    return best_dist, best_bearing


def parse_nominatim_candidates(rows: list[dict[str, Any]]) -> list[GeocodeCandidate]:
    out: list[GeocodeCandidate] = []
    for r in rows[:5]:
        try:
            out.append(
                GeocodeCandidate(
                    display_name=str(r.get("display_name") or ""),
                    latitude_deg=float(r["lat"]),
                    longitude_deg=float(r["lon"]),
                    place_type=str(r.get("type") or r.get("class") or "place"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def analyze_overpass_context(
    lat: float,
    lon: float,
    radius_m: int,
    payload: dict[str, Any],
) -> SiteContextReport:
    elements = payload.get("elements") or []
    buildings: list[NearbyBuilding] = []
    roads: list[NearbyRoad] = []

    for el in elements:
        if el.get("type") != "way":
            continue
        geom = el.get("geometry") or []
        coords = [(float(pt["lat"]), float(pt["lon"])) for pt in geom if "lat" in pt and "lon" in pt]
        if len(coords) < 2:
            continue
        tags = el.get("tags") or {}
        dist_m, bearing_deg = _nearest_point_metrics(lat, lon, coords)
        side = _bearing_to_plot_side(bearing_deg)
        el_id = str(el.get("id", ""))

        if "building" in tags and len(coords) >= 3:
            buildings.append(
                NearbyBuilding(
                    id=el_id,
                    name=tags.get("name"),
                    coords=coords[:40],
                    bearing_deg=round(bearing_deg, 1),
                    distance_m=round(dist_m, 1),
                    side=side,
                )
            )
        elif "highway" in tags:
            roads.append(
                NearbyRoad(
                    id=el_id,
                    name=tags.get("name"),
                    highway=tags.get("highway"),
                    coords=coords[:60],
                    bearing_deg=round(bearing_deg, 1),
                    distance_m=round(dist_m, 1),
                    side=side,
                )
            )

    buildings.sort(key=lambda b: b.distance_m)
    roads.sort(key=lambda r: r.distance_m)

    detected_side: PlotSide | None = None
    nearest_road_name: str | None = None
    nearest_road_dist: float | None = None
    if roads:
        nearest = roads[0]
        detected_side = nearest.side
        nearest_road_name = nearest.name or nearest.highway or "Unnamed road"
        nearest_road_dist = nearest.distance_m

    # Any neighboring building within 35 m flags potential shading/privacy side.
    shadow_sides = sorted(
        {b.side for b in buildings if 2.0 <= b.distance_m <= 35.0},
        key=lambda s: s.value,
    )

    parts = [f"Found {len(buildings)} building footprint(s) and {len(roads)} road(s) within {radius_m} m."]
    if detected_side is not None:
        parts.append(f"Nearest road: {nearest_road_name} on {detected_side.value.upper()} ({nearest_road_dist:.1f} m).")
    if shadow_sides:
        parts.append(f"Neighboring buildings nearby on: {', '.join(s.value.upper() for s in shadow_sides)}.")

    return SiteContextReport(
        latitude_deg=lat,
        longitude_deg=lon,
        radius_m=radius_m,
        buildings=buildings[:30],
        roads=roads[:20],
        detected_road_side=detected_side,
        nearest_road_name=nearest_road_name,
        nearest_road_distance_m=nearest_road_dist,
        neighbor_shadow_sides=shadow_sides,
        summary=" ".join(parts),
    )


def parse_open_meteo_weather(
    lat: float,
    lon: float,
    forecast_payload: dict[str, Any],
) -> LiveWeatherReport:
    elevation = forecast_payload.get("elevation")
    hourly = forecast_payload.get("hourly") or {}
    speeds = [float(v) for v in (hourly.get("wind_speed_10m") or []) if v is not None]
    dirs = [float(v) for v in (hourly.get("wind_direction_10m") or []) if v is not None]
    temps = [float(v) for v in (hourly.get("temperature_2m") or []) if v is not None]

    prev_deg: float | None = None
    prev_sector: str | None = None
    avg_speed_ms: float | None = None

    n_wind = min(len(speeds), len(dirs))
    if n_wind > 0:
        # Vector-mean wind direction weighted by speed (km/h -> m/s = / 3.6)
        sx = 0.0
        sy = 0.0
        total_ms = 0.0
        for i in range(n_wind):
            spd_ms = speeds[i] / 3.6
            rad = math.radians(dirs[i])
            sx += spd_ms * math.sin(rad)
            sy += spd_ms * math.cos(rad)
            total_ms += spd_ms
        avg_speed_ms = round(total_ms / n_wind, 2)
        if math.hypot(sx, sy) > 1e-6:
            prev_deg = round(math.degrees(math.atan2(sx, sy)) % 360.0, 1)
            prev_sector = bearing_to_sector(prev_deg)

    return LiveWeatherReport(
        latitude_deg=lat,
        longitude_deg=lon,
        elevation_m=round(float(elevation), 1) if elevation is not None else None,
        prevailing_from_deg=prev_deg,
        prevailing_sector=prev_sector,
        avg_wind_speed_ms=avg_speed_ms,
        temp_min_c=round(min(temps), 1) if temps else None,
        temp_max_c=round(max(temps), 1) if temps else None,
        sample_hours=n_wind,
        retrieved_at=datetime.now(timezone.utc).isoformat(),
    )

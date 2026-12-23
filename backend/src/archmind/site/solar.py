"""NOAA/Spencer astronomical solar position and per-room direct sun exposure calculator."""

from __future__ import annotations

import math
from datetime import date
from fractions import Fraction

from archmind.models.building import BuildingModel, Floor, Room, Wall
from archmind.models.common import WallKind
from archmind.site.schemas import (
    LEGAL_BOUNDARY_NOTICE,
    RoomSunExposure,
    SiteSunReport,
    SunPosition,
    WindRecord,
)
from archmind.validation.geometry import point_in_polygon, to_polygon, wall_length_sq

SECTORS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def bearing_to_sector(deg: float) -> str:
    idx = int(((deg % 360.0) + 22.5) // 45.0) % 8
    return SECTORS[idx]


def compute_sun_position(
    latitude_deg: float,
    longitude_deg: float,
    target_date: date,
    local_hour: float,
    timezone_offset_hours: float = 0.0,
) -> SunPosition:
    """Compute solar azimuth (0=N, 90=E, 180=S, 270=W) and altitude in degrees.

    Uses Spencer's harmonic approximations for declination and equation of time
    with an ENU vector projection so azimuth has zero quadrant ambiguity in both
    Northern and Southern hemispheres.
    """
    day_of_year = target_date.timetuple().tm_yday
    days_in_year = 366 if (target_date.year % 4 == 0 and (target_date.year % 100 != 0 or target_date.year % 400 == 0)) else 365
    gamma = (2.0 * math.pi / days_in_year) * (day_of_year - 1 + (local_hour - 12.0) / 24.0)

    # Equation of time (minutes)
    eot = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    # Solar declination (radians)
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.001480 * math.sin(3.0 * gamma)
    )

    time_offset = eot + 4.0 * longitude_deg - 60.0 * timezone_offset_hours
    tst_min = local_hour * 60.0 + time_offset
    ha_rad = math.radians(tst_min / 4.0 - 180.0)
    lat_rad = math.radians(latitude_deg)

    east = -math.cos(decl) * math.sin(ha_rad)
    north = math.sin(decl) * math.cos(lat_rad) - math.cos(decl) * math.sin(lat_rad) * math.cos(ha_rad)
    up = math.sin(decl) * math.sin(lat_rad) + math.cos(decl) * math.cos(lat_rad) * math.cos(ha_rad)
    up_clamped = max(-1.0, min(1.0, up))

    azimuth_deg = math.degrees(math.atan2(east, north)) % 360.0
    altitude_deg = math.degrees(math.asin(up_clamped))

    hh = int(local_hour)
    mm = int(round((local_hour - hh) * 60))
    if mm == 60:
        hh += 1
        mm = 0
    return SunPosition(
        timestamp_local=f"{target_date.isoformat()}T{hh:02d}:{mm:02d}",
        azimuth_deg=round(azimuth_deg, 2),
        altitude_deg=round(altitude_deg, 2),
        is_above_horizon=altitude_deg > 0.0,
    )


def _outward_compass_bearing(wall: Wall, room: Room, north_direction_deg: float) -> float | None:
    """Determine true compass outward normal bearing for an exterior wall of room."""
    if wall_length_sq(wall.start, wall.end) == 0:
        return None
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    length = math.hypot(dx, dy)
    mx = (wall.start.x + wall.end.x) / 2.0
    my = (wall.start.y + wall.end.y) / 2.0
    nx, ny = -dy / length, dx / length

    fpoly = to_polygon(room.polygon)
    # Probe 100 mm perpendicular on either side to find the side outside the room.
    probe_pos = (Fraction(round(mx + nx * 100)), Fraction(round(my + ny * 100)))
    probe_neg = (Fraction(round(mx - nx * 100)), Fraction(round(my - ny * 100)))
    loc_pos = point_in_polygon(probe_pos, fpoly)
    loc_neg = point_in_polygon(probe_neg, fpoly)

    if loc_pos == "outside":
        ox, oy = nx, ny
    elif loc_neg == "outside":
        ox, oy = -nx, -ny
    else:
        return None

    # Bearing clockwise from plot +Y axis minus plot's north_direction_deg gives true compass bearing.
    plot_bearing = math.degrees(math.atan2(ox, oy)) % 360.0
    return (plot_bearing - north_direction_deg) % 360.0


def compute_site_sun_report(
    model: BuildingModel,
    latitude_deg: float,
    longitude_deg: float,
    target_date: date,
    wind: WindRecord,
    timezone_offset_hours: float = 0.0,
    sample_step_minutes: int = 30,
) -> SiteSunReport:
    """Compute half-hourly solar positions and per-room direct sun exposure for target_date."""
    north_deg = model.plot.north_direction_deg
    samples: list[SunPosition] = []
    minutes = 5 * 60
    while minutes <= 20 * 60:
        samples.append(
            compute_sun_position(
                latitude_deg=latitude_deg,
                longitude_deg=longitude_deg,
                target_date=target_date,
                local_hour=minutes / 60.0,
                timezone_offset_hours=timezone_offset_hours,
            )
        )
        minutes += sample_step_minutes

    daylight_samples = [s for s in samples if s.altitude_deg > 2.0]
    room_reports: list[RoomSunExposure] = []

    for floor in sorted(model.floors, key=lambda f: f.index):
        wall_by_id = {w.id: w for w in floor.walls}
        for room in floor.rooms:
            if room.is_exterior:
                continue
            win_bearings: list[float] = []
            for win in floor.windows:
                if win.room_id != room.id:
                    continue
                wall = wall_by_id.get(win.wall_id)
                if wall is None or wall.kind != WallKind.EXTERIOR:
                    continue
                b = _outward_compass_bearing(wall, room, north_deg)
                if b is not None:
                    win_bearings.append(b)

            sectors = sorted({bearing_to_sector(b) for b in win_bearings})
            if not win_bearings or not daylight_samples:
                room_reports.append(
                    RoomSunExposure(
                        room_id=room.id,
                        room_name=room.name,
                        room_type=room.room_type.value,
                        floor_index=floor.index,
                        date_iso=target_date.isoformat(),
                        window_sides_compass=sectors,
                        sunlit_samples=0,
                        total_daylight_samples=len(daylight_samples),
                        sunlit_fraction=0.0,
                        summary=(
                            "No exterior windows for direct sunlight."
                            if not win_bearings
                            else "No daylight samples above 2 deg altitude."
                        ),
                    )
                )
                continue

            sunlit = 0
            peak_sample: SunPosition | None = None
            peak_dot = -1.0
            for s in daylight_samples:
                s_rad = math.radians(s.azimuth_deg)
                sx, sy = math.sin(s_rad), math.cos(s_rad)
                best_dot = max(
                    sx * math.sin(math.radians(b)) + sy * math.cos(math.radians(b))
                    for b in win_bearings
                )
                if best_dot > 0.15:
                    sunlit += 1
                    weighted = best_dot * math.sin(math.radians(s.altitude_deg))
                    if weighted > peak_dot:
                        peak_dot = weighted
                        peak_sample = s

            frac = round(sunlit / len(daylight_samples), 3)
            summary = (
                f"Direct sun on {', '.join(sectors)} window(s) for {sunlit}/{len(daylight_samples)} "
                f"daylight intervals ({frac * 100:.0f}%)"
                + (
                    f"; peak near {peak_sample.timestamp_local[-5:]} "
                    f"(az {peak_sample.azimuth_deg:.1f}°, alt {peak_sample.altitude_deg:.1f}°)."
                    if peak_sample
                    else "."
                )
            )
            room_reports.append(
                RoomSunExposure(
                    room_id=room.id,
                    room_name=room.name,
                    room_type=room.room_type.value,
                    floor_index=floor.index,
                    date_iso=target_date.isoformat(),
                    window_sides_compass=sectors,
                    sunlit_samples=sunlit,
                    total_daylight_samples=len(daylight_samples),
                    sunlit_fraction=frac,
                    peak_sun_time_local=peak_sample.timestamp_local if peak_sample else None,
                    peak_sun_azimuth_deg=peak_sample.azimuth_deg if peak_sample else None,
                    peak_sun_altitude_deg=peak_sample.altitude_deg if peak_sample else None,
                    summary=summary,
                )
            )

    return SiteSunReport(
        latitude_deg=latitude_deg,
        longitude_deg=longitude_deg,
        north_direction_deg=north_deg,
        timezone_offset_hours=timezone_offset_hours,
        date_iso=target_date.isoformat(),
        samples=samples,
        rooms=room_reports,
        wind=wind,
        legal_boundary_notice=LEGAL_BOUNDARY_NOTICE,
    )

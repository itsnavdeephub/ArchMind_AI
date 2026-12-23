"""Tests for real-world location intelligence: geocoding candidates, Overpass context, Open-Meteo weather."""

from __future__ import annotations

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.site.context import (
    analyze_overpass_context,
    parse_nominatim_candidates,
    parse_open_meteo_weather,
)


def test_parse_nominatim_candidates_returns_multiple_matches() -> None:
    rows = [
        {"display_name": "Amritsar, Punjab, India", "lat": "31.6340", "lon": "74.8723", "type": "city"},
        {"display_name": "Golden Temple, Amritsar", "lat": "31.6200", "lon": "74.8765", "type": "place_of_worship"},
    ]
    cands = parse_nominatim_candidates(rows)
    assert len(cands) == 2
    assert cands[0].latitude_deg == 31.634
    assert cands[1].place_type == "place_of_worship"


def test_analyze_overpass_detects_road_side_and_shadowing_neighbors() -> None:
    # Origin at (30.9000, 75.8500): road slightly south (~11m), building slightly west (~19m)
    payload = {
        "elements": [
            {
                "type": "way",
                "id": 101,
                "tags": {"highway": "residential", "name": "Model Town Road"},
                "geometry": [
                    {"lat": 30.8999, "lon": 75.8498},
                    {"lat": 30.8999, "lon": 75.8502},
                ],
            },
            {
                "type": "way",
                "id": 202,
                "tags": {"building": "yes", "name": "West Residence"},
                "geometry": [
                    {"lat": 30.89995, "lon": 75.8498},
                    {"lat": 30.90005, "lon": 75.8498},
                    {"lat": 30.90005, "lon": 75.8497},
                ],
            },
        ]
    }
    report = analyze_overpass_context(30.9000, 75.8500, 80, payload)
    assert report.map_is_legal_boundary is False
    assert report.detected_road_side.value == "south"  # type: ignore[union-attr]
    assert report.nearest_road_name == "Model Town Road"
    assert [s.value for s in report.neighbor_shadow_sides] == ["west"]


def test_parse_open_meteo_weather_vector_mean_wind_and_elevation() -> None:
    forecast = {
        "elevation": 244.0,
        "hourly": {
            "temperature_2m": [14.0, 22.5, 28.0],
            "wind_speed_10m": [10.8, 10.8, 10.8],  # 3.0 m/s
            "wind_direction_10m": [315.0, 315.0, 315.0],  # NW
        },
    }
    rep = parse_open_meteo_weather(30.9, 75.85, forecast)
    assert rep.elevation_m == 244.0
    assert rep.prevailing_sector == "NW"
    assert rep.avg_wind_speed_ms == 3.0
    assert rep.temp_min_c == 14.0 and rep.temp_max_c == 28.0


def test_context_and_weather_api_endpoints() -> None:
    client = TestClient(create_app())

    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._data = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    overpass_payload = {
        "elements": [
            {
                "type": "way",
                "id": 1,
                "tags": {"highway": "residential", "name": "East Ave"},
                "geometry": [{"lat": 30.9, "lon": 75.8501}, {"lat": 30.9001, "lon": 75.8501}],
            }
        ]
    }
    weather_payload = {
        "elevation": 230.0,
        "hourly": {"temperature_2m": [18.0, 30.0], "wind_speed_10m": [7.2, 7.2], "wind_direction_10m": [270.0, 270.0]},
    }
    with patch("archmind.api.site_routes.urllib.request.urlopen", return_value=_FakeResp(overpass_payload)):
        r = client.get("/api/site/context?lat=30.9&lon=75.85&radius_m=80")
        assert r.status_code == 200
        assert r.json()["detected_road_side"] == "east"

    with patch("archmind.api.site_routes.urllib.request.urlopen", return_value=_FakeResp(weather_payload)):
        w = client.get("/api/site/weather?lat=30.9&lon=75.85")
        assert w.status_code == 200
        assert w.json()["prevailing_sector"] == "W"
        assert w.json()["elevation_m"] == 230.0


def test_location_aware_layout_generation_records_orientation_notes() -> None:
    client = TestClient(create_app())
    r = client.post(
        "/api/studio/generate-layouts",
        json={
            "project_name": "Amritsar House",
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "east",
            "max_floors": 1,
            "bedrooms": 2,
            "bathrooms": 2,
            "family_size": 4,
            "parking_spaces": 1,
            "num_layouts": 1,
            "max_total_seconds": 15.0,
            "location_label": "Amritsar, Punjab",
            "latitude_deg": 31.634,
            "longitude_deg": 74.8723,
            "elevation_m": 234.0,
            "prevailing_wind_sector": "NW",
            "neighbor_shadow_sides": ["west", "north"],
            "survey_reference": "SRV-ASR-09",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["layouts"]) >= 1
    notes = body["layouts"][0]["building_model"]["requirements"]["orientation_notes"]
    joined = " ".join(notes)
    assert "Amritsar" in joined and "NW" in joined and "WEST" in joined and "SRV-ASR-09" in joined

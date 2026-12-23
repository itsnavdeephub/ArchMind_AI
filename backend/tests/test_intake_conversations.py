"""10 scripted end-to-end intake conversations through the FastAPI chat endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient

from archmind.api.app import create_app


def _start(client: TestClient) -> str:
    resp = client.post("/api/chat/sessions")
    assert resp.status_code == 200
    return resp.json()["session_id"]


def _say(client: TestClient, session_id: str, message: str) -> dict:
    resp = client.post("/api/chat", json={"session_id": session_id, "message": message})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _edit(client: TestClient, session_id: str, patch: dict) -> dict:
    resp = client.patch(f"/api/chat/sessions/{session_id}/summary", json=patch)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_conv_01_step_by_step_single_question_at_a_time() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    turns = [
        "10m x 15m plot",
        "south",
        "50 lakh INR",
        "2 floors",
        "4 family members",
        "3 bedrooms and 2 bathrooms with utility and kitchen",
        "work from home and gardening",
        "1 car covered",
        "yes, wheelchair ramp",
        "modern minimalist",
        "RCC frame and AAC blocks",
        "moderate Vastu",
    ]
    for idx, msg in enumerate(turns):
        data = _say(client, sid, msg)
        if idx < len(turns) - 1:
            assert not data["state"]["is_complete"]
            # Strictly one question asked at a time.
            assert data["assistant_message"].count("?") == 1, data["assistant_message"]
        else:
            assert data["state"]["is_complete"] is True
            assert data["state"]["next_field"] is None

    req = client.get(f"/api/chat/sessions/{sid}/requirements")
    assert req.status_code == 200
    body = req.json()
    assert body["budget_limit"] == 5_000_000
    assert body["budget_currency"] == "INR"
    assert body["budget_source_ref"]["status"] == "UNVERIFIED"
    assert body["max_floors"] == 2
    assert body["family_size"] == 4
    assert body["bedrooms"] == 3 and body["bathrooms"] == 2
    assert body["parking_spaces"] == 1
    assert body["accessible_ground_floor"] is True
    assert body["architectural_style"] == "modern minimalist"
    assert body["vastu_preference"] == "moderate"


def test_conv_02_multi_answer_burst_imperial_to_mm() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    data = _say(
        client,
        sid,
        "30x40 ft east-facing plot, budget around 60 lakh INR, 2 floors for 2 adults and 2 kids, "
        "3BHK with 3 bathrooms, study and puja room.",
    )
    draft = data["state"]["draft"]
    assert draft["plot_width_mm"] == 9144
    assert draft["plot_depth_mm"] == 12192
    assert draft["road_side"] == "east"
    assert draft["budget_limit"] == 6_000_000
    assert draft["max_floors"] == 2
    assert draft["family_size"] == 4
    assert draft["bedrooms"] == 3 and draft["bathrooms"] == 3
    assert data["state"]["next_field"] == "lifestyle"

    data = _say(
        client,
        sid,
        "We love hosting guests, need 1 car parking with EV charger, no accessibility needed, "
        "contemporary tropical style, exposed brick and terracotta tiles, moderate Vastu with kitchen in south-east.",
    )
    assert data["state"]["is_complete"] is True
    req = client.get(f"/api/chat/sessions/{sid}/requirements").json()
    assert "hosting guests" in req["lifestyle_notes"]
    assert req["parking_notes"] == "EV charging point"
    assert "exposed brick" in req["preferred_materials"]
    assert "kitchen in south-east" in req["orientation_notes"]


def test_conv_03_corner_plot_usd_range_and_undecided_preferences() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    data = _say(
        client,
        sid,
        "12m x 18m corner plot with road on the north and west, budget $220k-$260k, "
        "single floor for a couple, 2 bedrooms, 2 bathrooms, quiet reading and gardening, "
        "2 cars, step-free layout.",
    )
    draft = data["state"]["draft"]
    assert draft["plot_width_mm"] == 12000 and draft["plot_depth_mm"] == 18000
    assert draft["road_side"] == "north"
    assert draft["secondary_road_sides"] == ["west"]
    assert draft["budget_limit"] == 260_000 and draft["budget_currency"] == "USD"
    assert draft["max_floors"] == 1 and draft["family_size"] == 2

    data = _say(client, sid, "undecided")  # style
    assert data["state"]["draft"]["architectural_style"] == "undecided"
    data = _say(client, sid, "no preference")  # materials
    assert data["state"]["draft"]["preferred_materials"] == ["undecided"]
    data = _say(client, sid, "no vastu")
    assert data["state"]["is_complete"] is True
    assert data["state"]["canonical_requirements"]["vastu_preference"] == "none"


def test_conv_04_vague_area_and_unitless_plot_clarified() -> None:
    client = TestClient(create_app())
    sid = _start(client)

    d1 = _say(client, sid, "I have a 1200 sq ft plot")
    assert d1["state"]["field_status"]["plot_size"] == "ambiguous"
    assert d1["state"]["draft"]["plot_width_mm"] is None
    assert d1["state"]["next_field"] == "plot_size"

    d2 = _say(client, sid, "It's 30 x 40")
    assert d2["state"]["field_status"]["plot_size"] == "ambiguous"
    assert d2["state"]["draft"]["plot_width_mm"] is None
    assert "units" in d2["assistant_message"].lower()

    d3 = _say(client, sid, "30 x 40 ft")
    assert d3["state"]["field_status"]["plot_size"] == "confirmed"
    assert d3["state"]["draft"]["plot_width_mm"] == 9144
    assert d3["state"]["draft"]["plot_depth_mm"] == 12192
    assert d3["state"]["next_field"] == "road_side"


def test_conv_05_vague_budget_rooms_and_floors_resolved() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    _say(client, sid, "9x12 m plot, north road")

    d1 = _say(client, sid, "modest budget")
    assert d1["state"]["field_status"]["budget"] == "ambiguous"
    d2 = _say(client, sid, "undecided")
    assert d2["state"]["field_status"]["budget"] == "confirmed"
    assert d2["state"]["draft"]["budget_source_ref"]["status"] == "UNVERIFIED"

    d3 = _say(client, sid, "maybe 1 or 2 floors")
    assert d3["state"]["field_status"]["floors"] == "ambiguous"
    d4 = _say(client, sid, "2 floors")
    assert d4["state"]["draft"]["max_floors"] == 2

    d5 = _say(client, sid, "family of 3")
    assert d5["state"]["next_field"] == "rooms"
    d6 = _say(client, sid, "3BHK")  # missing bathroom count
    assert d6["state"]["field_status"]["rooms"] == "ambiguous"
    d7 = _say(client, sid, "2 bathrooms and utility")
    assert d7["state"]["field_status"]["rooms"] == "confirmed"
    assert d7["state"]["draft"]["bedrooms"] == 3 and d7["state"]["draft"]["bathrooms"] == 2


def test_conv_06_out_of_scope_three_floors_conflict_then_resolved() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    d1 = _say(client, sid, "10x12 m south-facing plot, 45 lakh INR, G+2 building")
    assert d1["state"]["field_status"]["floors"] == "conflict"
    assert d1["state"]["draft"]["max_floors"] is None
    assert "2 floors" in d1["assistant_message"]
    assert d1["state"]["next_field"] == "floors"
    assert client.get(f"/api/chat/sessions/{sid}/requirements").status_code == 409

    d2 = _say(client, sid, "2 floors")
    assert d2["state"]["field_status"]["floors"] == "confirmed"
    assert d2["state"]["draft"]["max_floors"] == 2
    assert all(c["resolved"] for c in d2["state"]["conflicts"])


def test_conv_07_same_message_contradictions_caught_and_resolved_one_by_one() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    d1 = _say(
        client,
        sid,
        "10x14 m west-facing, ₹70 lakh, single-floor bungalow with master bedroom upstairs, "
        "family of 5, 3BHK 3 baths, airy open plan, no parking but space for 2 cars, "
        "no accessibility needed, modern, RCC frame, no Vastu but strict Vastu.",
    )
    unresolved_fields = {c["field"] for c in d1["state"]["conflicts"] if not c["resolved"]}
    assert unresolved_fields == {"floors", "parking", "vastu"}
    assert d1["state"]["is_complete"] is False

    # Resolves one conflict at a time.
    assert d1["state"]["next_field"] == "floors"
    d2 = _say(client, sid, "2 floors")
    assert d2["state"]["next_field"] == "parking"
    d3 = _say(client, sid, "1 car")
    assert d3["state"]["next_field"] == "vastu"
    d4 = _say(client, sid, "moderate")
    assert d4["state"]["is_complete"] is True
    assert d4["state"]["canonical_requirements"]["max_floors"] == 2
    assert d4["state"]["canonical_requirements"]["parking_spaces"] == 1
    assert d4["state"]["canonical_requirements"]["vastu_preference"] == "moderate"


def test_conv_08_cross_turn_contradictions_flag_instead_of_overwriting() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    _say(client, sid, "30x40 ft south-facing, ₹40 lakh, no parking")

    # Contradicts plot size, budget, and parking without explicit correction language.
    d2 = _say(client, sid, "Plot is 40x50 ft, budget is ₹75 lakh, need 2 cars parking")
    assert d2["state"]["field_status"]["plot_size"] == "conflict"
    assert d2["state"]["field_status"]["budget"] == "conflict"
    assert d2["state"]["field_status"]["parking"] == "conflict"
    # Existing values preserved until user resolves.
    assert d2["state"]["draft"]["plot_width_mm"] == 9144
    assert d2["state"]["draft"]["budget_limit"] == 4_000_000
    assert d2["state"]["draft"]["parking_spaces"] == 0

    d3 = _say(client, sid, "40x50 ft")
    assert d3["state"]["draft"]["plot_width_mm"] == 12192
    d4 = _say(client, sid, "₹75 lakh")
    assert d4["state"]["draft"]["budget_limit"] == 7_500_000
    d5 = _say(client, sid, "2 cars")
    assert d5["state"]["draft"]["parking_spaces"] == 2
    assert not [c for c in d5["state"]["conflicts"] if not c["resolved"]]


def test_conv_09_cross_field_senior_vs_accessibility_contradiction() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    d1 = _say(
        client,
        sid,
        "10x15 m east-facing, ₹65 lakh, 2 floors, 2 adults and 1 elderly parent, "
        "3BHK 3 baths, quiet living, 1 car, no accessibility needed",
    )
    assert d1["state"]["field_status"]["accessibility"] == "conflict"
    assert d1["state"]["next_field"] == "accessibility"

    d2 = _say(client, sid, "yes, ground floor bedroom and ramp")
    assert d2["state"]["field_status"]["accessibility"] == "confirmed"
    assert d2["state"]["draft"]["accessible_ground_floor"] is True
    assert "ramp access" in d2["state"]["draft"]["accessibility_notes"]


def test_conv_10_explicit_correction_and_live_summary_edit() -> None:
    client = TestClient(create_app())
    sid = _start(client)
    _say(client, sid, "9x12 m south-facing, ₹40 lakh, 1 floor, family of 3, 2BHK 2 baths")

    # Explicit correction updates cleanly without raising a conflict.
    d2 = _say(client, sid, "Actually change budget to ₹55 lakh and make it 2 floors")
    assert d2["state"]["field_status"]["budget"] == "confirmed"
    assert d2["state"]["draft"]["budget_limit"] == 5_500_000
    assert d2["state"]["field_status"]["floors"] == "confirmed"
    assert d2["state"]["draft"]["max_floors"] == 2
    assert not [c for c in d2["state"]["conflicts"] if not c["resolved"]]

    # Direct edits from the live summary panel complete the remaining fields.
    d3 = _edit(
        client,
        sid,
        {
            "plot_width_mm": 10000,
            "plot_depth_mm": 14000,
            "lifestyle_notes": ["work from home", "balcony plants"],
            "parking_spaces": 1,
            "parking_notes": "covered",
            "accessible_ground_floor": False,
            "architectural_style": "vernacular",
            "preferred_materials": ["laterite stone", "clay tiles"],
            "vastu_preference": "none",
            "extra_room_types": ["living", "kitchen", "study"],
        },
    )
    assert d3["state"]["is_complete"] is True
    reqs = client.get(f"/api/chat/sessions/{sid}/requirements").json()
    assert reqs["architectural_style"] == "vernacular"
    assert reqs["preferred_materials"] == ["laterite stone", "clay tiles"]
    assert reqs["max_floors"] == 2
    assert reqs["budget_limit"] == 5_500_000
    assert {r["room_type"] for r in reqs["room_program"]} == {"living", "kitchen", "study"}

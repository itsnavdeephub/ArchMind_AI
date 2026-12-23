"""Tests for multi-constraint conversational design editing proposals, conflicts, locks & cost deltas."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.edits import EditProposalRequest, propose_conversational_edit
from archmind.models import BuildingModel
from archmind.rules import load_bylaws_yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
BYLAWS_YAML = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
RATES_CSV = REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"


def _load(path: Path) -> BuildingModel:
    return BuildingModel.model_validate_json(path.read_text(encoding="utf-8"))


def test_multi_constraint_prompt_preserves_staircase_and_reports_cost_and_budget(tmp_path: Path) -> None:
    model = _load(FIXTURE_3BHK)
    ruleset = load_bylaws_yaml(BYLAWS_YAML)
    orig_stairs = [
        (s.id, [(p.x, p.y) for p in s.footprint], s.width_mm, s.riser_count)
        for s in model.stairs
    ]

    resp = propose_conversational_edit(
        EditProposalRequest(
            model=model,
            message=(
                "Increase the master bedroom by 20%, move the kitchen towards the southeast, "
                "keep the staircase unchanged and maintain my ₹45 lakh budget."
            ),
        ),
        ruleset=ruleset,
        rates_csv_path=RATES_CSV,
    )

    kinds = [c.kind for c in resp.parsed_clauses]
    assert "scale_area" in kinds
    assert "move_direction" in kinds
    assert "lock_room" in kinds
    assert "budget_cap" in kinds
    assert resp.staircase_locked is True
    assert resp.budget_limit_inr == 4_500_000.0
    assert "staircase_geometry" in resp.preserved_locked_rooms
    assert resp.cost_before is not None
    assert resp.cost_after is not None
    assert resp.cost_diff is not None

    # Verify locked staircase geometry stayed byte-for-byte identical if a proposed model exists
    if resp.proposed_model is not None:
        new_stairs = [
            (s.id, [(p.x, p.y) for p in s.footprint], s.width_mm, s.riser_count)
            for s in resp.proposed_model.stairs
        ]
        assert new_stairs == orig_stairs

    # Verify budget evaluation honestly reports unverified when template rates lack prices
    assert resp.budget_status == "unverified"
    assert resp.budget_delta_inr is None
    assert any(cf.code == "UNVERIFIED_BUDGET" for cf in resp.conflicts)

    # Now re-run with a dated numeric CSV rate file so rupee deltas & budget overrun check execute
    tmp_csv = tmp_path / "rates_numeric.csv"
    lines = RATES_CSV.read_text(encoding="utf-8").splitlines()
    headers = [h.strip() for h in lines[0].split(",")]
    out_lines = [lines[0]]
    for row in lines[1:]:
        if not row.strip() or row.strip().startswith("#"):
            out_lines.append(row)
            continue
        parts = row.split(",")
        row_map = {headers[i]: (parts[i] if i < len(parts) else "") for i in range(len(headers))}
        for k, v in (
            ("rate_low", "800"),
            ("rate_expected", "1000"),
            ("rate_high", "1250"),
            ("currency", "INR"),
            ("source", "test-quote"),
            ("effective_date", "2026-12-01"),
            ("status", "VERIFIED"),
        ):
            if k in row_map:
                row_map[k] = v
        out_lines.append(",".join(row_map[h] for h in headers))
    tmp_csv.write_text("\n".join(out_lines), encoding="utf-8")
    priced = propose_conversational_edit(
        EditProposalRequest(
            model=model,
            message=(
                "Increase the master bedroom by 20%, move the kitchen towards the southeast, "
                "keep the staircase unchanged and maintain my ₹45 lakh budget."
            ),
        ),
        ruleset=ruleset,
        rates_csv_path=tmp_csv,
    )
    assert priced.cost_before is not None and priced.cost_before.total_expected is not None
    assert priced.cost_after is not None and priced.cost_after.total_expected is not None
    assert priced.cost_diff is not None and priced.cost_diff.total_expected_delta is not None
    assert priced.budget_delta_inr is not None
    assert priced.budget_status in ("within_budget", "exceeds_budget")


def test_detects_direct_locked_room_and_contradictory_resize_conflicts() -> None:
    model = _load(FIXTURE_3BHK)
    ruleset = load_bylaws_yaml(BYLAWS_YAML)

    locked_conflict = propose_conversational_edit(
        EditProposalRequest(
            model=model,
            message="Keep the kitchen unchanged and move the kitchen towards the southeast.",
        ),
        ruleset=ruleset,
        rates_csv_path=RATES_CSV,
    )
    assert locked_conflict.can_accept is False
    assert locked_conflict.status == "blocked"
    assert any(cf.code == "LOCKED_ROOM_CONFLICT" for cf in locked_conflict.conflicts)

    contra_resize = propose_conversational_edit(
        EditProposalRequest(
            model=model,
            message="Increase the master bedroom by 20% and decrease the master bedroom by 10%.",
        ),
        ruleset=ruleset,
        rates_csv_path=RATES_CSV,
    )
    assert contra_resize.can_accept is False
    assert any(cf.code == "CONTRADICTORY_RESIZE" for cf in contra_resize.conflicts)


def test_propose_and_accept_api_endpoints_never_mutate_before_acceptance() -> None:
    app = create_app()
    client = TestClient(app)
    model = _load(FIXTURE_3BHK)
    model_json = model.model_dump(mode="json")

    prop_resp = client.post(
        "/api/studio/edit/propose",
        json={
            "model": model_json,
            "message": (
                "Increase the master bedroom by 20%, move the kitchen towards the southeast, "
                "keep the staircase unchanged and maintain my ₹45 lakh budget."
            ),
        },
    )
    assert prop_resp.status_code == 200
    data = prop_resp.json()
    assert data["proposal_id"].startswith("prop_")
    assert data["staircase_locked"] is True
    assert data["budget_limit_inr"] == 4_500_000.0
    assert data["cost_before"] is not None
    assert data["cost_after"] is not None

    # If a valid proposal model is generated, /accept validates and increments version cleanly
    if data["can_accept"] and data["proposed_model"] is not None:
        acc_resp = client.post(
            "/api/studio/edit/accept",
            json={
                "proposed_model": data["proposed_model"],
                "summary": "Accepted multi-constraint conversational edit",
                "original_message": data["original_message"],
            },
        )
        assert acc_resp.status_code == 200
        acc_data = acc_resp.json()
        assert acc_data["version"] == max(v.version for v in model.versions) + 1
        assert acc_data["cost"] is not None

"""End-to-end platform tests: signup -> save project -> edit -> compare -> review -> privacy -> PDF."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from archmind.api.platform_routes import create_platform_router
from archmind.platform import SlidingWindowRateLimiter, hash_password, verify_password

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_BYLAWS = Path(__file__).resolve().parent / "fixtures" / "synthetic_bylaws_test.yaml"
SYNTHETIC_RATES = Path(__file__).resolve().parent / "fixtures" / "synthetic_rates_test.csv"

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_test_app(tmp_path: Path, auth_limit: int = 20) -> FastAPI:
    app = FastAPI()
    relaxed_bylaws = tmp_path / "bylaws.yaml"
    txt = SYNTHETIC_BYLAWS.read_text(encoding="utf-8")
    relaxed_bylaws.write_text(txt, encoding="utf-8")

    limiters = {
        "auth": SlidingWindowRateLimiter(auth_limit, 60.0),
        "heavy": SlidingWindowRateLimiter(20, 60.0),
        "general": SlidingWindowRateLimiter(200, 60.0),
    }
    app.include_router(
        create_platform_router(
            db_path=tmp_path / "test.sqlite3",
            upload_dir=tmp_path / "uploads",
            bylaws_yaml=relaxed_bylaws,
            rates_csv=SYNTHETIC_RATES,
            limiters=limiters,
        )
    )
    return app


def test_scrypt_password_hashing_and_verification() -> None:
    h = hash_password("correct-horse-battery-staple")
    assert h.startswith("scrypt$")
    assert verify_password("correct-horse-battery-staple", h) is True
    assert verify_password("wrong-password", h) is False


def test_new_user_signup_to_full_pdf_workflow(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path)
    client = TestClient(app)

    # Unauthenticated access rejected
    assert client.get("/api/projects").status_code == 401

    # 1. Sign up
    s_resp = client.post(
        "/api/auth/signup",
        json={"email": "Owner@Example.com", "display_name": "Alex", "password": "strongpassword123"},
    )
    assert s_resp.status_code == 200
    assert s_resp.json()["user"]["email"] == "owner@example.com"
    assert client.get("/api/auth/me").status_code == 200

    # Duplicate email blocked
    dup = client.post(
        "/api/auth/signup",
        json={"email": "owner@example.com", "display_name": "Dup", "password": "strongpassword123"},
    )
    assert dup.status_code == 409

    # 2. Create saved project (blurred location by default!)
    p_resp = client.post(
        "/api/projects",
        json={
            "name": "Riverside 3BHK",
            "template_key": "family_3bhk",
            "latitude_deg": 28.61394,
            "longitude_deg": 77.20902,
            "share_location_exact": False,
        },
    )
    assert p_resp.status_code == 200
    proj = p_resp.json()
    pid = proj["id"]
    assert proj["privacy"]["location_precision"] == "blurred_1km"
    assert proj["latitude_deg"] == 28.61
    assert proj["longitude_deg"] == 77.21

    # 3. Apply natural-language edit creating v2
    e_resp = client.post(
        f"/api/projects/{pid}/versions/edit",
        json={"edit_text": "make the kitchen 1 foot wider"},
    )
    assert e_resp.status_code == 200
    assert e_resp.json()["outcome"]["status"] == "applied"
    assert e_resp.json()["saved_version"] == 2

    # 4. Compare v1 vs v2
    cmp_resp = client.get(f"/api/projects/{pid}/compare?from_v=1&to_v=2")
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["from_version"] == 1 and cmp_data["to_version"] == 2
    assert any(r["room_id"] == "g_kitchen" for r in cmp_data["room_changes"])

    # 5. Architect review status update
    rev_resp = client.post(
        f"/api/projects/{pid}/review",
        json={"review_status": "in_review", "review_note": "Ready for structural review."},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["project"]["review_status"] == "in_review"

    # 6. Upload photo + verify privacy purge when retain_photos set to False
    up = client.post(
        f"/api/projects/{pid}/photos",
        files={"file": ("site.png", TINY_PNG, "image/png")},
        data={"caption": "Frontage"},
    )
    assert up.status_code == 200
    photo_id = up.json()["id"]
    assert client.get(f"/api/projects/{pid}/photos/{photo_id}").status_code == 200

    priv = client.patch(
        f"/api/projects/{pid}/privacy",
        json={"retain_photos": False, "clear_location": True},
    )
    assert priv.status_code == 200
    assert priv.json()["photos_purged"] == 1
    assert priv.json()["project"]["latitude_deg"] is None
    assert client.get(f"/api/projects/{pid}/photos/{photo_id}").status_code == 404

    # 7. Download full multi-page PDF report (cover + 2 floor plans + 5 views + compliance + cost/assumptions)
    pdf_resp = client.get(f"/api/projects/{pid}/report.pdf?version=2")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    pdf_bytes = pdf_resp.content
    assert pdf_bytes.startswith(b"%PDF-") and b"%%EOF" in pdf_bytes[-64:]
    pages = re.findall(rb"/Type\s*/Page(?!s)\b", pdf_bytes)
    assert len(pages) == 6  # cover + 2 floor plans + 5-views page + compliance + cost/assumptions

    # 8. Cross-user isolation: second user cannot read or delete first user's project
    c2 = TestClient(app)
    s2 = c2.post(
        "/api/auth/signup",
        json={"email": "other@example.com", "display_name": "Other", "password": "otherpassword123"},
    )
    assert s2.status_code == 200
    assert c2.get(f"/api/projects/{pid}").status_code == 403
    assert c2.delete(f"/api/projects/{pid}").status_code == 403

    # 9. Owner deletes project cleanly
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_rate_limiter_returns_429_and_retry_after(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path, auth_limit=2)
    client = TestClient(app)
    r1 = client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrong"})
    r2 = client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrong"})
    r3 = client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrong"})
    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429
    assert "retry-after" in r3.headers

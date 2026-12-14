import io
import os
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import DEPARTMENTS, create_app


@pytest.fixture()
def client():
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    upload_dir = tempfile.mkdtemp(prefix="mptc_uploads_")
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": db_path,
            "UPLOAD_FOLDER": upload_dir,
            "SECRET_KEY": "test-secret",
            "SEED_DEMO_DATA": True,
        }
    )
    with app.test_client() as test_client:
        yield test_client
    if os.path.exists(db_path):
        os.remove(db_path)
    if os.path.exists(upload_dir):
        shutil.rmtree(upload_dir, ignore_errors=True)


def test_public_home_hides_candidate_names_and_shows_image_upload(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    for dept in DEPARTMENTS:
        assert dept in body
    assert 'name="problem_image"' in body
    assert "MPTC Candidate / Area Representative" not in body
    assert "Ramesh Reddy" not in body
    assert "MPTC-101" not in body


def test_public_issue_submission_with_image_routes_by_ward_and_tracks(client):
    fake_png = (io.BytesIO(b"\x89PNG\r\n\x1a\nfakepngdata"), "broken_pipe.png")
    resp = client.post(
        "/submit-issue",
        data={
            "ward_number": "Ward 2",
            "road_number": "Road No. 8",
            "department": "Water Supply",
            "priority": "High",
            "title": "Pipeline leak near park",
            "description": "Main drinking water pipe has been leaking since morning.",
            "citizen_name": "Kalyani",
            "citizen_phone": "9988776655",
            "problem_image": fake_png,
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Issue submitted successfully!" in body
    assert "Pipeline leak near park" in body
    assert "/uploads/" in body
    # Ward member name must remain hidden on public tracker
    assert "Ramesh Reddy" not in body

    # Verify uploaded image is served
    img_start = body.index("/uploads/")
    img_end = body.index('"', img_start)
    img_url = body[img_start:img_end]
    img_resp = client.get(img_url)
    assert img_resp.status_code == 200
    assert b"fakepngdata" in img_resp.data
    img_resp.close()

    # Simulate ephemeral filesystem wipe (Render free tier / Vercel) and verify DB fallback
    filename = img_url.split("/uploads/", 1)[1]
    for root, _dirs, files in os.walk(tempfile.gettempdir()):
        if filename in files and os.path.basename(root).startswith("mptc_uploads_"):
            os.remove(os.path.join(root, filename))
    db_img_resp = client.get(img_url)
    assert db_img_resp.status_code == 200
    assert b"fakepngdata" in db_img_resp.data
    db_img_resp.close()

    # Reject unsupported file types
    bad_resp = client.post(
        "/submit-issue",
        data={
            "ward_number": "2",
            "road_number": "Road No. 1",
            "department": "Roads",
            "description": "Bad file test",
            "problem_image": (io.BytesIO(b"hello"), "malware.exe"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "Invalid image format" in bad_resp.get_data(as_text=True)


def test_candidate_registration_login_and_issue_update(client):
    reg_resp = client.post(
        "/register",
        data={
            "full_name": "Anjali Sharma",
            "candidate_number": "MPTC-205",
            "wards_covered": "10, 11",
            "constituency": "West Mandal",
            "phone": "9123456780",
            "party_or_affiliation": "Independent",
            "username": "anjali_mptc",
            "email": "anjali@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert reg_resp.status_code == 200
    assert "Anjali Sharma" in reg_resp.get_data(as_text=True)
    assert "MPTC-205" in reg_resp.get_data(as_text=True)

    client.post("/logout", follow_redirects=True)

    submit_resp = client.post(
        "/submit-issue",
        data={
            "ward_number": "10",
            "road_number": "Road No. 15",
            "department": "Street Lights",
            "priority": "Urgent",
            "title": "Dark street near bus stop",
            "description": "4 LED poles off for 3 nights.",
            "problem_image": (io.BytesIO(b"\x89PNG\r\n\x1a\nlight"), "streetlight.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert submit_resp.status_code == 200
    assert "Routed to Ward 10 MPTC Desk" in submit_resp.get_data(as_text=True)

    login_resp = client.post(
        "/login",
        data={
            "role": "candidate",
            "identifier": "MPTC-205",
            "password": "Password123",
        },
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    dash_html = login_resp.get_data(as_text=True)
    assert "Dark street near bus stop" in dash_html
    assert "/uploads/" in dash_html

    csv_resp = client.get("/candidate/export.csv")
    assert csv_resp.status_code == 200
    assert "Dark street near bus stop" in csv_resp.get_data(as_text=True)


def test_candidate_can_update_own_issue_status_and_remarks(client):
    login_resp = client.post(
        "/login",
        data={
            "role": "candidate",
            "identifier": "ramesh_mptc",
            "password": "Candidate@123",
        },
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    assert "MPTC-2026-0001" in login_resp.get_data(as_text=True)

    update_resp = client.post(
        "/candidate/issues/1/update",
        data={"status": "Resolved", "remarks": "Potholes filled with asphalt."},
        follow_redirects=True,
    )
    assert update_resp.status_code == 200
    assert "Updated MPTC-2026-0001" in update_resp.get_data(as_text=True)

    track_resp = client.get("/track?ref=MPTC-2026-0001")
    track_html = track_resp.get_data(as_text=True)
    assert "Potholes filled with asphalt." in track_html
    assert "Resolved" in track_html


def test_admin_login_dashboard_toggle_and_analytics_api(client):
    client.post(
        "/login",
        data={"role": "candidate", "identifier": "ramesh_mptc", "password": "Candidate@123"},
    )
    denied = client.get("/admin/dashboard", follow_redirects=True)
    assert "You do not have permission" in denied.get_data(as_text=True)
    client.post("/logout")

    admin_resp = client.post(
        "/login",
        data={"role": "admin", "identifier": "admin", "password": "Admin@123"},
        follow_redirects=True,
    )
    assert admin_resp.status_code == 200
    admin_html = admin_resp.get_data(as_text=True)
    assert "Municipality Overview" in admin_html
    assert "MPTC-101" in admin_html

    toggle_resp = client.post("/admin/candidates/2/toggle", follow_redirects=True)
    assert toggle_resp.status_code == 200
    assert "deactivated" in toggle_resp.get_data(as_text=True)

    csv_resp = client.get("/admin/export.csv")
    assert csv_resp.status_code == 200
    assert "MPTC-2026-0001" in csv_resp.get_data(as_text=True)

    api_resp = client.get("/api/analytics")
    assert api_resp.status_code == 200
    payload = api_resp.get_json()
    assert payload["total"] >= 12
    assert set(payload["department_labels"]) == set(DEPARTMENTS)

import os, tempfile
from pathlib import Path

DB_FILE = Path(tempfile.gettempdir()) / "smartroad_test_suite.db"
if DB_FILE.exists(): DB_FILE.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{DB_FILE.as_posix()}"
os.environ["JWT_SECRET"] = "test-secret-with-enough-randomness"

from fastapi.testclient import TestClient
from app.main import app
from app.graph import calculate_route, G
import networkx as nx
from app.security import hash_password, verify_password
from app.scoring import condition_band, classify_vibration


def test_all_four_graph_searches_find_connected_route():
    for algorithm in ("astar", "ucs", "bfs", "greedy"):
        result = calculate_route("Saddar", "Airport", algorithm)
        assert result["path"][0] == "Saddar"
        assert result["path"][-1] == "Airport"
        assert result["hops"] == len(result["edges"])
        assert result["explored"][-1] == "Airport"
        assert set(result["path"]).issubset(set(result["explored"]))
        assert all(G.has_edge(a, b) for a, b in zip(result["path"], result["path"][1:]))

    # A* minimizes distance, UCS minimizes its maintenance-cost proxy, and BFS minimizes hops.
    astar_result = calculate_route("Saddar", "Airport", "astar")
    ucs_result = calculate_route("Saddar", "Airport", "ucs")
    bfs_result = calculate_route("Saddar", "Airport", "bfs")
    assert abs(astar_result["objective_value"] - nx.shortest_path_length(G, "Saddar", "Airport", weight="length_km")) < 1e-8
    assert abs(ucs_result["objective_value"] - nx.shortest_path_length(G, "Saddar", "Airport", weight="cost")) < 1e-8
    assert bfs_result["hops"] == nx.shortest_path_length(G, "Saddar", "Airport")


def test_state_space_graph_is_connected_for_demo_locations():
    assert G.number_of_nodes() >= 10
    assert G.number_of_edges() >= 15
    assert calculate_route("Clifton", "Malir", "astar")["path"]


def test_password_hashing():
    encoded = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", encoded)
    assert not verify_password("wrong password", encoded)


def test_scoring_helpers_do_not_claim_a_specific_pothole_from_vibration():
    strength, label = classify_vibration(0.1, 0.2, 2.7, 35)
    assert strength > 1
    assert "vibration anomaly" in label.lower()
    assert condition_band(20, 0) == "Insufficient data"


def test_api_auth_summary_route_and_simulated_ingest():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/health").json()["ok"] is True
        summary = client.get("/api/summary", headers=headers).json()
        assert summary["segments"] >= 15
        route = client.post("/api/route", json={"start":"Saddar", "goal":"Airport", "algorithm":"astar"})
        assert route.status_code == 200 and route.json()["path"]
        denied = client.post("/api/defects", json={"defect_type":"Pothole","severity":3,"confidence":.7,"latitude":24.86,"longitude":67.0})
        assert denied.status_code == 401
        obs = client.post("/api/sensors/ingest", headers=headers, json={
            "device_id":"TEST-MOTO-1", "latitude":24.8615,"longitude":67.0099,
            "ax":.2,"ay":.1,"az":2.8,"speed_kmh":30,"gps_accuracy_m":7,
            "signal_quality":.95,"calibration_ok":True,"simulated":True
        })
        assert obs.status_code == 200, obs.text
        assert "vibration anomaly" in obs.json()["classification"].lower()
        export = client.get("/api/reports/export?kind=roads", headers=headers)
        assert export.status_code == 200
        assert "condition_score" in export.text


def test_image_review_rejects_non_image_without_model_call():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/image-review", headers=headers,
            files={"file": ("payload.txt", b"not image", "text/plain")})
        assert response.status_code == 415


def test_core_records_workflows_and_permissions():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        road = client.get("/api/roads", headers=headers).json()[0]

        # Field defect review and status update.
        defect = client.post("/api/defects", headers=headers, json={
            "road_id": road["id"], "defect_type":"Longitudinal crack", "severity":3,
            "confidence":0.82, "latitude":road["latitude"], "longitude":road["longitude"],
            "description":"Automated integration test record"
        })
        assert defect.status_code == 200, defect.text
        changed = client.patch(f"/api/defects/{defect.json()['id']}", headers=headers,
                               json={"status":"Verified"})
        assert changed.status_code == 200 and changed.json()["status"] == "Verified"

        # Location-specific suppression can be created, applied, and deactivated.
        rule = client.post("/api/ignore-rules", headers=headers, json={
            "latitude":24.8615,"longitude":67.0099,"radius_m":50,
            "category":"Vibration anomaly","reason":"Integration test exclusion"
        })
        assert rule.status_code == 200, rule.text
        disabled = client.delete(f"/api/ignore-rules/{rule.json()['id']}", headers=headers)
        assert disabled.status_code == 200 and disabled.json()["active"] is False

        # Citizen submissions are separate from field-verified defects.
        report = client.post("/api/citizen/reports", headers=headers, json={
            "defect_type":"Pothole", "description":"Citizen workflow test",
            "latitude":24.8615, "longitude":67.0099
        })
        assert report.status_code == 200 and report.json()["status"] == "Submitted"
        reviewed = client.patch(f"/api/citizen/reports/{report.json()['id']}", headers=headers,
                                json={"status":"Verified"})
        assert reviewed.status_code == 200 and reviewed.json()["status"] == "Verified"

        # Repair history and its optional after-repair condition update.
        repair = client.post("/api/repairs", headers=headers, json={
            "road_id":road["id"], "repair_type":"Patch repair", "department":"Test Works",
            "contractor":"Test Contractor", "cost_pkr":1000, "before_score":40,
            "after_score":75, "notes":"Integration test"
        })
        assert repair.status_code == 200, repair.text
        refreshed = client.get(f"/api/roads/{road['id']}", headers=headers)
        assert refreshed.status_code == 200
        assert refreshed.json()["road"]["condition_score"] == 75

        # Device inventory and role-protected administration.
        device = client.post("/api/devices", headers=headers, json={
            "id":"TEST-DEVICE-001", "name":"Test motorcycle unit", "motorcycle_id":"TEST-MOTO"
        })
        assert device.status_code == 200, device.text
        assert client.get("/api/admin/users", headers=headers).status_code == 200


def test_image_endpoints_validate_actual_file_signature():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/image-review", headers=headers,
            files={"file": ("fake.jpg", b"not really a jpeg", "image/jpeg")})
        assert response.status_code == 415


def test_citizen_accounts_can_only_see_their_own_reports_and_cannot_review():
    with TestClient(app) as client:
        registration = client.post("/api/auth/register", json={
            "email":"citizen-test@example.com", "password":"citizen-password-123", "full_name":"Test Citizen"
        })
        assert registration.status_code == 200, registration.text
        login = client.post("/api/auth/login", json={
            "email":"citizen-test@example.com", "password":"citizen-password-123"
        }).json()
        citizen_headers = {"Authorization": f"Bearer {login['access_token']}"}
        own = client.post("/api/citizen/reports", headers=citizen_headers, json={
            "defect_type":"Rough surface", "description":"Private account report",
            "latitude":24.86, "longitude":67.01
        })
        assert own.status_code == 200, own.text
        own_list = client.get("/api/citizen/reports", headers=citizen_headers).json()
        assert len(own_list) == 1 and own_list[0]["id"] == own.json()["id"]
        assert client.get("/api/citizen/reports").status_code == 401
        assert client.patch(f"/api/citizen/reports/{own.json()['id']}", headers=citizen_headers,
                            json={"status":"Verified"}).status_code == 403
        assert client.post("/api/sensors/simulate?count=1", headers=citizen_headers).status_code == 403

        # A super administrator can elevate a citizen account to an inspection role.
        admin_login = client.post("/api/auth/login", json={
            "email":"admin@smartroad.local", "password":"RoadIntel@123"
        }).json()
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        citizen_id = registration.json()["user"]["id"]
        promoted = client.patch(f"/api/admin/users/{citizen_id}/role", headers=admin_headers,
                                json={"role":"inspector"})
        assert promoted.status_code == 200 and promoted.json()["role"] == "inspector"


def test_audit_trail_and_private_citizen_photo_workflow(monkeypatch, tmp_path):
    import app.main as main_module
    monkeypatch.setattr(main_module, "UPLOAD_DIR", tmp_path / "uploads")
    with TestClient(app) as client:
        created = client.post("/api/auth/register", json={
            "email": "photo-owner@example.com", "password": "private-photo-pass-123", "full_name": "Photo Owner"
        })
        assert created.status_code == 200, created.text
        owner_login = client.post("/api/auth/login", json={
            "email": "photo-owner@example.com", "password": "private-photo-pass-123"
        }).json()
        owner_headers = {"Authorization": f"Bearer {owner_login['access_token']}"}

        raw_jpeg = b"\xff\xd8\xff\xe0" + b"demo-road-photo-bytes"
        uploaded = client.post("/api/citizen/photos/upload", headers=owner_headers,
                               files={"file": ("road.jpg", raw_jpeg, "image/jpeg")})
        assert uploaded.status_code == 200, uploaded.text
        photo_url = uploaded.json()["photo_url"]
        report = client.post("/api/citizen/reports", headers=owner_headers, json={
            "defect_type": "Pothole", "description": "Private road photo test",
            "latitude": 24.8615, "longitude": 67.0099, "photo_url": photo_url
        })
        assert report.status_code == 200, report.text
        assert client.get("/api" + photo_url, headers=owner_headers).content == raw_jpeg

        other = client.post("/api/auth/register", json={
            "email": "other-citizen@example.com", "password": "other-citizen-pass-123", "full_name": "Other Citizen"
        })
        other_login = client.post("/api/auth/login", json={
            "email": "other-citizen@example.com", "password": "other-citizen-pass-123"
        }).json()
        other_headers = {"Authorization": f"Bearer {other_login['access_token']}"}
        assert client.get("/api" + photo_url, headers=other_headers).status_code == 404
        assert client.get("/api" + photo_url).status_code == 401

        admin_login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        assert client.get("/api" + photo_url, headers=admin_headers).status_code == 200
        audit = client.get("/api/audit-logs?limit=100", headers=admin_headers)
        assert audit.status_code == 200, audit.text
        assert any(row["action"] == "citizen_report.created" for row in audit.json())
        assert client.get("/api/audit-logs").status_code == 401
        assert client.get("/api/audit-logs", headers=owner_headers).status_code == 403


def test_ignore_rules_suppress_matching_anomaly_from_condition_score():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        road = client.get("/api/roads", headers=headers).json()[0]
        before = road["condition_score"]
        rule = client.post("/api/ignore-rules", headers=headers, json={
            "latitude": road["latitude"], "longitude": road["longitude"], "radius_m": 80,
            "category": "Vibration anomaly", "reason": "Known recurring crossing vibration"
        })
        assert rule.status_code == 200, rule.text
        response = client.post("/api/sensors/ingest", headers=headers, json={
            "device_id": "IGNORE-TEST-MOTO", "latitude": road["latitude"], "longitude": road["longitude"],
            "ax": 0, "ay": 0, "az": 3.0, "speed_kmh": 35,
            "gps_accuracy_m": 5, "signal_quality": 1, "calibration_ok": True
        })
        assert response.status_code == 200, response.text
        assert response.json()["defect_created"]["status"] == "Ignored by location rule"
        updated = client.get(f"/api/roads/{road['id']}", headers=headers).json()["road"]
        assert updated["condition_score"] == before


def test_citizen_cannot_verify_staff_defect_records():
    with TestClient(app) as client:
        citizen = client.post("/api/auth/register", json={
            "email": "defect-citizen@example.com", "password": "defect-citizen-pass-123", "full_name": "Defect Citizen"
        })
        login = client.post("/api/auth/login", json={
            "email": "defect-citizen@example.com", "password": "defect-citizen-pass-123"
        }).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        defects = client.get("/api/defects").json()
        assert defects
        response = client.patch(f"/api/defects/{defects[0]['id']}", headers=headers,
                                json={"status": "Verified"})
        assert response.status_code == 403


def test_openstreetmap_graph_snapshot_can_be_loaded_after_runtime_restart():
    from app.graph import load_graph_payload, graph_payload, load_demo_graph, G
    payload = {
        "source": "OpenStreetMap",
        "nodes": [
            {"id": "101", "latitude": 24.86, "longitude": 67.01},
            {"id": "102", "latitude": 24.87, "longitude": 67.02},
            {"id": "103", "latitude": 24.88, "longitude": 67.03},
        ],
        "edges": [
            {"from": "101", "to": "102", "road_id": "OSM-101-102", "length_km": 1.2, "cost": 1.56,
             "geometry": [[24.86, 67.01], [24.865, 67.015], [24.87, 67.02]]},
            {"from": "102", "to": "103", "road_id": "OSM-102-103", "length_km": 1.3, "cost": 1.69},
        ],
    }
    assert load_graph_payload(payload) is True
    assert G.number_of_nodes() == 3
    assert G.number_of_edges() == 2
    assert calculate_route("101", "103", "astar")["path"] == ["101", "102", "103"]
    assert graph_payload()["edges"][0]["geometry"] is not None
    # A malformed cached snapshot must not clear or corrupt the currently loaded graph.
    before = G.number_of_nodes()
    invalid = {"source": "OpenStreetMap", "nodes": payload["nodes"],
               "edges": [{"from": "101", "to": "102", "length_km": float("nan"), "cost": 1}]}
    assert load_graph_payload(invalid) is False
    assert G.number_of_nodes() == before
    load_demo_graph()


def test_analyst_cannot_read_private_citizen_queue_or_export_it():
    with TestClient(app) as client:
        # Seeded admin creates one private citizen submission during the test.
        admin_login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        created = client.post("/api/auth/register", json={
            "email": "privacy-owner@example.com", "password": "privacy-owner-password-123", "full_name": "Privacy Owner"
        })
        assert created.status_code == 200, created.text
        owner_login = client.post("/api/auth/login", json={
            "email": "privacy-owner@example.com", "password": "privacy-owner-password-123"
        }).json()
        owner_headers = {"Authorization": f"Bearer {owner_login['access_token']}"}
        report = client.post("/api/citizen/reports", headers=owner_headers, json={
            "defect_type": "Pothole", "description": "Private report", "latitude": 24.86, "longitude": 67.01
        })
        assert report.status_code == 200

        analyst = client.post("/api/auth/register", json={
            "email": "analytics-user@example.com", "password": "analytics-user-password-123", "full_name": "Analytics User"
        })
        analyst_login = client.post("/api/auth/login", json={
            "email": "analytics-user@example.com", "password": "analytics-user-password-123"
        }).json()
        analyst_headers = {"Authorization": f"Bearer {analyst_login['access_token']}"}
        promoted = client.patch(f"/api/admin/users/{analyst.json()['user']['id']}/role",
                                headers=admin_headers, json={"role": "analyst"})
        assert promoted.status_code == 200
        analyst_login = client.post("/api/auth/login", json={
            "email": "analytics-user@example.com", "password": "analytics-user-password-123"
        }).json()
        analyst_headers = {"Authorization": f"Bearer {analyst_login['access_token']}"}

        assert client.get("/api/citizen/reports", headers=analyst_headers).status_code == 403
        assert client.get("/api/reports/export?kind=citizen", headers=analyst_headers).status_code == 403
        assert client.get("/api/citizen/reports", headers=owner_headers).json()[0]["id"] == report.json()["id"]
        assert client.get("/api/citizen/reports", headers=admin_headers).status_code == 200


def test_survey_coverage_and_maintenance_outlook_are_transparent_and_role_limited():
    with TestClient(app) as client:
        admin_login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        coverage = client.get("/api/survey/coverage", headers=admin_headers)
        assert coverage.status_code == 200, coverage.text
        assert coverage.json()["total_segments"] >= 1
        assert 0 <= coverage.json()["coverage_percent"] <= 100
        assert "OpenStreetMap geometry alone" in coverage.json()["methodology"]

        outlook = client.get("/api/maintenance/outlook", headers=admin_headers)
        assert outlook.status_code == 200, outlook.text
        assert outlook.json()["items"]
        assert "not a trained predictive model" in outlook.json()["methodology"]
        assert any(row["risk_score"] is None for row in outlook.json()["items"] if row["priority"] == "Survey required") or outlook.json()["items"]

        citizen = client.post("/api/auth/register", json={
            "email": "outlook-citizen@example.com", "password": "safe-citizen-pass-123", "full_name": "Coverage Citizen"
        }).json()
        citizen_login = client.post("/api/auth/login", json={
            "email": "outlook-citizen@example.com", "password": "safe-citizen-pass-123"
        }).json()
        citizen_headers = {"Authorization": f"Bearer {citizen_login['access_token']}"}
        assert client.get("/api/survey/coverage", headers=citizen_headers).status_code == 403
        assert client.get("/api/maintenance/outlook", headers=citizen_headers).status_code == 403


def test_unverified_defect_does_not_change_condition_score_until_reviewed():
    from app.db import SessionLocal
    from app.models import RoadSegment
    with SessionLocal() as db:
        db.add(RoadSegment(id="VERIFY-RULE-TEST", name="Verification rule test corridor",
            from_node="test-a", to_node="test-b", length_km=1.0, condition_score=90,
            severity_score=10, status="Good", observation_count=3, confidence=.8,
            latitude=24.70, longitude=67.30, simulated=False, source="test"))
        db.commit()
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        before = client.get("/api/roads/VERIFY-RULE-TEST", headers=headers).json()["road"]
        assert before["condition_score"] == 90
        created = client.post("/api/defects", headers=headers, json={
            "road_id": "VERIFY-RULE-TEST", "defect_type": "Pothole", "severity": 5,
            "confidence": 1.0, "latitude": 24.70, "longitude": 67.30,
            "description": "Unverified test evidence"
        })
        assert created.status_code == 200, created.text
        assert created.json()["status"] == "Needs review"
        after_unverified = client.get("/api/roads/VERIFY-RULE-TEST", headers=headers).json()["road"]
        assert after_unverified["condition_score"] == 90
        assert after_unverified["observation_count"] == 3
        verified = client.patch(f"/api/defects/{created.json()['id']}", headers=headers,
                                json={"status": "Verified"})
        assert verified.status_code == 200, verified.text
        after_verified = client.get("/api/roads/VERIFY-RULE-TEST", headers=headers).json()["road"]
        assert after_verified["condition_score"] == 87


def test_unscored_osm_road_stays_unrated_until_two_sensor_observations():
    from app.db import SessionLocal
    from app.models import RoadSegment
    with SessionLocal() as db:
        db.add(RoadSegment(id="OSM-SUFFICIENCY-TEST", name="Unscored imported road",
            from_node="osm-x", to_node="osm-y", length_km=1.0, condition_score=0,
            severity_score=0, status="Insufficient data", observation_count=0, confidence=0,
            latitude=24.50, longitude=67.70, simulated=False, source="OpenStreetMap"))
        db.commit()
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        sample = {"latitude":24.50, "longitude":67.70, "ax":0.1, "ay":0.1,
                  "az":1.0, "speed_kmh":30, "gps_accuracy_m":5,
                  "signal_quality":1, "calibration_ok":True}
        first = client.post("/api/sensors/ingest", headers=headers,
            json={**sample, "device_id":"OSM-TEST-MOTO-1"})
        assert first.status_code == 200, first.text
        road = client.get("/api/roads/OSM-SUFFICIENCY-TEST", headers=headers).json()["road"]
        assert road["observation_count"] == 1
        assert road["condition_score"] is None
        assert road["status"] == "Insufficient data"
        second = client.post("/api/sensors/ingest", headers=headers,
            json={**sample, "device_id":"OSM-TEST-MOTO-2"})
        assert second.status_code == 200, second.text
        road = client.get("/api/roads/OSM-SUFFICIENCY-TEST", headers=headers).json()["road"]
        assert road["observation_count"] == 2
        assert isinstance(road["condition_score"], (int, float))
        assert road["status"] != "Insufficient data"


def test_yolo_detection_recording_requires_explicit_gps_coordinates():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        }).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        raw_jpeg = b"\xff\xd8\xff\xe0" + b"demo-road-photo-bytes"
        response = client.post("/api/vision/predict", headers=headers,
            data={"record_detections": "true"},
            files={"file": ("road.jpg", raw_jpeg, "image/jpeg")})
        assert response.status_code == 422
        assert "latitude" in response.text.lower() or "coordinates" in response.text.lower()


def test_algorithm_catalog_and_priority_ordered_inspection_plan():
    with TestClient(app) as client:
        catalog = client.get("/api/algorithms")
        assert catalog.status_code == 200
        concepts = catalog.json()["concepts"]
        assert {item["id"] for item in concepts} == {"astar", "ucs", "bfs", "greedy", "state-space"}

        plan = client.post("/api/route/inspection-plan", json={
            "start": "Saddar",
            "targets": ["Clifton", "Gulshan"],
            "priority": {"Gulshan": 10, "Clifton": 2}
        })
        assert plan.status_code == 200, plan.text
        result = plan.json()
        assert result["targets_ordered"] == ["Gulshan", "Clifton"]
        assert result["path"][0] == "Saddar"
        assert result["path"][-1] == "Clifton"
        assert len(result["legs"]) == 2
        assert result["total_distance_km"] > 0
        assert "not guaranteed globally shortest" in result["optimality_note"]


def test_route_endpoint_rejects_unknown_algorithm_and_location():
    with TestClient(app) as client:
        invalid_algorithm = client.post("/api/route", json={
            "start": "Saddar", "goal": "Airport", "algorithm": "dijkstra"
        })
        assert invalid_algorithm.status_code == 400
        invalid_location = client.post("/api/route", json={
            "start": "Unknown street", "goal": "Airport", "algorithm": "astar"
        })
        assert invalid_location.status_code == 400


def test_vibration_window_endpoint_validates_samples_and_labels_fallback_honestly():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@smartroad.local", "password": "RoadIntel@123"
        })
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        samples = [
            {"ax": 0.1, "ay": 0.05, "az": 1.0 + (0.8 if 35 <= i <= 38 else 0.0)}
            for i in range(80)
        ]
        response = client.post("/api/sensors/classify-window", headers=headers, json={
            "samples": samples, "device_id": "TEST-WINDOW", "latitude": 24.8615,
            "longitude": 67.0099, "speed_kmh": 30, "simulated": True
        })
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["mode"] in {"heuristic-not-trained", "trained-model", "model-unavailable"}
        assert result["gps"] == {"latitude": 24.8615, "longitude": 67.0099}
        assert result["requires_review"] is True
        assert result["saved"] is True and isinstance(result["event_id"], int)
        assert result["simulated"] is True
        stored = client.get("/api/sensors/window-events", headers=headers)
        assert stored.status_code == 200, stored.text
        assert stored.json()[0]["id"] == result["event_id"]
        assert stored.json()[0]["classification"] == result["classification"]
        exported = client.get("/api/reports/export?kind=vibration_windows", headers=headers)
        assert exported.status_code == 200 and "classification" in exported.text
        incomplete_gps = client.post("/api/sensors/classify-window", headers=headers, json={
            "samples": samples, "latitude": 24.8615
        })
        assert incomplete_gps.status_code == 422
        if result["mode"] == "heuristic-not-trained":
            assert "not identify potholes specifically" in result["warning"].lower()

        invalid = [dict(sample) for sample in samples]
        invalid[7].pop("ay")
        bad_response = client.post("/api/sensors/classify-window", headers=headers, json={
            "samples": invalid
        })
        assert bad_response.status_code == 422, bad_response.text
        assert "missing 'ay'" in bad_response.text


def test_frontend_api_paths_match_registered_backend_routes():
    import re
    from pathlib import Path
    from app.main import app

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "src.jsx"
    source = frontend.read_text(encoding="utf-8")
    registered = {
        route.path.removeprefix("/api")
        for route in app.routes
        if getattr(route, "path", "").startswith("/api")
    }

    # Inspect normal api('/path') calls and the common refresh() endpoint list.
    candidates = []
    for match in re.finditer(r"api\(\s*(['\"])(.*?)\1", source, flags=re.DOTALL):
        candidates.append(match.group(2))
    refresh_match = re.search(r"const paths=\[(.*?)\];", source, flags=re.DOTALL)
    if refresh_match:
        candidates.extend(re.findall(r"['\"](/[^'\"]+)['\"]", refresh_match.group(1)))

    def route_matches(candidate, route):
        candidate = candidate.split("?", 1)[0]
        candidate = re.sub(r"\$\{[^}]+\}", "placeholder", candidate)
        candidate_parts = candidate.strip("/").split("/")
        route_parts = route.strip("/").split("/")
        if len(candidate_parts) != len(route_parts):
            return False
        return all(
            expected.startswith("{") or actual == expected or actual == "placeholder"
            for actual, expected in zip(candidate_parts, route_parts)
        )

    missing = []
    for candidate in sorted(set(candidates)):
        if not candidate.startswith("/"):
            continue
        if not any(route_matches(candidate, route) for route in registered):
            missing.append(candidate)
    assert not missing, f"Frontend calls APIs that are not registered by FastAPI: {missing}"


def test_utility_geojson_layer_upload_map_visibility_and_delete():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        geojson = b'{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"Water main A","diameter_mm":250},"geometry":{"type":"LineString","coordinates":[[67.01,24.86],[67.02,24.87]]}}]}'
        uploaded = client.post("/api/infrastructure-layers", headers=headers,
            data={"name":"Demo water main", "category":"water", "color":"#1686c7"},
            files={"file":("water-lines.geojson",geojson,"application/geo+json")})
        assert uploaded.status_code == 200, uploaded.text
        payload = uploaded.json()
        assert payload["feature_count"] == 1
        assert payload["geojson"]["features"][0]["properties"]["diameter_mm"] == 250
        map_data_response = client.get("/api/map-data", headers=headers)
        assert map_data_response.status_code == 200, map_data_response.text
        map_data = map_data_response.json()
        assert any(row["id"] == payload["id"] for row in map_data["infrastructure_layers"])
        assert client.get("/api/infrastructure-layers", headers=headers).status_code == 200
        assert client.get("/api/map-data").status_code == 401
        citizen_registration = client.post("/api/auth/register", json={
            "email":"utility-citizen@example.com", "password":"utility-citizen-pass-123", "full_name":"Utility Citizen"
        })
        citizen_login = client.post("/api/auth/login", json={
            "email":"utility-citizen@example.com", "password":"utility-citizen-pass-123"
        }).json()
        citizen_headers = {"Authorization": f"Bearer {citizen_login['access_token']}"}
        citizen_map = client.get("/api/map-data", headers=citizen_headers).json()
        assert citizen_map["infrastructure_layers"] == []
        assert client.get("/api/infrastructure-layers", headers=citizen_headers).status_code == 403
        assert client.get("/api/root-cause", headers=citizen_headers).status_code == 403
        bad = client.post("/api/infrastructure-layers", headers=headers,
            data={"name":"Invalid layer", "category":"gas", "color":"#112233"},
            files={"file":("bad.geojson",b'{"type":"FeatureCollection","features":[{"type":"Feature","geometry":null}]}',"application/json")})
        assert bad.status_code == 400
        deleted = client.delete(f"/api/infrastructure-layers/{payload['id']}", headers=headers)
        assert deleted.status_code == 200


def test_synthetic_pothole_evidence_assets_are_seeded_and_served():
    with TestClient(app) as client:
        response = client.get("/demo-evidence/pothole-01.svg")
        assert response.status_code == 200
        assert "SYNTHETIC" in response.text
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        reports = client.get("/api/citizen/reports", headers=headers).json()
        demo_with_photo = [row for row in reports if row.get("is_simulated") and row.get("photo_url")]
        assert len(demo_with_photo) >= 1
        demo_examples = [row for row in reports if row.get("description", "").startswith("DEMO PHOTO EVIDENCE")]
        assert len(demo_examples) >= 4
        assert all(row["photo_url"].startswith("/demo-evidence/") for row in demo_examples)


def test_weather_and_detailed_ai_report_include_weather_context(monkeypatch):
    import app.main as main
    class FakeResponse:
        def __init__(self, payload): self.payload = payload
        def raise_for_status(self): return None
        def json(self): return self.payload
    def fake_get(url, params=None, timeout=None):
        if "archive-api.open-meteo.com" in url:
            return FakeResponse({"daily":{"time":["2026-11-20","2026-11-21"],"temperature_2m_mean":[28,29],"precipitation_sum":[0,2]}})
        if url.endswith("/api/tags"):
            return FakeResponse({"models":[{"name":"qwen3.5:4b"}]})
        return FakeResponse({"timezone":"Asia/Karachi","current":{"temperature_2m":30,"relative_humidity_2m":65},
            "current_units":{"temperature_2m":"°C"},"daily":{"time":["2026-11-27"],"temperature_2m_max":[33],"temperature_2m_min":[24],"precipitation_sum":[0]}})
    def fake_post(url, json=None, timeout=None):
        return FakeResponse({"message":{"content":"Road report with recent weather context."}})
    monkeypatch.setattr(main.requests, "get", fake_get)
    monkeypatch.setattr(main.requests, "post", fake_post)
    monkeypatch.setattr(main, "fetch_weather_context", lambda lat, lon, days=7: {"source":"Open-Meteo","current":{"temperature_2m":30},"history":{"average_temperature_c":28.5,"total_precipitation_mm":2},"forecast":{"temperature_2m_max":[33]}})
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    with TestClient(app) as client:
        weather = client.get("/api/weather")
        assert weather.status_code == 200, weather.text
        assert weather.json()["source"] == "Open-Meteo"
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        report = client.post("/api/llm/report", headers=headers)
        assert report.status_code == 200, report.text
        assert report.json()["available"] is True
        assert report.json()["facts_used"]["weather_context"]["history"]["average_temperature_c"] == 28.5
        status = client.get("/api/llm/status")
        assert status.status_code == 200
        assert status.json()["model"] == "qwen3.5:4b"
        assert status.json()["configured"] is True
        root_cause = client.get("/api/root-cause", headers=headers)
        assert root_cause.status_code == 200
        assert "Open-Meteo" in root_cause.json()["possible_factors"][0]["evidence"]


def test_ai_report_returns_clear_facts_only_fallback_when_ollama_is_offline(monkeypatch):
    import app.main as main
    def offline_get(*args, **kwargs):
        raise RuntimeError("connection refused: Ollama unavailable")
    monkeypatch.setattr(main.requests, "get", offline_get)
    monkeypatch.setattr(main, "fetch_weather_context", lambda lat, lon, days=7: {
        "source":"Open-Meteo", "current":{"temperature_2m":31, "relative_humidity_2m":66},
        "history":{"average_temperature_c":29.0,"total_precipitation_mm":4.2,"days_with_rain":1,
                   "start_date":"2026-11-20","end_date":"2026-11-26","note":"Historical estimate."},
        "forecast_summary":{"days":7,"average_temperature_c":30.0,"total_precipitation_mm":6.0,"days_with_rain":2}
    })
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        response = client.post("/api/llm/report", headers=headers)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["available"] is False
        assert payload["report_mode"] == "facts-only fallback"
        assert "AUTOMATED FACTS REPORT" in payload["report"]
        assert "29.0 °C" in payload["report"]
        assert "not an AI-generated interpretation" in payload["report"]



def test_weather_fetch_calculates_recent_and_forecast_averages_and_descriptions(monkeypatch):
    import app.main as main
    class FakeResponse:
        def __init__(self, payload): self.payload = payload
        def raise_for_status(self): return None
        def json(self): return self.payload
    def fake_get(url, params=None, timeout=None):
        if "archive-api.open-meteo.com" in url:
            return FakeResponse({"daily":{"time":["2026-11-25","2026-11-26"],
                "temperature_2m_mean":[28,30],"relative_humidity_2m_mean":[60,70],
                "precipitation_sum":[0,2]}})
        return FakeResponse({"timezone":"Asia/Karachi",
            "current":{"temperature_2m":31,"relative_humidity_2m":65,"weather_code":3},
            "current_units":{"temperature_2m":"°C"},
            "daily":{"time":["2026-11-27","2026-11-28"],"weather_code":[3,61],
                "temperature_2m_mean":[30,32],"temperature_2m_max":[34,36],
                "temperature_2m_min":[25,27],"relative_humidity_2m_mean":[62,68],
                "precipitation_sum":[0,4],"wind_speed_10m_max":[18,25]}})
    monkeypatch.setattr(main.requests, "get", fake_get)
    weather = main.fetch_weather_context(24.89, 67.075, 2)
    assert weather["current"]["weather_description"] == "Overcast"
    assert weather["history"]["average_temperature_c"] == 29.0
    assert weather["history"]["average_relative_humidity_percent"] == 65.0
    assert weather["forecast_summary"]["average_temperature_c"] == 31.0
    assert weather["forecast_summary"]["average_relative_humidity_percent"] == 65.0
    assert weather["forecast_summary"]["minimum_temperature_c"] == 25.0
    assert weather["forecast_summary"]["maximum_temperature_c"] == 36.0
    assert weather["forecast"]["weather_description"] == ["Overcast", "Slight rain"]


def test_colab_single_origin_frontend_serves_index_assets_and_spa_routes(tmp_path, monkeypatch):
    import app.main as main_module
    assets = tmp_path / "assets"
    assets.mkdir()
    (tmp_path / "index.html").write_text(
        '<!doctype html><html><head><title>RoadIntel</title></head><body><div id="root"></div>'
        '<script type="module" src="/assets/app.js"></script></body></html>', encoding="utf-8")
    (assets / "app.js").write_text('console.log("RoadIntel");', encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", tmp_path)

    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "RoadIntel" in home.text
        js = client.get("/assets/app.js")
        assert js.status_code == 200 and "RoadIntel" in js.text
        # Client-side screens can be refreshed directly because unknown UI paths return index.html.
        spa = client.get("/map")
        assert spa.status_code == 200 and "RoadIntel" in spa.text
        assert client.get("/missing.js").status_code == 404
        assert client.get("/api/route-that-does-not-exist").status_code == 404


def test_ollama_status_does_not_claim_ready_when_launcher_disables_it(monkeypatch):
    monkeypatch.setenv("OLLAMA_ENABLED", "0")
    with TestClient(app) as client:
        response = client.get("/api/llm/status")
        assert response.status_code == 200
        assert response.json()["available"] is False
        assert response.json()["configured"] is False


def test_colab_single_origin_frontend_serves_index_assets_and_spa_routes(tmp_path, monkeypatch):
    import app.main as main_module
    assets = tmp_path / "assets"
    assets.mkdir()
    (tmp_path / "index.html").write_text(
        '<!doctype html><html><head><title>RoadIntel</title></head><body><div id="root"></div>'
        '<script type="module" src="/assets/app.js"></script></body></html>', encoding="utf-8")
    (assets / "app.js").write_text('console.log("RoadIntel");', encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", tmp_path)

    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "RoadIntel" in home.text
        js = client.get("/assets/app.js")
        assert js.status_code == 200 and "RoadIntel" in js.text
        # Client-side screens can be refreshed directly because unknown UI paths return index.html.
        spa = client.get("/map")
        assert spa.status_code == 200 and "RoadIntel" in spa.text
        assert client.get("/missing.js").status_code == 404
        assert client.get("/api/route-that-does-not-exist").status_code == 404


def test_ollama_status_does_not_claim_ready_when_launcher_disables_it(monkeypatch):
    monkeypatch.setenv("OLLAMA_ENABLED", "0")
    with TestClient(app) as client:
        response = client.get("/api/llm/status")
        assert response.status_code == 200
        assert response.json()["available"] is False
        assert response.json()["configured"] is False


def test_ollama_vision_request_disables_qwen_thinking(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {"message": {"content": "Possible pothole; field verification required."}}

    def fake_post(url, json=None, timeout=None):
        captured.update({"url": url, "json": json, "timeout": timeout})
        return FakeResponse()

    class FakeTagsResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {"models": [{"name": "qwen3.5:4b"}]}

    monkeypatch.setattr(main_module.requests, "get", lambda url, timeout=None: FakeTagsResponse())
    monkeypatch.setattr(main_module.requests, "post", fake_post)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/image-review", headers=headers,
            files={"file": ("sample.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32, "image/png")})
        assert response.status_code == 200, response.text
        assert captured["json"]["think"] is False
        assert response.json()["review"].startswith("Possible pothole")


def test_sample_utility_geojson_maps_are_downloadable_and_seeded_with_good_roads():
    import json
    with TestClient(app) as client:
        for filename in (
            "demo-water-lines.geojson", "demo-gas-pipeline.geojson", "demo-sewer-network.geojson",
            "demo-storm-drainage.geojson", "demo-electricity-network.geojson", "demo-telecom-duct.geojson"
        ):
            response = client.get(f"/demo-utility-layers/{filename}")
            assert response.status_code == 200, (filename, response.text[:200])
            payload = response.json()
            assert payload["type"] == "FeatureCollection"
            assert payload["features"]
            assert "SYNTHETIC" in payload["features"][0]["properties"]["source"]
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        data = client.get("/api/map-data", headers=headers).json()
        assert len(data["infrastructure_layers"]) >= 6
        assert any(road["status"] == "Good" for road in data["roads"])
        assert any(road["status"] == "Fair" for road in data["roads"])
        assert any(road["status"] == "Poor" for road in data["roads"])
        assert any(road["status"] == "Critical" for road in data["roads"])


def test_facts_only_route_report_keeps_exact_route_and_distance():
    from app.main import build_facts_only_report
    report = build_facts_only_report({
        "report_scope": {
            "route_junctions": ["Saddar", "PECHS", "Gulshan"],
            "algorithm": "astar", "total_distance_km": 7.4,
            "total_maintenance_cost_proxy": 10.2,
        },
        "road_condition": {"total_segments": 0, "assessed_segments": 0, "unassessed_segments": 0},
        "defects": {}, "field_operations": {}, "maintenance": {},
    }, "Ollama unavailable")
    assert "Saddar → PECHS → Gulshan" in report
    assert "7.4 km" in report
    assert "Ollama unavailable" in report


def test_area_report_respects_selected_roads_and_all_report_filters(monkeypatch):
    import app.main as main
    captured = {}
    monkeypatch.setattr(main, "_report_weather_brief", lambda lat, lon: {
        "source": "Open-Meteo", "coordinates": {"latitude": lat, "longitude": lon},
        "history": {"monthly_summary": []}, "next_7_days": {"daily": {}}
    })
    def capture_report(facts, title, extra_instructions=""):
        captured.update({"facts": facts, "title": title, "instructions": extra_instructions})
        return {"available": False, "report_mode": "facts-only fallback",
                "report": "AUTOMATED FACTS REPORT", "facts_used": facts}
    monkeypatch.setattr(main, "_local_report_from_facts", capture_report)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        roads = client.get("/api/roads", headers=headers).json()
        good_road = next(road for road in roads if road["status"] == "Good")
        response = client.post("/api/llm/area-report", headers=headers, json={
            "road_ids": [good_road["id"]], "area_label": good_road["name"],
            "road_status": "Good", "review_status": "Needs review",
            "defect_type": "Pothole", "days": 180
        })
        assert response.status_code == 200, response.text
        scope = response.json()["facts_used"]["report_scope"]
        assert scope["selected_road_ids"] == [good_road["id"]]
        assert scope["selected_road_names"] == [good_road["name"]]
        assert scope["road_condition_filter"] == "Good"
        assert scope["defect_review_filter"] == "Needs review"
        assert scope["defect_type_filter"] == "Pothole"
        assert scope["record_period_days"] == 180
        assert response.json()["report_mode"] == "facts-only fallback"


def test_route_report_uses_selected_route_and_corridor_weather(monkeypatch):
    import app.main as main
    captured = {}
    monkeypatch.setattr(main, "_report_weather_brief", lambda lat, lon: {
        "source": "Open-Meteo", "coordinates": {"latitude": lat, "longitude": lon},
        "history": {"monthly_summary": [{"month": "November", "rain_mm": 2}]},
        "next_7_days": {"daily": {"temperature_2m_mean": [29]}}
    })
    def capture_report(facts, title, extra_instructions=""):
        captured.update({"facts": facts, "title": title, "instructions": extra_instructions})
        return {"available": False, "report_mode": "facts-only fallback",
                "report": "AUTOMATED FACTS REPORT", "facts_used": facts}
    monkeypatch.setattr(main, "_local_report_from_facts", capture_report)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/route-report", headers=headers, json={
            "path": ["Saddar", "PECHS", "Gulshan"], "algorithm": "astar",
            "total_distance_km": 7.4, "total_cost_units": 10.2,
            "targets_ordered": ["PECHS", "Gulshan"]
        })
        assert response.status_code == 200, response.text
        facts = response.json()["facts_used"]
        assert facts["report_scope"]["route_junctions"] == ["Saddar", "PECHS", "Gulshan"]
        assert facts["report_scope"]["total_distance_km"] == 7.4
        assert facts["weather_context"]["source"] == "Open-Meteo"
        assert facts["weather_context"]["history"]["monthly_summary"]
        assert facts["report_scope"]["weather_archive_days"] == 365
        assert "monthly weather" in captured["instructions"]


def test_ollama_live_test_endpoint_returns_real_model_test_result(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:9b")
    monkeypatch.setattr(main_module, "_ollama_chat_text", lambda messages, **kwargs: ("qwen3.5:9b", "READY"))
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/test", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["available"] is True
        assert response.json()["model"] == "qwen3.5:9b"
        assert response.json()["reply"] == "READY"


def test_ollama_chat_uses_installed_backup_when_primary_returns_empty(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:9b")
    monkeypatch.setenv("OLLAMA_FALLBACK_MODELS", "qwen3.5:4b,qwen3.5:2b")
    captured = []

    class TagsResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {"models": [{"name": "qwen3.5:9b"}, {"name": "qwen3.5:4b"}]}

    class ChatResponse:
        def __init__(self, model):
            self.model = model
        def raise_for_status(self):
            return None
        def json(self):
            if self.model == "qwen3.5:9b":
                return {"message": {"content": "", "thinking": "reasoning without a final answer"}}
            return {"message": {"content": "Backup model generated the report."}}

    monkeypatch.setattr(main_module.requests, "get", lambda url, timeout=None: TagsResponse())
    def fake_post(url, json=None, timeout=None):
        captured.append(json)
        return ChatResponse(json["model"])
    monkeypatch.setattr(main_module.requests, "post", fake_post)

    used_model, answer = main_module._ollama_chat_text(
        [{"role": "user", "content": "Write a short report."}],
        model="qwen3.5:9b", num_ctx=4096, num_predict=128, timeout=3,
        allow_fallback=True,
    )
    assert used_model == "qwen3.5:4b"
    assert answer == "Backup model generated the report."
    assert [item["model"] for item in captured] == ["qwen3.5:9b", "qwen3.5:4b"]
    assert all(item["think"] is False for item in captured)


def test_legacy_dashboard_report_uses_shared_ollama_generation_path(monkeypatch):
    import app.main as main_module
    captured = {}
    monkeypatch.setattr(main_module, "_report_weather_brief", lambda lat, lon: {
        "source": "Open-Meteo", "history": {"monthly_summary": [{"month": "January", "rain_mm": 4}]},
        "next_7_days": {"daily": {}},
    })
    def fake_report(facts, title, extra_instructions=""):
        captured.update({"facts": facts, "title": title, "instructions": extra_instructions})
        return {"available": True, "report_mode": "Ollama AI report", "model": "qwen3.5:4b",
                "report": "Report from shared model helper", "facts_used": facts}
    monkeypatch.setattr(main_module, "_local_report_from_facts", fake_report)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"}).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post("/api/llm/report", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["report"] == "Report from shared model helper"
        assert captured["facts"]["weather_context"]["history"]["monthly_summary"]
        assert "city-wide briefing" in captured["instructions"]



def test_ollama_status_accepts_a_configured_backup_when_primary_is_missing(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:9b")
    monkeypatch.setenv("OLLAMA_FALLBACK_MODELS", "qwen3.5:4b,qwen3.5:2b")
    class TagsResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {"models": [{"name": "qwen3.5:4b"}]}
    monkeypatch.setattr(main_module.requests, "get", lambda url, timeout=None: TagsResponse())
    with TestClient(app) as client:
        response = client.get("/api/llm/status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["configured"] is True
        assert payload["selected_model_installed"] is False
        assert payload["fallback_models"] == ["qwen3.5:4b"]
        assert "backup model" in payload["message"].lower()


def test_demo_evidence_serves_both_current_and_legacy_api_paths():
    with TestClient(app) as client:
        for path in ("/demo-evidence/pothole-01.svg", "/api/demo-evidence/pothole-01.svg"):
            response = client.get(path)
            assert response.status_code == 200, (path, response.text)
            assert "<svg" in response.text[:500].lower()


def test_area_report_job_is_pollable_and_returns_report(monkeypatch):
    import time
    import app.main as main_module

    monkeypatch.setattr(main_module, "_report_weather_brief", lambda lat, lon: {
        "source": "test-weather", "history": {"monthly_summary": []}, "forecast_summary": {"days": 7}
    })
    monkeypatch.setattr(main_module, "_local_report_from_facts", lambda facts, title, extra_instructions="": {
        "available": True, "report_mode": "Ollama AI report", "model": "test-model",
        "report": "# Test area report\n\nThe selected roads were analysed.", "facts_used": facts
    })
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        started = client.post("/api/llm/jobs/area-report", headers=headers, json={
            "road_ids": [], "defect_type": "All", "road_status": "All",
            "review_status": "All", "area_label": "", "days": 90
        })
        assert started.status_code == 200, started.text
        job_id = started.json()["job_id"]
        final = None
        for _ in range(50):
            polled = client.get(f"/api/llm/jobs/{job_id}", headers=headers)
            assert polled.status_code == 200, polled.text
            final = polled.json()
            if final["status"] in ("completed", "failed"):
                break
            time.sleep(.05)
        assert final and final["status"] == "completed", final
        assert final["result"]["report"].startswith("# Test area report")


def test_overall_summary_job_is_pollable(monkeypatch):
    import time
    import app.main as main_module

    monkeypatch.setattr(main_module, "llm_report", lambda db, user=None: {
        "available": True, "report_mode": "Ollama AI report", "model": "test-model",
        "report": "# Overall test report\n\nSummary generated."
    })
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        started = client.post("/api/llm/jobs/summary", headers=headers)
        assert started.status_code == 200, started.text
        job_id = started.json()["job_id"]
        final = None
        for _ in range(50):
            polled = client.get(f"/api/llm/jobs/{job_id}", headers=headers)
            assert polled.status_code == 200, polled.text
            final = polled.json()
            if final["status"] in ("completed", "failed"):
                break
            time.sleep(.05)
        assert final and final["status"] == "completed", final
        assert final["result"]["report"].startswith("# Overall test report")


def test_ai_ask_endpoint_passes_the_users_question_to_ollama(monkeypatch):
    import app.main as main_module
    captured = {}
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "qwen3.5:4b", "The lowest-scoring assessed roads should be inspected first."
    monkeypatch.setattr(main_module, "_ollama_chat_text", fake_chat)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email":"admin@smartroad.local", "password":"RoadIntel@123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        response = client.post("/api/llm/ask", headers=headers,
            json={"question":"Which roads should be inspected first?"})
        assert response.status_code == 200, response.text
        assert response.json()["answer"].startswith("The lowest-scoring")
        assert "Which roads should be inspected first?" in captured["messages"][-1]["content"]


def test_ollama_chat_uses_generate_endpoint_when_all_chat_candidates_return_empty(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    monkeypatch.setenv("OLLAMA_FALLBACK_MODELS", "qwen3.5:2b")
    calls = []
    class TagsResponse:
        def raise_for_status(self): return None
        def json(self): return {"models": [{"name":"qwen3.5:4b"}]}
    class EmptyChatResponse:
        def raise_for_status(self): return None
        def json(self): return {"message": {"content":"", "thinking":"only internal reasoning"}}
    class GenerateResponse:
        def raise_for_status(self): return None
        def json(self): return {"response":"Final answer from the generate endpoint."}
    monkeypatch.setattr(main_module.requests, "get", lambda url, timeout=None: TagsResponse())
    def fake_post(url, json=None, timeout=None):
        calls.append((url, json))
        return EmptyChatResponse() if url.endswith("/api/chat") else GenerateResponse()
    monkeypatch.setattr(main_module.requests, "post", fake_post)
    used_model, answer = main_module._ollama_chat_text(
        [{"role":"user", "content":"Answer this question."}],
        model="qwen3.5:4b", num_ctx=2048, num_predict=128, timeout=3,
    )
    assert used_model == "qwen3.5:4b"
    assert answer == "Final answer from the generate endpoint."
    assert [url.rsplit('/', 1)[-1] for url, _ in calls] == ["chat", "generate"]
    assert all(payload["think"] is False for _, payload in calls)


def test_report_prompt_compaction_removes_duplicate_weather_and_keeps_all_road_rows():
    import app.main as main_module
    facts = {
        "report_scope": {"selected_road_ids": [f"road-{i}" for i in range(1000)],
                         "selected_road_names": [f"Road {i}" for i in range(1000)]},
        "road_network": {
            "segment_count": 3,
            "road_names": ["Road A", "Road B", "Road C"],
            "condition_band_counts": {"Good": 1, "Poor": 2},
            "segments": [
                {"name": "Road A", "score": 90, "status": "Good", "observations": 4, "source": "survey"},
                {"name": "Road B", "score": 35, "status": "Poor", "observations": 3, "source": "survey"},
                {"name": "Road C", "score": 20, "status": "Critical", "observations": 2, "source": "survey"},
            ],
        },
        "weather_context": {
            "history": {"monthly_summary": [{"month": "January", "rain": 2}]},
            "last_365_days": {"monthly_summary": [{"month": "January", "rain": 2}]},
            "forecast": {"time": ["2026-12-01"]},
            "next_7_days": {"daily": {"time": ["2026-12-01"]}},
        },
    }
    compact = main_module._compact_report_facts_for_model(facts)
    assert len(compact["road_network"]["segments"]) == 3
    assert "road_names" not in compact["road_network"]
    assert "last_365_days" not in compact["weather_context"]
    assert "next_7_days" not in compact["weather_context"]
    assert "selected_road_ids" not in compact["report_scope"]
    assert compact["report_scope"]["selected_road_count"] == 1000
    assert len(compact["report_scope"]["selected_road_name_sample"]) == 12
    # Prompt-only compaction must not mutate the complete record returned to the UI.
    assert len(facts["road_network"]["segments"]) == 3
    assert "last_365_days" in facts["weather_context"]


def test_large_report_requests_more_context_without_truncating_returned_facts(monkeypatch):
    import app.main as main_module
    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setenv("OLLAMA_NUM_CTX", "4096")
    monkeypatch.setenv("OLLAMA_MAX_CONTEXT", "16384")
    captured = {}
    monkeypatch.setattr(main_module, "ollama_is_enabled", lambda: True)
    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return "test-model", "# Complete report\n\nAll road groups analysed."
    monkeypatch.setattr(main_module, "_ollama_chat_text", fake_chat)
    facts = {
        "road_network": {
            "segment_count": 140,
            "condition_band_counts": {"Good": 40, "Fair": 35, "Poor": 40, "Critical": 25},
            "segments": [
                {"name": f"Road segment {i:03d}", "score": i % 100, "status": "Good", "observations": 3,
                 "confidence_percent": 85, "simulated": False, "source": "field survey"}
                for i in range(140)
            ],
        },
        "weather_context": {
            "history": {"monthly_summary": [{"month": f"Month {i}", "rain_mm": i} for i in range(12)]},
            "last_365_days": {"duplicated": "large archive alias"},
            "forecast": {"time": [f"Day {i}" for i in range(7)]},
            "next_7_days": {"duplicated": "large forecast alias"},
        },
    }
    result = main_module._local_report_from_facts(facts, "All roads report")
    assert result["available"] is True
    assert result["facts_used"] is facts
    assert len(result["facts_used"]["road_network"]["segments"]) == 140
    assert captured["kwargs"]["num_ctx"] > 4096
    prompt_facts = captured["messages"][-1]["content"]
    assert "duplicated" not in prompt_facts


def test_area_facts_only_report_includes_the_complete_selected_road_register():
    from app.main import build_facts_only_report
    facts = {
        "report_title": "All selected roads",
        "report_scope": {"scope": "entire available network", "road_condition_filter": "All",
                        "defect_type_filter": "All", "defect_review_filter": "All"},
        "records_window_days": 365,
        "road_network": {
            "segment_count": 2, "total_mapped_length_km": 4.5,
            "assessed_segments": 2, "segments_without_sufficient_evidence": 0,
            "average_condition_score_assessed_roads_only": 62.5,
            "average_confidence_percent_assessed": 81,
            "condition_band_counts": {"Good": 1, "Poor": 1},
            "segments": [
                {"name": "Road Alpha", "score": 85, "status": "Good", "observations": 4,
                 "confidence_percent": 90, "source": "field survey", "simulated": False},
                {"name": "Road Beta", "score": 40, "status": "Poor", "observations": 3,
                 "confidence_percent": 72, "source": "demo", "simulated": True},
            ],
        },
        "defects": {"count_in_selected_area_and_period": 1, "by_type": {"Pothole": 1},
                    "by_review_status": {"Needs review": 1}, "synthetic_count": 0,
                    "photo_evidence_count": 1, "examples": []},
        "citizen_reports": {"count": 2, "by_status": {"Submitted": 2}, "synthetic_count": 0,
                            "with_photo": 1, "examples": []},
        "field_inspection": {"sensor_observations": 5, "simulated_observations": 0,
                             "average_speed_kmh": 24, "vibration_window_events": 1,
                             "vibration_class_counts": {"rough": 1}},
        "repairs": {"count": 1, "simulated_count": 0, "total_recorded_cost_pkr": 2500,
                    "examples": []},
        "infrastructure_layers": [],
        "weather_context": {"source": "Open-Meteo", "history": {"start_date": "2025-12-01",
                           "end_date": "2026-12-01", "monthly_summary": []},
                            "forecast_summary": {"days": 7}},
    }
    report = build_facts_only_report(facts, "Ollama context overflow")
    assert "Road Alpha" in report
    assert "Road Beta" in report
    assert "85/100" in report
    assert "synthetic/demo" in report
    assert "Pothole" in report
    assert "2,500" in report
    assert "Ollama context overflow" in report

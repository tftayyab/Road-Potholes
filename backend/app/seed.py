import json, os, random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy.orm import Session
from .models import (User, RoadSegment, Defect, CitizenReport, Repair, Device,
                     SensorObservation, SensorWindowEvent, InfrastructureLayer)
from .security import hash_password
from .graph import G


def seed_database(db: Session):
    """Seed demo data only when the launcher has confirmed that the database is empty."""
    if os.getenv("SKIP_DEMO_SEED", "0").strip() == "1":
        print("Existing database data detected; automatic demo seeding is disabled.")
        return
    admin_email = os.getenv("ADMIN_EMAIL", "admin@smartroad.local").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "RoadIntel@123")
    admin = db.query(User).filter(User.email == admin_email).first()
    if not admin:
        db.add(User(email=admin_email, full_name=os.getenv("ADMIN_NAME", "Demo Administrator"),
                    password_hash=hash_password(admin_password), role="super_admin"))
    elif os.getenv("ROTATE_ADMIN_PASSWORD", "0") == "1":
        admin.password_hash = hash_password(admin_password)
        admin.role = "super_admin"

    random.seed(42)
    now = datetime.now(timezone.utc)
    for i, (a, b, data) in enumerate(G.edges(data=True), 1):
        road_id = data.get("road_id", f"DEMO-{i:03d}")
        score = float(data.get("condition", random.randint(38, 94)))
        band = ("Good" if score >= 80 else "Fair" if score >= 60 else "Poor" if score >= 35 else "Critical")
        existing = db.get(RoadSegment, road_id)
        pa, pb = G.nodes[a]["pos"], G.nodes[b]["pos"]
        mid_lat, mid_lon = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
        if existing:
            # Refresh only our own demo records after the demonstration graph is improved.
            # Imported OSM and user-created road records remain untouched.
            if existing.simulated and existing.source == "Simulated Karachi demonstration network":
                existing.condition_score = score
                existing.severity_score = round(100 - score, 1)
                existing.status = band
                existing.observation_count = max(existing.observation_count, 6 + (i * 7) % 19)
                existing.confidence = max(existing.confidence, round(.68 + (i % 6) * .045, 2))
                existing.deterioration_per_month = round(((i % 7) - 2) * .18, 2)
                if not existing.last_surveyed:
                    existing.last_surveyed = now - timedelta(days=(i * 3) % 45)
            continue
        if data.get("source") == "OpenStreetMap":
            score, count, confidence = None, 0, 0.0
            band, simulated, source, surveyed, trend = "Insufficient data", False, "OpenStreetMap", None, 0.0
        else:
            count = 6 + (i * 7) % 19
            confidence = round(.68 + (i % 6) * .045, 2)
            simulated, source = True, "Simulated Karachi demonstration network"
            surveyed, trend = now - timedelta(days=(i * 3) % 45), round(((i % 7) - 2) * .18, 2)
        db.add(RoadSegment(id=road_id, name=data.get("road_name", f"{a} – {b} corridor"),
            from_node=str(a), to_node=str(b), length_km=float(data.get("length_km", 1)),
            condition_score=score if score is not None else 0.0,
            severity_score=round(100-score, 1) if score is not None else 0.0,
            status=band, observation_count=count, confidence=confidence, latitude=mid_lat, longitude=mid_lon,
            last_surveyed=surveyed, deterioration_per_month=trend, simulated=simulated, source=source))
    db.flush()

    roads = db.query(RoadSegment).all()
    demo_roads = sorted([r for r in roads if r.simulated and r.source == "Simulated Karachi demonstration network"], key=lambda r:r.id)

    # Fill out the defect register with a mix of review states and severity bands.
    types = ["Pothole", "Longitudinal crack", "Transverse crack", "Alligator cracking",
             "Rough surface", "Raised manhole", "Uneven road", "Road settlement"]
    statuses = ["Needs review", "Needs review", "Verified", "Assigned for repair", "Resolved"]
    demo_defects = db.query(Defect).filter(Defect.simulated.is_(True)).all()
    existing_road_defect_ids = {d.road_id for d in demo_defects if d.road_id}
    target_defects = min(28, len(demo_roads))
    for i, road in enumerate(demo_roads):
        if len(demo_defects) >= target_defects:
            break
        if road.id in existing_road_defect_ids:
            continue
        defect_type = types[i % len(types)]
        photo = f"/demo-evidence/pothole-{(i % 4) + 1:02d}.svg" if defect_type == "Pothole" else None
        db.add(Defect(road_id=road.id, defect_type=defect_type, severity=(i % 5) + 1,
            confidence=round(.62 + (i % 5) * .065, 2), source="synthetic sensor / field demo",
            status=statuses[i % len(statuses)], latitude=road.latitude + ((i % 3)-1)*.00025,
            longitude=road.longitude + ((i % 4)-2)*.00018,
            description="SYNTHETIC DEMONSTRATION RECORD. This location and condition are illustrative; inspect the real road before taking action.",
            simulated=True, image_url=photo, created_at=now-timedelta(days=(i*3)%120)))
        demo_defects.append(True)
        existing_road_defect_ids.add(road.id)
    db.flush()

    # Add a broader synthetic citizen-report inbox, including attached illustrative evidence.
    demo_reports = db.query(CitizenReport).filter(CitizenReport.is_simulated.is_(True)).all()
    report_target = min(12, max(8, len(demo_roads)//3 + 2))
    report_types = ["Pothole", "Pothole", "Longitudinal crack", "Flooding / water accumulation",
                    "Raised manhole", "Rough surface", "Uneven road", "Road settlement", "Transverse crack",
                    "Pothole", "Pothole", "Pothole"]
    report_states = ["Submitted", "Under review", "Submitted", "Submitted", "Verified", "Under review",
                     "Assigned for inspection", "Submitted", "Verified", "Submitted", "Under review", "Submitted"]
    for i in range(len(demo_reports), report_target):
        if not demo_roads:
            break
        road = demo_roads[i % len(demo_roads)]
        report_type = report_types[i % len(report_types)]
        photo = f"/demo-evidence/pothole-{(i % 4) + 1:02d}.svg" if report_type == "Pothole" else None
        description_prefix = "DEMO PHOTO EVIDENCE" if photo else "DEMO REPORT"
        report = CitizenReport(defect_type=report_type,
            description=f"{description_prefix}: Synthetic {report_type.lower()} example near {road.name}. Not submitted by a real resident; the attached illustration is not a street photograph. Field verification is required.",
            latitude=road.latitude + (i % 4)*.00013, longitude=road.longitude - (i % 3)*.00011,
            photo_url=photo, status=report_states[i % len(report_states)], is_simulated=True,
            created_at=now-timedelta(days=(i*5)%90))
        db.add(report)
        demo_reports.append(report)

    # Keep at least four citizen-inbox evidence examples available on older databases too.
    photo_examples = [r for r in demo_reports if r.photo_url and r.photo_url.startswith("/demo-evidence/")]
    for i in range(max(0, 4-len(photo_examples))):
        if not demo_roads:
            break
        road = demo_roads[(i + 2) % len(demo_roads)]
        report = CitizenReport(defect_type="Pothole",
            description=f"DEMO PHOTO EVIDENCE: Synthetic pothole example near {road.name}. The attached SVG is an illustrative graphic, not a real street photograph or resident submission.",
            latitude=road.latitude + (i + 1)*.00009, longitude=road.longitude - (i + 1)*.00007,
            photo_url=f"/demo-evidence/pothole-{(i % 4) + 1:02d}.svg", status="Submitted",
            is_simulated=True, created_at=now-timedelta(days=12 + i*7))
        db.add(report)
        photo_examples.append(report)
        demo_reports.append(report)

    # Add realistic-looking but explicitly synthetic sensor samples for dashboard workflows.
    simulated_observations = db.query(SensorObservation).filter(SensorObservation.simulated.is_(True)).count()
    observation_target = 80
    for i in range(simulated_observations, observation_target):
        if not demo_roads:
            break
        road = demo_roads[i % len(demo_roads)]
        impact = (i % 11 == 0)
        db.add(SensorObservation(device_id=f"MOTO-{(i%4)+1:03d}", road_id=road.id,
            latitude=road.latitude + random.uniform(-.00015,.00015), longitude=road.longitude + random.uniform(-.00015,.00015),
            ax=round(random.uniform(-.45,.45) + (1.0 if impact else 0), 4),
            ay=round(random.uniform(-.4,.4), 4), az=round(1.0 + random.uniform(-.25,.25) + (1.8 if impact else 0), 4),
            speed_kmh=round(random.uniform(18,55),1), gps_accuracy_m=round(random.uniform(4,18),1),
            signal_quality=round(random.uniform(.82,.99),2), calibration_ok=True,
            event_strength=round(random.uniform(.12,.4)+(1.4 if impact else 0),3),
            classification=("Pothole-like impact (demo)" if impact else "Normal / low vibration (demo)"),
            confidence=round(random.uniform(.58,.84),2), simulated=True,
            observed_at=now-timedelta(hours=(i*5)%720)))

    simulated_events = db.query(SensorWindowEvent).filter(SensorWindowEvent.simulated.is_(True)).count()
    event_classes = ["Pothole", "Normal road", "Speed breaker", "Rough road", "Manhole impact"]
    for i in range(simulated_events, 25):
        if not demo_roads:
            break
        road = demo_roads[(i*3) % len(demo_roads)]
        label = event_classes[i % len(event_classes)]
        db.add(SensorWindowEvent(device_id=f"MOTO-{(i%4)+1:03d}", latitude=road.latitude,
            longitude=road.longitude, speed_kmh=round(20+(i*7)%40,1), classification=label,
            confidence=round(.56+(i%5)*.07,2), mode="synthetic-demo-not-trained",
            features={"rms":round(.15+(i%7)*.13,3),"peak":round(.35+(i%6)*.31,3),
                      "variance":round(.02+(i%4)*.035,3),"kurtosis":round(2.2+(i%5)*.8,2)},
            probabilities={label:round(.56+(i%5)*.07,2)}, simulated=True, requires_review=True,
            created_at=now-timedelta(days=(i*4)%60)))

    # More than one motorcycle, with only demonstration devices marked as simulated.
    known_devices = {d.id for d in db.query(Device).all()}
    demo_devices = [
        ("MOTO-001", "North Zone Survey Motorcycle", "KHI-M-001", "active"),
        ("MOTO-002", "South Zone Survey Motorcycle", "KHI-M-002", "active"),
        ("MOTO-003", "East Zone Survey Motorcycle", "KHI-M-003", "maintenance"),
        ("MOTO-004", "Central Zone Survey Motorcycle", "KHI-M-004", "active"),
        ("MOTO-005", "West Zone Survey Motorcycle", "KHI-M-005", "active"),
    ]
    for device_id, name, motorcycle, status in demo_devices:
        if device_id not in known_devices:
            db.add(Device(id=device_id, name=name, motorcycle_id=motorcycle, status=status,
                          last_seen=now-timedelta(hours=(int(device_id[-3:])%8)), simulated=True))

    # Seed six repair records on existing demo segments, with different before/after scores.
    demo_repairs = db.query(Repair).filter(Repair.simulated.is_(True)).all()
    repaired_ids = {r.road_id for r in demo_repairs}
    for i, road in enumerate(demo_roads):
        if len(demo_repairs) >= 6:
            break
        if road.id in repaired_ids:
            continue
        before = max(15, min(85, road.condition_score - (8 + i%12)))
        after = max(before + 5, min(92, road.condition_score + 3))
        db.add(Repair(road_id=road.id, repair_type=["Pothole patching", "Crack sealing", "Surface levelling"][i%3],
            department="Example Municipal Works Unit", contractor="Demo Contractor (synthetic)",
            cost_pkr=float(45000 + i*18500), before_score=before, after_score=after,
            notes="Synthetic repair history for demonstration only; not a verified public-works record.",
            repaired_at=now-timedelta(days=(i*12)+4), simulated=True))
        demo_repairs.append(True)
        repaired_ids.add(road.id)

    # Add sample utility layers to the database so the map overlay is populated on first run.
    utility_examples = [
        ("DEMO • Gulshan water distribution", "water", "#1686c7", [
            [[67.072,24.925],[67.079,24.929],[67.087,24.927],[67.094,24.932]],
            [[67.079,24.929],[67.078,24.918],[67.087,24.912]]]),
        ("DEMO • PECHS gas pipeline", "gas", "#d18b35", [
            [[67.060,24.872],[67.068,24.875],[67.075,24.879],[67.083,24.878]],
            [[67.068,24.875],[67.069,24.865],[67.076,24.861]]]),
        ("DEMO • Korangi storm drainage", "drainage", "#169b83", [
            [[67.112,24.812],[67.121,24.815],[67.130,24.817],[67.138,24.820]],
            [[67.121,24.815],[67.123,24.805],[67.132,24.801]]]),
        ("DEMO • North Nazimabad sewer network", "sewer", "#8a68b1", [
            [[67.028,24.947],[67.036,24.951],[67.044,24.949],[67.052,24.953]],
            [[67.036,24.951],[67.034,24.941],[67.043,24.936]]]),
        ("DEMO • Shahrah-e-Faisal electricity route", "electricity", "#d6a72c", [
            [[67.064,24.861],[67.076,24.866],[67.090,24.872],[67.105,24.878]],
            [[67.090,24.872],[67.094,24.885],[67.102,24.894]]]),
        ("DEMO • Gulistan-e-Jauhar telecom duct", "telecom", "#7765c7", [
            [[67.101,24.908],[67.111,24.913],[67.122,24.917],[67.134,24.921]],
            [[67.111,24.913],[67.108,24.925],[67.117,24.932]]]),
    ]
    existing_layer_names = {layer.name for layer in db.query(InfrastructureLayer).all()}
    for name, category, color, lines in utility_examples:
        if name in existing_layer_names:
            continue
        features = [{"type":"Feature", "properties":{"name":f"{category.title()} demo line {i+1}",
                    "asset_id":f"DEMO-{category.upper()}-{i+1:02d}", "source":"SYNTHETIC DEMONSTRATION ONLY"},
                    "geometry":{"type":"LineString", "coordinates":line}} for i,line in enumerate(lines)]
        db.add(InfrastructureLayer(name=name, category=category, color=color,
            geojson={"type":"FeatureCollection","features":features}, source_filename="seeded-demo.geojson",
            feature_count=len(features), created_by="system demo seed"))

    db.commit()

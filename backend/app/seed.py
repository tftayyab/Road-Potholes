import random, os
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from .models import User, RoadSegment, Defect, CitizenReport, Repair, Device
from .security import hash_password
from .graph import G


def seed_database(db: Session):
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
    for i, (a, b, data) in enumerate(G.edges(data=True), 1):
        road_id = data.get("road_id", f"DEMO-{i:03d}")
        if db.get(RoadSegment, road_id):
            continue
        pa, pb = G.nodes[a]["pos"], G.nodes[b]["pos"]
        mid_lat, mid_lon = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
        if data.get("source") == "OpenStreetMap":
            # Imported street geometry is not road-condition evidence. Start unscored.
            status_score, count, confidence, band = 0.0, 0, 0.0, "Insufficient data"
            simulated, source, surveyed, trend = False, "OpenStreetMap", None, 0.0
        else:
            status_score = float(data.get("condition", random.randint(38, 94)))
            count, confidence = random.randint(3, 24), round(random.uniform(.62, .95), 2)
            band = ("Good" if status_score >= 80 else "Fair" if status_score >= 60 else "Poor" if status_score >= 35 else "Critical")
            simulated, source = True, "Simulated Karachi demonstration network"
            surveyed, trend = datetime.now(timezone.utc)-timedelta(days=random.randint(0, 35)), round(random.uniform(-.5, 2.2), 2)
        db.add(RoadSegment(id=road_id, name=data.get("road_name", f"{a} – {b} corridor"),
            from_node=str(a), to_node=str(b), length_km=float(data.get("length_km", 1)),
            condition_score=status_score, severity_score=round(100-status_score, 1) if count else 0,
            status=band, observation_count=count, confidence=confidence, latitude=mid_lat, longitude=mid_lon,
            last_surveyed=surveyed, deterioration_per_month=trend, simulated=simulated, source=source))
    db.flush()
    roads = db.query(RoadSegment).all()
    demo_roads = [r for r in roads if r.simulated]
    defect_count = db.query(Defect).count()
    if defect_count == 0 and demo_roads:
        types = ["Pothole", "Longitudinal crack", "Transverse crack", "Alligator cracking", "Rough surface", "Raised manhole"]
        for i, road in enumerate(demo_roads[:11]):
            db.add(Defect(road_id=road.id, defect_type=types[i % len(types)], severity=(i % 4)+1,
                confidence=round(.60 + (i % 4)*.08, 2), source="sensor-supported", status="Needs review",
                latitude=road.latitude + random.uniform(-.0007,.0007), longitude=road.longitude + random.uniform(-.0007,.0007),
                description="Synthetic demonstration record. Field verification is required.", simulated=True,
                image_url=(f"/demo-evidence/pothole-{(i % 4) + 1:02d}.svg" if types[i % len(types)] == "Pothole" else None),
                created_at=datetime.now(timezone.utc)-timedelta(days=i*2)))
    if db.query(Device).count() == 0:
        db.add_all([
            Device(id="MOTO-001", name="North Zone Survey Motorcycle", motorcycle_id="KHI-M-001", status="active", last_seen=datetime.now(timezone.utc), simulated=True),
            Device(id="MOTO-002", name="South Zone Survey Motorcycle", motorcycle_id="KHI-M-002", status="active", last_seen=datetime.now(timezone.utc)-timedelta(hours=2), simulated=True),
            Device(id="MOTO-003", name="East Zone Survey Motorcycle", motorcycle_id="KHI-M-003", status="maintenance", last_seen=datetime.now(timezone.utc)-timedelta(days=3), simulated=True),
        ])
    if db.query(CitizenReport).count() == 0 and demo_roads:
        road = demo_roads[0]
        db.add(CitizenReport(defect_type="Pothole", description="Demonstration citizen report; verify in field.",
            latitude=road.latitude, longitude=road.longitude, status="Submitted", is_simulated=True,
            photo_url="/demo-evidence/pothole-01.svg"))
    # Attach clearly labelled synthetic evidence illustrations to demo pothole records.
    # These SVGs are generated in-code and are NOT real street photographs.
    demo_potholes = db.query(Defect).filter(Defect.simulated.is_(True), Defect.defect_type == "Pothole").all()
    for index, defect in enumerate(demo_potholes):
        if not defect.image_url:
            defect.image_url = f"/demo-evidence/pothole-{(index % 4) + 1:02d}.svg"
    demo_reports = db.query(CitizenReport).filter(CitizenReport.is_simulated.is_(True)).order_by(CitizenReport.id).all()
    for index, report in enumerate(demo_reports):
        if report.defect_type.lower() == "pothole" and not report.photo_url:
            report.photo_url = f"/demo-evidence/pothole-{(index % 4) + 1:02d}.svg"
    existing_demo_photo_reports = [r for r in demo_reports if r.description.startswith("DEMO PHOTO EVIDENCE")]
    if demo_roads:
        for i in range(len(existing_demo_photo_reports), 4):
            road = demo_roads[i % len(demo_roads)]
            db.add(CitizenReport(defect_type="Pothole",
                description=f"DEMO PHOTO EVIDENCE {i+1}: Synthetic sample showing a pothole report with attached illustrative evidence. This is not a real resident report or real street photograph; field verification is required.",
                latitude=road.latitude + (i * 0.00012), longitude=road.longitude - (i * 0.00010),
                photo_url=f"/demo-evidence/pothole-{(i % 4) + 1:02d}.svg", status="Submitted", is_simulated=True))
    if db.query(Repair).count() == 0 and demo_roads:
        road = next((r for r in demo_roads if r.status in ("Good", "Fair")), demo_roads[0])
        db.add(Repair(road_id=road.id, repair_type="Patch repair", department="Demo Works Department",
            contractor="Example Contractor (simulated)", cost_pkr=125000, before_score=52, after_score=78,
            notes="Synthetic example only; not an actual municipal repair record.", simulated=True))
    db.commit()

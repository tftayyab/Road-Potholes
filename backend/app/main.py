from __future__ import annotations
import csv, io, json, math, os, random, re, secrets, tempfile
from functools import lru_cache
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Optional
from pathlib import Path
import sys
import requests
import networkx as nx
try:
    from dotenv import load_dotenv
except ImportError:  # Optional in minimal local test environments; installed from requirements.txt
    def load_dotenv(*args, **kwargs):
        return False
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import func, inspect, text
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from .db import Base, engine, get_db, SessionLocal
from .models import User, RoadSegment, Defect, SensorObservation, SensorWindowEvent, CitizenReport, Repair, IgnoreRule, Device, AuditLog, NetworkSnapshot
from .security import hash_password, verify_password, create_token, current_user, optional_current_user, require_roles
from .graph import G, ALGORITHMS, calculate_route, graph_payload, import_osm_karachi, load_graph_cache, load_graph_payload
from .scoring import condition_band, observation_confidence, classify_vibration, update_condition
from .seed import seed_database
from .vibration_ml import predict_window

def ensure_schema_extensions():
    """Small forward-only migration for databases created by early prototype versions."""
    inspector = inspect(engine)
    if "citizen_reports" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("citizen_reports")}
        if "reporter_user_id" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE citizen_reports ADD COLUMN reporter_user_id INTEGER REFERENCES users(id)"))


@asynccontextmanager
async def lifespan(application: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_extensions()
    load_graph_cache()
    with SessionLocal() as db:
        # The managed database keeps an imported OSM network available after a Colab VM restarts.
        snapshot = db.get(NetworkSnapshot, "active")
        if snapshot and snapshot.payload:
            load_graph_payload(snapshot.payload)
        seed_database(db)
    yield


app = FastAPI(title="Smart Road Intelligence System", version="2.0.0",
              description="Karachi-first road survey, maintenance intelligence and teaching algorithms.", lifespan=lifespan)
# API authentication uses Bearer headers, not cookies; wildcard origins therefore do not need credentials.
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
                   allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


# ---------- Schemas ----------
class LoginIn(BaseModel):
    email: str
    password: str

class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=10)
    full_name: str = Field(min_length=2, max_length=120)

class RouteIn(BaseModel):
    start: str
    goal: str
    algorithm: str = "astar"

class InspectionPlanIn(BaseModel):
    start: str
    targets: list[str] = Field(min_length=1, max_length=12)
    priority: dict[str, float] = Field(default_factory=dict)

class DefectIn(BaseModel):
    road_id: Optional[str] = None
    defect_type: str = Field(min_length=2, max_length=80)
    severity: int = Field(ge=1, le=5)
    confidence: float = Field(ge=0, le=1)
    source: str = "manual"
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    description: str = ""
    image_url: Optional[str] = None

class DefectUpdate(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(Needs review|Verified|Assigned for repair|Resolved|Rejected|Ignored by location rule)$")
    severity: Optional[int] = Field(default=None, ge=1, le=5)
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    verified_by: Optional[str] = None
    description: Optional[str] = None

class VibrationWindowIn(BaseModel):
    samples: list[dict] = Field(min_length=20, max_length=2000)
    device_id: str = Field(default="window-test", min_length=2, max_length=100)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    speed_kmh: float = Field(default=0, ge=0, le=250)
    simulated: bool = False

class SensorIn(BaseModel):
    device_id: str = Field(min_length=2, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    ax: float = Field(ge=-50, le=50); ay: float = Field(ge=-50, le=50); az: float = Field(ge=-50, le=50)
    speed_kmh: float = Field(default=0, ge=0, le=250)
    gps_accuracy_m: float = Field(default=10, ge=0, le=1000)
    signal_quality: float = Field(default=1, ge=0, le=1)
    calibration_ok: bool = True
    observed_at: Optional[datetime] = None
    simulated: bool = False

class CitizenIn(BaseModel):
    defect_type: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=2000)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    photo_url: Optional[str] = Field(default=None, max_length=500)

class StatusIn(BaseModel):
    status: str
    note: str = ""

class RepairIn(BaseModel):
    road_id: str
    repair_type: str
    department: str = "Unspecified"
    contractor: str = "Unspecified"
    cost_pkr: float = Field(default=0, ge=0)
    before_score: float = Field(ge=0, le=100)
    after_score: Optional[float] = Field(default=None, ge=0, le=100)
    notes: str = ""

class IgnoreIn(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_m: float = Field(default=30, gt=0, le=5000)
    category: str
    reason: str = Field(min_length=5, max_length=1000)
    expires_at: Optional[datetime] = None

class DeviceIn(BaseModel):
    id: str
    name: str
    motorcycle_id: str = "Not assigned"
    firmware: str = "unknown"

class RoleUpdate(BaseModel):
    role: str = Field(pattern="^(citizen|analyst|inspector|official)$")


# ---------- Helpers ----------
def dt_iso(value):
    return value.isoformat() if value else None


UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(Path(__file__).resolve().parent.parent / "uploads"))).resolve()

def write_audit(db: Session, user: User | None, action: str, entity_type: str = "system",
                entity_id: str | int | None = None, details: dict | None = None):
    """Append a concise audit event in the same database transaction as its action."""
    db.add(AuditLog(actor_user_id=user.id if user else None,
                    actor_email=user.email if user else "system", action=action,
                    entity_type=entity_type, entity_id=str(entity_id) if entity_id is not None else None,
                    details=details or {}))


def valid_image_signature(raw: bytes, declared_type: str) -> bool:
    """Check basic file signatures so a renamed text/script file is not passed to a model."""
    signatures = {
        "image/jpeg": raw.startswith(b"\xff\xd8\xff"),
        "image/png": raw.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": len(raw) >= 12 and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP",
    }
    return signatures.get(declared_type, False)


def road_dict(road: RoadSegment):
    return {"id": road.id, "name": road.name, "from_node": road.from_node, "to_node": road.to_node,
            "length_km": road.length_km, "condition_score": None if road.status == "Insufficient data" or road.observation_count < 2 else road.condition_score,
            "severity_score": road.severity_score, "status": road.status,
            "observation_count": road.observation_count, "confidence": road.confidence,
            "latitude": road.latitude, "longitude": road.longitude,
            "last_surveyed": dt_iso(road.last_surveyed), "deterioration_per_month": road.deterioration_per_month,
            "simulated": road.simulated, "source": road.source}


def defect_dict(d: Defect):
    return {"id": d.id, "road_id": d.road_id, "defect_type": d.defect_type, "severity": d.severity,
            "confidence": d.confidence, "source": d.source, "status": d.status,
            "latitude": d.latitude, "longitude": d.longitude, "description": d.description,
            "image_url": d.image_url, "verified_by": d.verified_by, "simulated": d.simulated,
            "created_at": dt_iso(d.created_at)}


def distance_m(lat1, lon1, lat2, lon2):
    radius = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2-lat1), math.radians(lon2-lon1)
    h = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return radius * 2 * math.asin(math.sqrt(h))


def nearest_road(db: Session, lat: float, lon: float):
    roads = db.query(RoadSegment).all()
    if not roads: return None
    return min(roads, key=lambda r: distance_m(lat, lon, r.latitude, r.longitude))


def ignored_rule(db: Session, lat: float, lon: float, category: str):
    now = datetime.now(timezone.utc)
    rules = db.query(IgnoreRule).filter(IgnoreRule.active.is_(True), IgnoreRule.category.in_([category, "All"])).all()
    for rule in rules:
        starts = rule.starts_at.replace(tzinfo=timezone.utc) if rule.starts_at and rule.starts_at.tzinfo is None else rule.starts_at
        expires = rule.expires_at.replace(tzinfo=timezone.utc) if rule.expires_at and rule.expires_at.tzinfo is None else rule.expires_at
        if starts and starts > now:
            continue
        if expires and expires < now:
            continue
        if distance_m(lat, lon, rule.latitude, rule.longitude) <= rule.radius_m:
            return rule
    return None


def sync_road_score(road: RoadSegment, db: Session):
    # Sessions deliberately disable autoflush for predictable batching; flush status
    # changes first so this query sees a just-verified defect in the same transaction.
    db.flush()
    # A location rule suppresses the matched event from triage scoring without deleting raw observations.
    # Only field-verified defects contribute to the assessed condition score.
    # Citizen submissions and AI/sensor anomalies remain visible in triage until a
    # qualified reviewer verifies them; they must not silently become official scores.
    defects = db.query(Defect).filter(Defect.road_id == road.id,
                                  Defect.status.in_(["Verified", "Assigned for repair"])).all()
    if not defects:
        # Do not invent a new baseline when defects are rejected or ignored. Keep prior
        # sensor-derived condition evidence and only refresh the data-sufficiency band.
        road.status = condition_band(road.condition_score, road.observation_count)
        return
    weighted = sum(d.severity * d.confidence for d in defects)
    penalty = min(75.0, weighted * 2.6)
    road.condition_score = round(max(0, 100 - penalty), 1)
    road.severity_score = round(100-road.condition_score, 1)
    road.status = condition_band(road.condition_score, road.observation_count)
    road.confidence = round(sum(d.confidence for d in defects)/len(defects), 2)


# ---------- Health / authentication ----------
@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {"ok": True, "service": "Smart Road Intelligence API", "version": app.version,
            "database": "connected", "graph_nodes": G.number_of_nodes(), "graph_edges": G.number_of_edges(),
            "graph_source": graph_payload().get("source"), "road_records": db.query(RoadSegment).count()}


@app.post("/api/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email).first()
    if not user or not user.active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    write_audit(db, user, "auth.login", "user", user.id, {"role": user.role})
    db.commit()
    return {"access_token": create_token(user), "token_type": "bearer",
            "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}}


@app.post("/api/auth/register")
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=email, full_name=payload.full_name.strip(), password_hash=hash_password(payload.password), role="citizen")
    db.add(user); db.flush()
    write_audit(db, user, "auth.register", "user", user.id, {"role": user.role})
    db.commit(); db.refresh(user)
    return {"message": "Account created", "user": {"id": user.id, "email": user.email, "role": user.role}}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}


# ---------- Dashboard and map ----------
@app.get("/api/summary")
def summary(db: Session = Depends(get_db)):
    roads = db.query(RoadSegment).all()
    defects = db.query(Defect).all()
    status_counts = {name: sum(1 for r in roads if r.status == name) for name in ["Good", "Fair", "Poor", "Critical", "Insufficient data"]}
    return {"segments": len(roads), "critical": status_counts["Critical"], "poor": status_counts["Poor"],
            "fair": status_counts["Fair"], "good": status_counts["Good"],
            "observations": db.query(SensorObservation).count(), "defects": len(defects),
            "open_defects": sum(1 for d in defects if d.status not in ("Resolved", "Rejected")),
            "citizen_reports": db.query(CitizenReport).count(), "repairs": db.query(Repair).count(),
            "avg_condition": round(sum(r.condition_score for r in roads if r.observation_count >= 2) / max(1, sum(1 for r in roads if r.observation_count >= 2))) if any(r.observation_count >= 2 for r in roads) else None,
            "insufficient_data": status_counts["Insufficient data"],
            "simulated_records": sum(1 for r in roads if r.simulated) + sum(1 for d in defects if d.simulated),
            "source_note": "Starter records are synthetic and must not be presented as verified municipal survey data."}


@app.get("/api/roads")
def list_roads(search: str = "", status: str = "", db: Session = Depends(get_db)):
    query = db.query(RoadSegment)
    if search:
        query = query.filter(RoadSegment.name.ilike(f"%{search}%"))
    if status and status != "All": query = query.filter(RoadSegment.status == status)
    return [road_dict(r) for r in query.order_by(RoadSegment.name).all()]


@app.get("/api/roads/{road_id}")
def road_detail(road_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    road = db.get(RoadSegment, road_id)
    if not road: raise HTTPException(404, "Road segment not found")
    defects = db.query(Defect).filter(Defect.road_id == road_id).order_by(Defect.created_at.desc()).all()
    repairs = db.query(Repair).filter(Repair.road_id == road_id).order_by(Repair.repaired_at.desc()).all()
    observations = db.query(SensorObservation).filter(SensorObservation.road_id == road_id).order_by(SensorObservation.observed_at.desc()).limit(30).all()
    return {"road": road_dict(road), "defects": [defect_dict(d) for d in defects],
            "repairs": [{"id": r.id, "repair_type": r.repair_type, "department": r.department,
                         "contractor": r.contractor, "cost_pkr": r.cost_pkr, "before_score": r.before_score,
                         "after_score": r.after_score, "notes": r.notes, "repaired_at": dt_iso(r.repaired_at), "simulated": r.simulated} for r in repairs],
            "observations": [{"id": o.id, "device_id": o.device_id, "event_strength": o.event_strength,
                              "classification": o.classification, "confidence": o.confidence,
                              "observed_at": dt_iso(o.observed_at), "simulated": o.simulated} for o in observations]}


@app.get("/api/map-data")
def map_data(db: Session = Depends(get_db)):
    graph = graph_payload()
    graph["roads"] = [road_dict(r) for r in db.query(RoadSegment).all()]
    graph["defects"] = [defect_dict(d) for d in db.query(Defect).filter(Defect.status != "Rejected").all()]
    graph["source_note"] = "Road graph is a simulated demonstration unless the OSM import is run. Defect markers are synthetic or user-submitted as labelled."
    return graph


@app.get("/api/algorithms")
def algorithms():
    return {"concepts": [
        {"id": "astar", "name": "A* Search", "formula": "f(n) = g(n) + h(n)", "objective": "Inspection route minimizing distance on the current weighted graph.", "optimality": "Optimal with non-negative costs and an admissible heuristic."},
        {"id": "ucs", "name": "Uniform Cost Search", "formula": "Expand smallest g(n)", "objective": "Lowest total maintenance-cost proxy.", "optimality": "Optimal for non-negative edge costs."},
        {"id": "bfs", "name": "Breadth-First Search", "formula": "FIFO queue by depth", "objective": "Explore nearby connected roads / fewest road links.", "optimality": "Minimum number of hops, not minimum travel distance."},
        {"id": "greedy", "name": "Greedy Best-First", "formula": "Priority = h(n)", "objective": "Quick heuristic-based inspection direction.", "optimality": "Not guaranteed to be optimal."},
        {"id": "state-space", "name": "State-Space Representation", "formula": "S = (V, E, state, cost)", "objective": "Road junctions as states; roads as actions with location, cost and condition."}
    ]}


@app.post("/api/route")
def route(payload: RouteIn):
    try:
        result = calculate_route(payload.start, payload.goal, payload.algorithm)
        result["graph_source"] = graph_payload().get("source")
        result["teaching_steps"] = {"expanded_count": len(result.get("explored", [])),
             "frontier_or_explored": result.get("explored", []),
             "note": "Explored sequence is returned for classroom visualization; exact internal queue order can vary with tie-breaking."}
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
        raise HTTPException(status_code=404, detail="No connected route exists between these locations") from exc


@app.post("/api/route/inspection-plan")
def inspection_plan(payload: InspectionPlanIn):
    if payload.start not in G: raise HTTPException(400, "Start location is not in the current road graph")
    missing = [n for n in payload.targets if n not in G]
    if missing: raise HTTPException(400, f"Unknown inspection targets: {', '.join(missing)}")
    # Explicit priority-first mission: targets are ordered by supplied urgency (high to low),
    # and each leg uses A*. This is a practical heuristic, not a globally optimal TSP solver.
    targets = sorted(dict.fromkeys(payload.targets), key=lambda n: payload.priority.get(n, 0), reverse=True)
    current = payload.start; full_path = [current]; legs = []; explored = []; total_km = total_cost = 0.0
    for target in targets:
        leg = calculate_route(current, target, "astar")
        legs.append(leg); explored.extend(leg.get("explored", []))
        full_path.extend(leg["path"][1:]); total_km += leg["total_distance_km"]; total_cost += leg["total_cost_units"]
        current = target
    return {"algorithm": "priority-ordered A* inspection mission", "path": full_path,
            "targets_ordered": targets, "legs": legs, "explored": list(dict.fromkeys(explored)),
            "total_distance_km": round(total_km, 3), "total_cost_units": round(total_cost, 3),
            "optimality_note": "Each leg uses A*. Target order follows supplied priority, so the full multi-stop mission is a heuristic and is not guaranteed globally shortest."}


@app.post("/api/network/import-osm")
def network_import(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official"))):
    try:
        result = import_osm_karachi()
        snapshot_payload = graph_payload()
        snapshot = db.get(NetworkSnapshot, "active")
        if snapshot:
            snapshot.source = "OpenStreetMap"; snapshot.payload = snapshot_payload
            snapshot.created_at = datetime.now(timezone.utc)
        else:
            db.add(NetworkSnapshot(id="active", source="OpenStreetMap", payload=snapshot_payload))
        # Persist imported OSM edges as road-segment records. New OSM segments begin with
        # insufficient condition evidence instead of inventing a quality score.
        for edge in graph_payload()["edges"]:
            road_id = edge.get("road_id")
            if not road_id or db.get(RoadSegment, road_id):
                continue
            db.add(RoadSegment(id=road_id, name=str(edge.get("road_name") or "OSM road")[:180],
                from_node=str(edge["from"]), to_node=str(edge["to"]), length_km=edge["length_km"],
                condition_score=0, severity_score=0, status="Insufficient data", observation_count=0,
                confidence=0, latitude=edge["latitude"], longitude=edge["longitude"],
                deterioration_per_month=0, simulated=False, source="OpenStreetMap"))
        write_audit(db, user, "network.osm_imported", "road_network", "karachi", result)
        db.commit()
        return {"ok": True, **result, "message": "Karachi driving network loaded from OpenStreetMap via OSMnx. New edges have no condition score until surveyed."}
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, str(exc)) from exc


# ---------- Defects ----------
@app.get("/api/defects")
def defects_list(status: str = "", defect_type: str = "", source: str = "", db: Session = Depends(get_db)):
    query = db.query(Defect)
    if status and status != "All": query = query.filter(Defect.status == status)
    if defect_type and defect_type != "All": query = query.filter(Defect.defect_type == defect_type)
    if source and source != "All": query = query.filter(Defect.source == source)
    return [defect_dict(d) for d in query.order_by(Defect.created_at.desc()).all()]


@app.post("/api/defects")
def add_defect(payload: DefectIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    if payload.road_id and not db.get(RoadSegment, payload.road_id):
        raise HTTPException(404, "Road segment does not exist")
    rule = ignored_rule(db, payload.latitude, payload.longitude, payload.defect_type)
    status = "Ignored by location rule" if rule else "Needs review"
    defect = Defect(**payload.model_dump(), status=status, simulated=False)
    db.add(defect); db.flush()
    write_audit(db, user, "defect.created", "defect", defect.id, {"type": defect.defect_type, "status": status, "road_id": defect.road_id})
    if payload.road_id:
        # An unverified defect record is not itself a completed road survey.
        # Keep it in triage without inflating the segment's observation count.
        road = db.get(RoadSegment, payload.road_id)
        sync_road_score(road, db)
    db.commit(); db.refresh(defect)
    return defect_dict(defect)


@app.patch("/api/defects/{defect_id}")
def update_defect(defect_id: int, payload: DefectUpdate, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    defect = db.get(Defect, defect_id)
    if not defect: raise HTTPException(404, "Defect not found")
    for key, value in payload.model_dump(exclude_unset=True).items(): setattr(defect, key, value)
    if defect.status == "Verified":
        defect.verified_by = defect.verified_by or user.email
        defect.source = "field-verified"
    if defect.road_id:
        road = db.get(RoadSegment, defect.road_id); sync_road_score(road, db)
    write_audit(db, user, "defect.updated", "defect", defect.id, {"status": defect.status})
    db.commit(); db.refresh(defect)
    return defect_dict(defect)


# ---------- Motorcycle sensor ingestion ----------
@app.post("/api/sensors/ingest")
def ingest_sensor(payload: SensorIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    road = nearest_road(db, payload.latitude, payload.longitude)
    if road and distance_m(payload.latitude, payload.longitude, road.latitude, road.longitude) > 1000:
        road = None
    strength, classification = classify_vibration(payload.ax, payload.ay, payload.az, payload.speed_kmh)
    existing_devices = 0
    if road:
        existing_devices = db.query(func.count(func.distinct(SensorObservation.device_id))).filter(SensorObservation.road_id == road.id).scalar() or 0
        already_seen = db.query(SensorObservation.id).filter(SensorObservation.road_id == road.id,
                        SensorObservation.device_id == payload.device_id).first() is not None
        device_observations = existing_devices if already_seen else existing_devices + 1
    else:
        device_observations = 1
    confidence = observation_confidence(payload.gps_accuracy_m, payload.signal_quality, payload.calibration_ok, device_observations)
    obs = SensorObservation(device_id=payload.device_id, road_id=road.id if road else None,
        latitude=payload.latitude, longitude=payload.longitude, ax=payload.ax, ay=payload.ay, az=payload.az,
        speed_kmh=payload.speed_kmh, gps_accuracy_m=payload.gps_accuracy_m, signal_quality=payload.signal_quality,
        calibration_ok=payload.calibration_ok, event_strength=strength, classification=classification,
        confidence=confidence, simulated=payload.simulated, observed_at=payload.observed_at or datetime.now(timezone.utc))
    db.add(obs); db.flush()
    created_defect = None
    if road:
        # An imported OSM segment has no condition evidence. Initialise an explicitly
        # provisional 100-point baseline on its first sensor reading; the API still
        # hides the score until two observations have been collected.
        if road.observation_count == 0 and road.status == "Insufficient data":
            road.condition_score = 100.0
            road.severity_score = 0.0
        road.observation_count += 1; road.last_surveyed = obs.observed_at
        road.confidence = max(road.confidence, confidence)
        if strength >= .9 and payload.speed_kmh >= 5:
            # Accelerometer-only samples are stored as generic vibration anomalies, not labelled as potholes.
            rule = ignored_rule(db, payload.latitude, payload.longitude, "Vibration anomaly")
            d = Defect(road_id=road.id, defect_type="Vibration anomaly — verify cause", severity=2 if strength < 2 else 3,
                confidence=confidence, source="sensor-supported", status="Ignored by location rule" if rule else "Needs review",
                latitude=payload.latitude, longitude=payload.longitude,
                description=f"Accelerometer anomaly strength {strength}. Possible bumps, potholes, crossings or other causes; field check required.",
                simulated=payload.simulated)
            db.add(d); db.flush(); created_defect = defect_dict(d)
        ignored_impact = strength >= .9 and payload.speed_kmh >= 5 and ignored_rule(db, payload.latitude, payload.longitude, "Vibration anomaly") is not None
        if not ignored_impact and payload.speed_kmh >= 5:
            road.condition_score = update_condition(road.condition_score, strength, confidence, road.observation_count)
        road.severity_score = round(100-road.condition_score, 1)
        road.status = condition_band(road.condition_score, road.observation_count)
    db.commit(); db.refresh(obs)
    return {"observation_id": obs.id, "road_id": obs.road_id, "event_strength": strength,
            "classification": classification, "confidence": confidence, "defect_created": created_defect,
            "warning": "One accelerometer sample cannot reliably identify a pothole or determine causation."}


@app.post("/api/sensors/simulate")
def simulate_sensors(count: int = Query(default=20, ge=1, le=500), db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    roads = db.query(RoadSegment).all()
    if not roads: raise HTTPException(503, "No road segments available")
    randomizer = random.Random()
    created, anomalies = 0, 0
    for i in range(count):
        road = randomizer.choice(roads)
        ax, ay = randomizer.uniform(-.35,.35), randomizer.uniform(-.35,.35)
        az = randomizer.uniform(.75,1.35) if randomizer.random() < .72 else randomizer.uniform(2.1,3.1)
        strength, label = classify_vibration(ax, ay, az, randomizer.uniform(15,65))
        previous = db.query(SensorObservation).filter(SensorObservation.device_id == "SIM-MOTO-01").count()
        confidence = observation_confidence(randomizer.uniform(4,18), randomizer.uniform(.78,1), True, previous+1)
        if road.observation_count == 0 and road.status == "Insufficient data":
            road.condition_score = 100.0
            road.severity_score = 0.0
        obs = SensorObservation(device_id="SIM-MOTO-01", road_id=road.id, latitude=road.latitude+randomizer.uniform(-.0003,.0003),
            longitude=road.longitude+randomizer.uniform(-.0003,.0003), ax=ax, ay=ay, az=az,
            speed_kmh=randomizer.uniform(15,65), gps_accuracy_m=10, signal_quality=.9,
            calibration_ok=True, event_strength=strength, classification=label, confidence=confidence, simulated=True)
        db.add(obs); road.observation_count += 1; road.last_surveyed = datetime.now(timezone.utc)
        road.confidence = max(road.confidence, confidence)
        if strength >= .9 and obs.speed_kmh >= 5:
            rule = ignored_rule(db, obs.latitude, obs.longitude, "Vibration anomaly")
            db.add(Defect(road_id=road.id, defect_type="Vibration anomaly — verify cause", severity=2 if strength < 2 else 3,
                confidence=confidence, source="sensor-supported", status="Ignored by location rule" if rule else "Needs review",
                latitude=obs.latitude, longitude=obs.longitude,
                description=f"Simulated accelerometer anomaly ({strength}); not a confirmed pothole.", simulated=True))
            anomalies += 1
        ignored_impact = strength >= .9 and obs.speed_kmh >= 5 and ignored_rule(db, obs.latitude, obs.longitude, "Vibration anomaly") is not None
        if not ignored_impact and obs.speed_kmh >= 5:
            road.condition_score = update_condition(road.condition_score, strength, confidence, road.observation_count)
        road.severity_score = round(100-road.condition_score, 1)
        road.status = condition_band(road.condition_score, road.observation_count)
        created += 1
    write_audit(db, user, "sensors.simulated", "sensor_batch", "SIM-MOTO-01", {"created": created, "anomalies": anomalies})
    db.commit()
    return {"created": created, "anomalies": anomalies, "device_id": "SIM-MOTO-01", "simulated": True}


@app.get("/api/sensors/observations")
def sensor_observations(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    rows = db.query(SensorObservation).order_by(SensorObservation.observed_at.desc()).limit(limit).all()
    return [{"id": o.id, "device_id": o.device_id, "road_id": o.road_id,
             "latitude": o.latitude, "longitude": o.longitude, "ax": o.ax, "ay": o.ay, "az": o.az,
             "speed_kmh": o.speed_kmh, "event_strength": o.event_strength, "classification": o.classification,
             "confidence": o.confidence, "simulated": o.simulated, "observed_at": dt_iso(o.observed_at)} for o in rows]


# ---------- Window-based vibration classifier ----------
@app.post("/api/sensors/classify-window")
def classify_vibration_window(payload: VibrationWindowIn, db: Session = Depends(get_db),
                              user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    if (payload.latitude is None) != (payload.longitude is None):
        raise HTTPException(422, "Provide both latitude and longitude, or leave both empty.")
    try:
        result = predict_window(payload.samples)
    except ValueError as e:
        raise HTTPException(422, str(e))

    # Persist the model output and its provenance. A vibration event is not
    # automatically converted into a pothole or an official defect record.
    event = SensorWindowEvent(
        device_id=payload.device_id, latitude=payload.latitude, longitude=payload.longitude,
        speed_kmh=payload.speed_kmh, classification=result["classification"],
        confidence=result.get("confidence"), mode=result["mode"],
        features=result.get("features", {}), probabilities=result.get("probabilities"),
        simulated=payload.simulated, requires_review=True
    )
    db.add(event)
    db.flush()
    write_audit(db, user, "sensor.window_classified", "sensor_window_event", event.id,
                {"device_id": payload.device_id, "classification": event.classification,
                 "mode": event.mode, "simulated": payload.simulated})
    db.commit()
    db.refresh(event)
    result.update({
        "event_id": event.id, "saved": True,
        "gps": {"latitude": payload.latitude, "longitude": payload.longitude},
        "speed_kmh": payload.speed_kmh, "device_id": payload.device_id,
        "simulated": payload.simulated, "requires_review": True,
        "created_at": dt_iso(event.created_at)
    })
    return result


@app.get("/api/sensors/window-events")
def sensor_window_events(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db),
                         user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    rows = db.query(SensorWindowEvent).order_by(SensorWindowEvent.created_at.desc()).limit(limit).all()
    return [{
        "id": row.id, "device_id": row.device_id,
        "latitude": row.latitude, "longitude": row.longitude, "speed_kmh": row.speed_kmh,
        "classification": row.classification, "confidence": row.confidence,
        "mode": row.mode, "features": row.features, "probabilities": row.probabilities,
        "simulated": row.simulated, "requires_review": row.requires_review,
        "created_at": dt_iso(row.created_at)
    } for row in rows]


# ---------- Secure citizen photo storage ----------
@app.post("/api/citizen/photos/upload")
def upload_citizen_photo(file: UploadFile = File(...), user: User = Depends(current_user)):
    allowed = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
    if file.content_type not in allowed:
        raise HTTPException(415, "Upload a JPEG, PNG or WebP image")
    raw = file.file.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(413, "Photo exceeds the 8 MB limit")
    if not valid_image_signature(raw, file.content_type):
        raise HTTPException(415, "The uploaded file contents do not match its image type")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{secrets.token_hex(16)}.{allowed[file.content_type]}"
    destination = (UPLOAD_DIR / filename).resolve()
    if destination.parent != UPLOAD_DIR:
        raise HTTPException(400, "Invalid upload path")
    destination.write_bytes(raw)
    return {"photo_url": f"/citizen/photos/{filename}", "size_bytes": len(raw),
            "message": "Photo uploaded. It will remain private to its reporter and authorised staff."}


@app.get("/api/citizen/photos/{filename}")
def get_citizen_photo(filename: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|png|webp)", filename):
        raise HTTPException(404, "Photo not found")
    photo_url = f"/citizen/photos/{filename}"
    report = db.query(CitizenReport).filter(CitizenReport.photo_url == photo_url).first()
    if not report:
        raise HTTPException(404, "Photo not found")
    if user.role == "citizen":
        if report.reporter_user_id != user.id:
            raise HTTPException(404, "Photo not found")
    elif user.role not in {"super_admin", "official", "inspector"}:
        raise HTTPException(404, "Photo not found")
    path = (UPLOAD_DIR / filename).resolve()
    if path.parent != UPLOAD_DIR or not path.is_file():
        raise HTTPException(404, "Photo file is unavailable")
    media_type = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[path.suffix[1:]]
    return FileResponse(path, media_type=media_type, filename=filename, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


# ---------- Citizen reporting ----------
@app.get("/api/citizen/reports")
def citizen_reports(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role not in {"citizen", "super_admin", "official", "inspector"}:
        raise HTTPException(403, "Your role cannot view citizen identities or submissions")
    rows_query = db.query(CitizenReport)
    if user.role == "citizen":
        rows_query = rows_query.filter(CitizenReport.reporter_user_id == user.id)
    rows = rows_query.order_by(CitizenReport.created_at.desc()).all()
    # Citizens can only retrieve their own reports. Staff roles can review the queue.
    return [{"id": r.id, "defect_type": r.defect_type, "description": r.description, "latitude": r.latitude,
             "longitude": r.longitude, "photo_url": r.photo_url, "status": r.status,
             "created_at": dt_iso(r.created_at), "is_simulated": r.is_simulated} for r in rows]


@app.post("/api/citizen/reports")
def submit_citizen_report(payload: CitizenIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    report = CitizenReport(**payload.model_dump(), reporter_user_id=user.id, status="Submitted", is_simulated=False)
    if payload.photo_url and not re.fullmatch(r"/citizen/photos/[a-f0-9]{32}\.(?:jpg|png|webp)", payload.photo_url):
        raise HTTPException(400, "Photo must be uploaded through the secure citizen photo endpoint")
    db.add(report); db.flush()
    write_audit(db, user, "citizen_report.created", "citizen_report", report.id, {"defect_type": report.defect_type})
    db.commit(); db.refresh(report)
    return {"id": report.id, "status": report.status, "message": "Report received. It is not verified until reviewed by an inspector."}


@app.patch("/api/citizen/reports/{report_id}")
def update_citizen_report(report_id: int, payload: StatusIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    allowed = {"Submitted", "Under review", "Verified", "Assigned for repair", "Repair completed", "Rejected"}
    if payload.status not in allowed: raise HTTPException(400, "Invalid report status")
    report = db.get(CitizenReport, report_id)
    if not report: raise HTTPException(404, "Report not found")
    previous_status = report.status
    report.status = payload.status
    if payload.status == "Verified" and previous_status != "Verified":
        nearest = nearest_road(db, report.latitude, report.longitude)
        rule = ignored_rule(db, report.latitude, report.longitude, report.defect_type)
        db.add(Defect(road_id=nearest.id if nearest else None, defect_type=report.defect_type, severity=2,
            confidence=.55, source="citizen-report", status="Ignored by location rule" if rule else "Needs review",
            latitude=report.latitude, longitude=report.longitude,
            description="Citizen submission marked verified by reviewer; damage category still requires field inspection.", simulated=report.is_simulated))
    write_audit(db, user, "citizen_report.status_changed", "citizen_report", report.id, {"from": previous_status, "to": report.status})
    db.commit()
    return {"id": report.id, "status": report.status}


# ---------- Repairs ----------
@app.get("/api/repairs")
def repairs_list(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    rows = db.query(Repair).order_by(Repair.repaired_at.desc()).all()
    return [{"id": r.id, "road_id": r.road_id, "road_name": db.get(RoadSegment, r.road_id).name if db.get(RoadSegment, r.road_id) else r.road_id,
             "repair_type": r.repair_type, "department": r.department, "contractor": r.contractor,
             "cost_pkr": r.cost_pkr, "before_score": r.before_score, "after_score": r.after_score,
             "notes": r.notes, "repaired_at": dt_iso(r.repaired_at), "simulated": r.simulated} for r in rows]


@app.post("/api/repairs")
def add_repair(payload: RepairIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    road = db.get(RoadSegment, payload.road_id)
    if not road: raise HTTPException(404, "Road segment not found")
    repair = Repair(**payload.model_dump(), simulated=False)
    db.add(repair); db.flush()
    write_audit(db, user, "repair.created", "repair", repair.id, {"road_id": road.id, "repair_type": repair.repair_type, "cost_pkr": repair.cost_pkr})
    if payload.after_score is not None:
        road.condition_score = payload.after_score
        road.severity_score = round(100-payload.after_score, 1)
        road.status = condition_band(payload.after_score, road.observation_count)
        road.last_surveyed = datetime.now(timezone.utc)
    db.commit(); db.refresh(repair)
    return {"id": repair.id, "road_id": repair.road_id, "message": "Repair record saved"}


# ---------- Location-specific ignore rules ----------
@app.get("/api/ignore-rules")
def ignore_rules(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    rows = db.query(IgnoreRule).order_by(IgnoreRule.id.desc()).all()
    return [{"id": r.id, "latitude": r.latitude, "longitude": r.longitude, "radius_m": r.radius_m,
             "category": r.category, "reason": r.reason, "starts_at": dt_iso(r.starts_at),
             "expires_at": dt_iso(r.expires_at), "active": r.active, "created_by": r.created_by} for r in rows]


@app.post("/api/ignore-rules")
def add_ignore_rule(payload: IgnoreIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official"))):
    rule = IgnoreRule(**payload.model_dump(), active=True, created_by=user.email)
    db.add(rule); db.flush()
    write_audit(db, user, "ignore_rule.created", "ignore_rule", rule.id, {"category": rule.category, "radius_m": rule.radius_m})
    db.commit(); db.refresh(rule)
    return {"id": rule.id, "message": "Location-specific exclusion created. Raw observations remain stored."}


@app.delete("/api/ignore-rules/{rule_id}")
def disable_ignore_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official"))):
    rule = db.get(IgnoreRule, rule_id)
    if not rule: raise HTTPException(404, "Rule not found")
    rule.active = False
    write_audit(db, user, "ignore_rule.deactivated", "ignore_rule", rule.id, {"category": rule.category})
    db.commit()
    return {"id": rule.id, "active": False}


# ---------- Device inventory ----------
@app.get("/api/devices")
def devices(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    rows = db.query(Device).order_by(Device.id).all()
    return [{"id": d.id, "name": d.name, "status": d.status, "motorcycle_id": d.motorcycle_id,
             "last_seen": dt_iso(d.last_seen), "firmware": d.firmware, "simulated": d.simulated} for d in rows]


@app.post("/api/devices")
def add_device(payload: DeviceIn, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official"))):
    if db.get(Device, payload.id): raise HTTPException(409, "Device ID already exists")
    device = Device(**payload.model_dump(), status="active", simulated=False)
    db.add(device)
    write_audit(db, user, "device.created", "device", device.id, {"name": device.name})
    db.commit()
    return {"id": device.id, "message": "Device registered"}


# ---------- Analytics, reports and context ----------
@app.get("/api/survey/coverage")
def survey_coverage(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    """Coverage is based on recorded observations, not on how many OSM lines are mapped."""
    now = datetime.now(timezone.utc)
    roads = db.query(RoadSegment).order_by(RoadSegment.name).all()
    surveyed = [r for r in roads if r.observation_count >= 1]
    sufficient = [r for r in roads if r.observation_count >= 2 and r.status != "Insufficient data"]
    stale = []
    for road in roads:
        last = road.last_surveyed
        if last is None:
            stale.append(road)
        else:
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if (now - last).days >= 30:
                stale.append(road)
    return {
        "total_segments": len(roads),
        "segments_with_observations": len(surveyed),
        "sufficiently_surveyed": len(sufficient),
        "insufficient_data": len(roads) - len(sufficient),
        "stale_or_never_surveyed": len(stale),
        "coverage_percent": round(100 * len(sufficient) / len(roads), 1) if roads else 0.0,
        "methodology": "A segment counts as sufficiently surveyed only with at least two recorded observations and a condition band. Mapped OpenStreetMap geometry alone does not count as survey coverage.",
        "segments": [{"id": r.id, "name": r.name, "status": r.status,
                      "observation_count": r.observation_count, "confidence": r.confidence,
                      "last_surveyed": dt_iso(r.last_surveyed), "latitude": r.latitude,
                      "longitude": r.longitude, "simulated": r.simulated, "source": r.source}
                     for r in roads]
    }


@app.get("/api/maintenance/outlook")
def maintenance_outlook(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    """Transparent triage windows; deliberately not represented as an ML deterioration forecast."""
    now = datetime.now(timezone.utc)
    rows = []
    for road in db.query(RoadSegment).all():
        if road.observation_count < 2 or road.status == "Insufficient data":
            rows.append({"road_id": road.id, "road_name": road.name, "condition_score": None,
                "status": "Insufficient data", "observations": road.observation_count,
                "confidence": road.confidence, "risk_score": None, "priority": "Survey required",
                "recommended_window": "Collect baseline survey", "days_since_survey": None,
                "basis": "Not enough independent observations to rank condition risk."})
            continue
        last = road.last_surveyed
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        days = max(0, (now - last).days) if last else 120
        trend = max(0.0, min(5.0, float(road.deterioration_per_month or 0.0)))
        condition_component = (100.0 - max(0.0, min(100.0, road.condition_score))) * 0.55
        trend_component = trend * 5.0
        freshness_component = min(120, days) / 120.0 * 20.0
        risk = round(min(100.0, max(0.0, condition_component + trend_component + freshness_component)), 1)
        if road.condition_score < 35 or risk >= 75:
            priority, window = "Critical", "Immediate engineering review"
        elif road.condition_score < 60 or risk >= 55:
            priority, window = "High", "Inspect within 14 days"
        elif risk >= 30:
            priority, window = "Planned", "Inspect within 30 days"
        else:
            priority, window = "Routine", "Routine 90-day survey"
        rows.append({"road_id": road.id, "road_name": road.name, "condition_score": road.condition_score,
            "status": road.status, "observations": road.observation_count, "confidence": road.confidence,
            "risk_score": risk, "priority": priority, "recommended_window": window,
            "days_since_survey": days, "basis": "Condition deficit 55%, positive deterioration trend up to 25 points, and survey age up to 20 points."})
    rows.sort(key=lambda x: (x["risk_score"] is not None, x["risk_score"] or -1), reverse=True)
    return {"generated_at": now.isoformat(), "methodology": "Transparent rule-based triage from the currently stored condition score, deterioration_per_month field, and survey age. It is not a trained predictive model, remaining-life estimate, or engineering instruction. Validate with real longitudinal surveys before operational use.", "items": rows}


@app.get("/api/analytics")
def analytics(db: Session = Depends(get_db)):
    roads = db.query(RoadSegment).all(); defects = db.query(Defect).all()
    defect_types = {}
    for d in defects: defect_types[d.defect_type] = defect_types.get(d.defect_type, 0) + 1
    sources = {}
    for d in defects: sources[d.source] = sources.get(d.source, 0) + 1
    assessed_roads = [r for r in roads if r.observation_count >= 2 and r.status != "Insufficient data"]
    survey_needed = [{"road_id": r.id, "road_name": r.name, "status": r.status,
                      "observation_count": r.observation_count, "confidence": r.confidence}
                     for r in roads if r.observation_count < 2 or r.status == "Insufficient data"]
    urgency = sorted([{"road_id": r.id, "road_name": r.name, "condition_score": r.condition_score,
                       "priority_score": round((100-r.condition_score)*.55 + min(max(r.deterioration_per_month, 0), 5)*5 + min(r.observation_count, 50)*.2, 1),
                       "status": r.status} for r in assessed_roads], key=lambda x: x["priority_score"], reverse=True)
    return {"defect_types": [{"name": k, "count": v} for k,v in sorted(defect_types.items(), key=lambda p:p[1], reverse=True)],
            "defect_sources": [{"name": k, "count": v} for k,v in sources.items()],
            "condition_bands": [{"name": status, "count": sum(1 for r in roads if r.status==status)} for status in ["Good","Fair","Poor","Critical","Insufficient data"]],
            "priority_roads": urgency[:10], "survey_needed_roads": survey_needed,
            "assessed_segments": len(assessed_roads), "total_segments": len(roads),
            "methodology": "Illustrative triage score: condition deficit 55%, monthly trend up to 25 points, observation count up to 10 points. Tune and validate with road engineers before operational use."}


@app.get("/api/reports/export")
def export_report(kind: str = Query(default="roads", pattern="^(roads|defects|observations|vibration_windows|citizen|repairs)$"), db: Session = Depends(get_db), user: User = Depends(current_user)):
    if kind == "citizen" and user.role not in {"super_admin", "official", "inspector"}:
        raise HTTPException(403, "Only authorised review staff can export citizen submissions")
    output = io.StringIO(); writer = csv.writer(output)
    if kind == "roads":
        writer.writerow(["id","name","from_node","to_node","length_km","condition_score","status","observations","confidence","last_surveyed","simulated"])
        for r in db.query(RoadSegment).all(): writer.writerow([r.id,r.name,r.from_node,r.to_node,r.length_km,r.condition_score,r.status,r.observation_count,r.confidence,dt_iso(r.last_surveyed),r.simulated])
    elif kind == "defects":
        writer.writerow(["id","road_id","type","severity","confidence","source","status","latitude","longitude","created_at","simulated"])
        for d in db.query(Defect).all(): writer.writerow([d.id,d.road_id,d.defect_type,d.severity,d.confidence,d.source,d.status,d.latitude,d.longitude,dt_iso(d.created_at),d.simulated])
    elif kind == "observations":
        writer.writerow(["id","device_id","road_id","latitude","longitude","ax","ay","az","speed_kmh","event_strength","classification","confidence","simulated"])
        for o in db.query(SensorObservation).all(): writer.writerow([o.id,o.device_id,o.road_id,o.latitude,o.longitude,o.ax,o.ay,o.az,o.speed_kmh,o.event_strength,o.classification,o.confidence,o.simulated])
    elif kind == "vibration_windows":
        writer.writerow(["id","device_id","classification","confidence","mode","latitude","longitude","speed_kmh","simulated","requires_review","created_at","features","probabilities"])
        for event in db.query(SensorWindowEvent).all():
            writer.writerow([event.id,event.device_id,event.classification,event.confidence,event.mode,event.latitude,event.longitude,event.speed_kmh,event.simulated,event.requires_review,dt_iso(event.created_at),json.dumps(event.features or {}),json.dumps(event.probabilities or {})])
    elif kind == "citizen":
        writer.writerow(["id","defect_type","description","latitude","longitude","status","created_at","simulated"])
        for r in db.query(CitizenReport).all(): writer.writerow([r.id,r.defect_type,r.description,r.latitude,r.longitude,r.status,dt_iso(r.created_at),r.is_simulated])
    else:
        writer.writerow(["id","road_id","repair_type","department","contractor","cost_pkr","before_score","after_score","repaired_at","simulated"])
        for r in db.query(Repair).all(): writer.writerow([r.id,r.road_id,r.repair_type,r.department,r.contractor,r.cost_pkr,r.before_score,r.after_score,dt_iso(r.repaired_at),r.simulated])
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=smartroad-{kind}.csv"})


@app.get("/api/root-cause")
def root_cause(db: Session = Depends(get_db)):
    # No verified pipeline, drainage, construction or rainfall dataset is included by default.
    return {"title": "Contextual intelligence", "status": "limited-data mode",
            "possible_factors": [
                {"factor": "Rainfall / water accumulation", "evidence": "No historical rainfall series is connected in this starter.", "confidence": "not assessed"},
                {"factor": "Utility excavation / pipeline work", "evidence": "No verified Karachi utility or permit layer is connected.", "confidence": "not assessed"},
                {"factor": "Traffic loading", "evidence": "No measured traffic counts are connected.", "confidence": "not assessed"},
                {"factor": "Repeated vibration events", "evidence": f"{db.query(SensorObservation).count()} single-sample records and {db.query(SensorWindowEvent).count()} classified windows; simulated and real records are separately labelled.", "confidence": "signal evidence only; not causal proof"},
                {"factor": "Previous repairs", "evidence": f"{db.query(Repair).count()} repair history records; some may be synthetic demo rows.", "confidence": "depends on record provenance"}
            ],
            "warning": "Correlation is not causation. This module intentionally does not infer that a pipeline, rain event or contractor caused a defect without verified supporting data."}


# ---------- Ollama: grounded summaries only ----------
@app.get("/api/llm/status")
def llm_status():
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "")
    try:
        response = requests.get(base + "/api/tags", timeout=3); response.raise_for_status()
        names = [m.get("name") for m in response.json().get("models", [])]
        return {"available": True, "model": model, "models": names, "configured": bool(model and model in names)}
    except Exception as exc:
        return {"available": False, "model": model, "models": [], "configured": False, "message": str(exc)}


@app.post("/api/llm/report")
def llm_report(db: Session = Depends(get_db), user: User = Depends(current_user)):
    stats = summary(db)
    analytics_data = analytics(db)
    facts = {"dashboard_metrics": stats, "condition_bands": analytics_data["condition_bands"],
             "top_priority_roads": analytics_data["priority_roads"][:5],
             "data_warning": "Demo records are synthetic unless otherwise marked. Do not invent causes or exact repair instructions."}
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
    try:
        response = requests.post(base + "/api/chat", json={"model": model, "stream": False,
            "options": {"num_ctx": 4096, "temperature": 0.2},
            "messages": [{"role": "system", "content": "You write concise municipal road inspection summaries. Use only supplied JSON facts. Separate simulated data from verified data. Never invent locations, causes, measurements or predictions. State limitations."},
                         {"role": "user", "content": "Create an executive summary and 3 cautious next actions from this data: " + str(facts)}]}, timeout=120)
        response.raise_for_status()
        text = response.json().get("message", {}).get("content", "")
        return {"available": True, "model": model, "report": text, "facts_used": facts}
    except Exception as exc:
        return {"available": False, "model": model,
                "report": "Ollama is unavailable or the configured model is not installed. Start Ollama and run `ollama pull " + model + "`. No AI report was generated.",
                "error": str(exc), "facts_used": facts}


@app.post("/api/llm/image-review")
def llm_image_review(file: UploadFile = File(...), user: User = Depends(current_user)):
    """Vision-language review through Ollama. This is descriptive triage, not a detector or engineering verdict."""
    import base64
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(415, "Upload a JPEG, PNG or WebP image")
    raw = file.file.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(413, "Image exceeds the 12 MB limit")
    if not valid_image_signature(raw, file.content_type):
        raise HTTPException(415, "The uploaded file contents do not match a supported image format")
    model = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    prompt = ("Review this road-surface photograph for possible visible road defects. Return: "
              "(1) visible observations, (2) possible defect category from pothole, longitudinal crack, "
              "transverse crack, alligator cracking, rough surface, raised manhole, or unclear, "
              "(3) visual evidence, (4) uncertainty and alternative explanations, (5) recommended human verification. "
              "Do not invent GPS, depth, dimensions, cause, or engineering severity. If uncertain, say so. "
              "This is a triage suggestion, not a confirmed defect.")
    try:
        response = requests.post(base + "/api/chat", json={"model": model, "stream": False,
            "options": {"num_ctx": 4096, "temperature": 0.2},
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(raw).decode("ascii")]}]}, timeout=180)
        response.raise_for_status()
        answer = response.json().get("message", {}).get("content", "")
        return {"available": True, "model": model, "review": answer,
                "warning": "Vision-language output can miss defects or misread visual patterns. A field inspector must verify it."}
    except Exception as exc:
        raise HTTPException(503, f"Ollama image review failed. Check that a vision-capable model is installed: {exc}") from exc


# ---------- Optional vision model integration ----------
@lru_cache(maxsize=1)
def load_yolo_model(model_path: str):
    """Load one YOLO model once and reuse it across image requests.

    RDD_YOLO_ROOT is an optional external checkout: adding it to sys.path lets
    trusted upstream checkpoints resolve their custom Python model modules.
    """
    upstream_root = os.getenv("RDD_YOLO_ROOT", "")
    if upstream_root and os.path.isdir(upstream_root) and upstream_root not in sys.path:
        sys.path.insert(0, upstream_root)
    from ultralytics import YOLO
    return YOLO(model_path)


@app.get("/api/vision/status")
def vision_status():
    path = os.getenv("YOLO_MODEL_PATH", "models/road_damage.pt")
    exists = os.path.isfile(path)
    return {"available": exists, "model_path": path if exists else None,
            "message": "User-supplied road-damage weights found." if exists else "No compatible trained road-damage weights found. Upload route is ready, but detection needs a model trained for road-damage classes."}


@app.post("/api/vision/predict")
def vision_predict(
    file: UploadFile = File(...),
    latitude: Optional[float] = Form(default=None),
    longitude: Optional[float] = Form(default=None),
    record_detections: bool = Form(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst")),
):
    """Run an external YOLO detector; optionally create review-only GPS-tagged defects."""
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(415, "Upload a JPEG, PNG or WebP image")
    raw = file.file.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(413, "Image exceeds the 12 MB limit")
    if not valid_image_signature(raw, file.content_type):
        raise HTTPException(415, "The uploaded file contents do not match a supported image format")
    if (latitude is None) != (longitude is None):
        raise HTTPException(422, "Provide both latitude and longitude, or neither")
    if latitude is not None and not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise HTTPException(422, "Coordinates are outside valid latitude/longitude ranges")
    if record_detections and latitude is None:
        raise HTTPException(422, "Enter GPS coordinates before saving AI detections to the review queue")
    path = os.getenv("YOLO_MODEL_PATH", "models/road_damage.pt")
    if not os.path.isfile(path):
        raise HTTPException(503, "No road-damage model weights are installed. Configure YOLO_MODEL_PATH with a compatible trained model.")
    try:
        model = load_yolo_model(path)
        image_suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[file.content_type]
        with tempfile.NamedTemporaryFile(suffix=image_suffix, delete=True) as tmp:
            tmp.write(raw); tmp.flush()
            result = model.predict(tmp.name, verbose=False)[0]
            boxes = []
            for box in result.boxes:
                cls_id = int(box.cls.item()); conf = float(box.conf.item())
                class_name = model.names.get(cls_id, str(cls_id)) if isinstance(model.names, dict) else model.names[cls_id]
                boxes.append({"class": str(class_name), "confidence": round(conf, 4),
                              "xyxy": [round(float(x), 1) for x in box.xyxy[0].tolist()]})
            image_height, image_width = result.orig_shape
        recorded = []
        if record_detections:
            # RDD2022 class labels: D00 longitudinal, D10 transverse, D20 alligator, D40 pothole.
            # Any additional labels are retained as suggestions and must be reviewed.
            mapping = {"D00": "Longitudinal crack", "D10": "Transverse crack",
                       "D20": "Alligator cracking", "D40": "Pothole"}
            road = nearest_road(db, latitude, longitude)
            if road and distance_m(latitude, longitude, road.latitude, road.longitude) > 1000:
                road = None
            for detection in boxes:
                raw_class = detection["class"].strip()
                class_match = re.match(r"^(D00|D10|D20|D40)\b", raw_class.upper())
                code = class_match.group(1) if class_match else raw_class.upper()
                category = mapping.get(code, raw_class[:80])
                rule = ignored_rule(db, latitude, longitude, category)
                item = Defect(road_id=road.id if road else None, defect_type=category, severity=2,
                    confidence=detection["confidence"], source="AI YOLO",
                    status="Ignored by location rule" if rule else "Needs review",
                    latitude=latitude, longitude=longitude,
                    description=(f"AI detector suggestion ({detection['class']}); provisional severity 2 only. "
                                 "Human field verification is required before this record affects road condition scores."),
                    simulated=False)
                db.add(item); db.flush()
                recorded.append({"id": item.id, "road_id": item.road_id, "defect_type": item.defect_type,
                                 "status": item.status, "confidence": item.confidence})
            write_audit(db, user, "vision.detections_recorded", "defect_batch",
                        ",".join(str(item["id"]) for item in recorded),
                        {"count": len(recorded), "latitude": latitude, "longitude": longitude,
                         "model": os.path.basename(path)})
            db.commit()
        return {"detections": boxes, "count": len(boxes), "model": os.path.basename(path),
                "image_width": int(image_width), "image_height": int(image_height),
                "recorded_defects": recorded,
                "warning": "AI detections are review suggestions, not field-verified road assessments. Provisional severity is not an engineering measurement."}
    except ImportError as exc:
        raise HTTPException(503, "Install backend/requirements-vision.txt to enable YOLO inference") from exc
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, f"Inference failed: {exc}") from exc

# ---------- Administrative audit trail ----------
@app.get("/api/audit-logs")
def audit_logs(limit: int = Query(default=150, ge=1, le=500), db: Session = Depends(get_db),
               user: User = Depends(require_roles("super_admin"))):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
    return [{"id": row.id, "actor_email": row.actor_email, "action": row.action,
             "entity_type": row.entity_type, "entity_id": row.entity_id,
             "details": row.details or {}, "created_at": dt_iso(row.created_at)} for row in rows]


# ---------- User administration ----------
@app.get("/api/admin/users")
def admin_users(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin"))):
    return [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role,
             "active": u.active, "created_at": dt_iso(u.created_at)} for u in db.query(User).order_by(User.id).all()]


@app.patch("/api/admin/users/{user_id}/active")
def toggle_user(user_id: int, active: bool, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin"))):
    target = db.get(User, user_id)
    if not target: raise HTTPException(404, "User not found")
    if target.id == user.id and not active: raise HTTPException(400, "You cannot deactivate your own account")
    target.active = active
    write_audit(db, user, "user.active_changed", "user", target.id, {"active": active})
    db.commit()
    return {"id": target.id, "active": target.active}


@app.patch("/api/admin/users/{user_id}/role")
def update_user_role(user_id: int, payload: RoleUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin"))):
    target = db.get(User, user_id)
    if not target: raise HTTPException(404, "User not found")
    if target.id == user.id and payload.role != "super_admin":
        raise HTTPException(400, "You cannot remove your own administrator role")
    target.role = payload.role
    write_audit(db, user, "user.role_changed", "user", target.id, {"role": payload.role})
    db.commit()
    return {"id": target.id, "role": target.role}

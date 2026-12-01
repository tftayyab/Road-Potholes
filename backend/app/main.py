from __future__ import annotations
import csv, io, json, math, os, random, re, secrets, tempfile
from functools import lru_cache
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Optional
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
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
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import func, inspect, text
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from .db import Base, engine, get_db, SessionLocal, IS_MONGODB, initialize_mongodb
from .models import User, RoadSegment, Defect, SensorObservation, SensorWindowEvent, CitizenReport, Repair, IgnoreRule, Device, AuditLog, NetworkSnapshot, InfrastructureLayer
from .security import hash_password, verify_password, create_token, current_user, optional_current_user, require_roles
from .graph import G, ALGORITHMS, calculate_route, graph_payload, import_osm_karachi, load_graph_cache, load_graph_payload
from .scoring import condition_band, observation_confidence, classify_vibration, update_condition
from .seed import seed_database
from .vibration_ml import predict_window

def ensure_schema_extensions():
    """Small forward-only migration for legacy SQL databases."""
    if IS_MONGODB:
        return
    inspector = inspect(engine)
    if "citizen_reports" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("citizen_reports")}
        if "reporter_user_id" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE citizen_reports ADD COLUMN reporter_user_id INTEGER REFERENCES users(id)"))


@asynccontextmanager
async def lifespan(application: FastAPI):
    if IS_MONGODB:
        initialize_mongodb()
    else:
        Base.metadata.create_all(bind=engine)
        ensure_schema_extensions()
    load_graph_cache()
    with SessionLocal() as db:
        # A persistent MongoDB deployment can keep an imported OSM network available across app restarts.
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

DEMO_EVIDENCE_DIR = Path(__file__).resolve().parent / "static" / "road-evidence"
DEMO_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/demo-evidence", StaticFiles(directory=str(DEMO_EVIDENCE_DIR)), name="demo-evidence")
# Backward-compatible alias for frontend builds that retained the older /api prefix.
# Both URLs serve the exact same bundled, clearly-labelled synthetic SVG evidence.
app.mount("/api/demo-evidence", StaticFiles(directory=str(DEMO_EVIDENCE_DIR)), name="api-demo-evidence")
DEMO_UTILITY_DIR = Path(__file__).resolve().parents[2] / "examples" / "utility-layers"
DEMO_UTILITY_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/demo-utility-layers", StaticFiles(directory=str(DEMO_UTILITY_DIR)), name="demo-utility-layers")


# ---------- Schemas ----------
class LoginIn(BaseModel):
    email: str
    password: str

class AskAIIn(BaseModel):
    question: str = Field(min_length=2, max_length=4000)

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

class AreaReportIn(BaseModel):
    road_ids: list[str] = Field(default_factory=list, max_length=1000)
    defect_type: str = Field(default="All", max_length=80)
    road_status: str = Field(default="All", max_length=40)
    review_status: str = Field(default="All", max_length=60)
    area_label: str = Field(default="", max_length=160)
    days: int = Field(default=90, ge=1, le=365)

class RouteReportIn(BaseModel):
    path: list[str] = Field(min_length=2, max_length=200)
    algorithm: str = Field(default="astar", max_length=80)
    total_distance_km: float = Field(default=0, ge=0)
    total_cost_units: float = Field(default=0, ge=0)
    targets_ordered: list[str] = Field(default_factory=list, max_length=30)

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
            "database": "MongoDB" if IS_MONGODB else "SQL test compatibility", "graph_nodes": G.number_of_nodes(), "graph_edges": G.number_of_edges(),
            "graph_source": graph_payload().get("source"), "road_records": db.query(RoadSegment).count()}


@app.post("/api/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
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
def map_data(db: Session = Depends(get_db), user: User = Depends(current_user)):
    graph = graph_payload()
    graph["roads"] = [road_dict(r) for r in db.query(RoadSegment).all()]
    graph["defects"] = [defect_dict(d) for d in db.query(Defect).filter(Defect.status != "Rejected").all()]
    graph["source_note"] = "Road graph is a simulated demonstration unless the OSM import is run. Defect markers are synthetic or user-submitted as labelled."
    # Utility / pipeline maps can describe sensitive infrastructure; citizens do not receive them.
    graph["infrastructure_layers"] = ([] if user.role == "citizen" else
        [infrastructure_layer_dict(layer) for layer in db.query(InfrastructureLayer).order_by(InfrastructureLayer.created_at.desc()).all()])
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
        road_observations = db.query(SensorObservation).filter(SensorObservation.road_id == road.id).all()
        existing_devices = len({item.device_id for item in road_observations})
        already_seen = any(item.device_id == payload.device_id for item in road_observations)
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


# ---------- Utility / infrastructure map overlays ----------
def infrastructure_layer_dict(layer: InfrastructureLayer):
    return {"id": layer.id, "name": layer.name, "category": layer.category, "color": layer.color,
            "geojson": layer.geojson, "source_filename": layer.source_filename,
            "feature_count": layer.feature_count, "created_by": layer.created_by, "created_at": dt_iso(layer.created_at)}


def validate_geojson_document(document: dict):
    if not isinstance(document, dict):
        raise HTTPException(400, "GeoJSON must be a JSON object")
    kind = document.get("type")
    if kind == "Feature":
        document = {"type": "FeatureCollection", "features": [document]}
    elif kind in {"LineString", "MultiLineString", "Polygon", "MultiPolygon", "Point", "MultiPoint", "GeometryCollection"}:
        document = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": document}]}
    if document.get("type") != "FeatureCollection" or not isinstance(document.get("features"), list):
        raise HTTPException(400, "Upload a GeoJSON FeatureCollection, Feature, or geometry")
    if not document["features"]:
        raise HTTPException(400, "The GeoJSON file contains no features")
    if len(document["features"]) > 50000:
        raise HTTPException(413, "The file contains too many features (maximum 50,000)")
    allowed = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection"}
    for index, feature in enumerate(document["features"]):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise HTTPException(400, f"Feature {index + 1} is not a valid GeoJSON Feature")
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") not in allowed:
            raise HTTPException(400, f"Feature {index + 1} has an unsupported or missing geometry")
        if geometry.get("type") == "GeometryCollection":
            if not isinstance(geometry.get("geometries", []), list):
                raise HTTPException(400, f"Feature {index + 1} has invalid GeometryCollection")
            coordinate_root = []
        else:
            coordinate_root = geometry.get("coordinates")
            if not coordinate_root:
                raise HTTPException(400, f"Feature {index + 1} has no coordinates")
        def check_positions(value):
            if not isinstance(value, list):
                raise HTTPException(400, f"Feature {index + 1} has invalid coordinate structure")
            if len(value) >= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value[:2]):
                lon, lat = float(value[0]), float(value[1])
                if not math.isfinite(lon) or not math.isfinite(lat) or not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    raise HTTPException(400, f"Feature {index + 1} coordinates must be longitude/latitude in WGS84 (EPSG:4326)")
                return
            for child in value:
                check_positions(child)
        if coordinate_root:
            check_positions(coordinate_root)
        if geometry.get("type") == "GeometryCollection":
            for nested in geometry.get("geometries", []):
                if not isinstance(nested, dict) or nested.get("type") not in allowed:
                    raise HTTPException(400, f"Feature {index + 1} has an invalid nested geometry")
                if nested.get("type") == "GeometryCollection":
                    continue
                check_positions(nested.get("coordinates", []))
    return document


@app.get("/api/infrastructure-layers")
def list_infrastructure_layers(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    return [infrastructure_layer_dict(layer) for layer in db.query(InfrastructureLayer).order_by(InfrastructureLayer.created_at.desc()).all()]


@app.post("/api/infrastructure-layers")
def upload_infrastructure_layer(name: str = Form(...), category: str = Form("custom"),
                                color: str = Form("#2563eb"), file: UploadFile = File(...),
                                db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    clean_name = name.strip()[:140]
    if len(clean_name) < 2:
        raise HTTPException(400, "Layer name must contain at least two characters")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise HTTPException(400, "Choose a valid hex colour, for example #2563eb")
    if not (file.filename or "").lower().endswith((".geojson", ".json")):
        raise HTTPException(415, "Upload a .geojson or .json file. Export shapefiles as GeoJSON from QGIS first.")
    raw = file.file.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(413, "GeoJSON upload exceeds the 20 MB limit")
    try:
        document = validate_geojson_document(json.loads(raw.decode("utf-8-sig")))
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "The GeoJSON file must be UTF-8 encoded") from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Invalid JSON at line {exc.lineno}, column {exc.colno}") from exc
    layer = InfrastructureLayer(name=clean_name, category=category[:60], color=color.lower(),
        geojson=document, source_filename=Path(file.filename or "uploaded.geojson").name[:255],
        feature_count=len(document["features"]), created_by=user.email)
    db.add(layer); db.flush()
    write_audit(db, user, "infrastructure_layer.uploaded", "infrastructure_layer", layer.id,
                {"name": layer.name, "category": layer.category, "features": layer.feature_count})
    db.commit(); db.refresh(layer)
    return infrastructure_layer_dict(layer)


@app.delete("/api/infrastructure-layers/{layer_id}")
def delete_infrastructure_layer(layer_id: int, db: Session = Depends(get_db),
                                user: User = Depends(require_roles("super_admin", "official", "inspector"))):
    layer = db.get(InfrastructureLayer, layer_id)
    if not layer:
        raise HTTPException(404, "Infrastructure layer not found")
    write_audit(db, user, "infrastructure_layer.deleted", "infrastructure_layer", layer.id, {"name": layer.name})
    db.delete(layer); db.commit()
    return {"deleted": layer_id}


# ---------- Weather context (Open-Meteo; no API key) ----------
WEATHER_CURRENT_FIELDS = "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,showers,wind_speed_10m,wind_gusts_10m,weather_code"
WEATHER_DAILY_FIELDS = "weather_code,temperature_2m_max,temperature_2m_min,temperature_2m_mean,relative_humidity_2m_mean,precipitation_sum,rain_sum,precipitation_hours,wind_speed_10m_max,wind_gusts_10m_max"

def fetch_weather_context(latitude: float, longitude: float, history_days: int = 7):
    params = {"latitude": latitude, "longitude": longitude, "timezone": "auto",
              "current": WEATHER_CURRENT_FIELDS, "daily": WEATHER_DAILY_FIELDS, "forecast_days": 7}
    forecast_response = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=20)
    forecast_response.raise_for_status()
    forecast = forecast_response.json()
    today = datetime.now(timezone.utc).date()
    history_end = today - timedelta(days=1)
    # 365 days are used for area and route reports to show seasonality; ordinary
    # map weather widgets can still request a shorter history window.
    history_start = history_end - timedelta(days=max(1, min(365, history_days)) - 1)
    history_params = {"latitude": latitude, "longitude": longitude, "start_date": history_start.isoformat(),
                      "end_date": history_end.isoformat(), "timezone": "auto", "daily": WEATHER_DAILY_FIELDS}
    history = {}
    try:
        history_response = requests.get("https://archive-api.open-meteo.com/v1/archive", params=history_params, timeout=15)
        history_response.raise_for_status(); history = history_response.json()
    except Exception as exc:
        history = {"unavailable_reason": str(exc)}
    h_daily = history.get("daily", {}) if isinstance(history, dict) else {}
    means = h_daily.get("temperature_2m_mean", []) or []
    rains = h_daily.get("precipitation_sum", []) or []
    valid_means = [float(v) for v in means if v is not None]
    valid_rains = [float(v) for v in rains if v is not None]
    humidities = h_daily.get("relative_humidity_2m_mean", []) or []
    valid_humidities = [float(v) for v in humidities if v is not None]
    # A compact month-by-month climate overview is much easier for users and
    # the language model to interpret than hundreds of raw daily values.
    monthly = {}
    dates = h_daily.get("time", []) or []
    temp_series = h_daily.get("temperature_2m_mean", []) or []
    rain_series = h_daily.get("precipitation_sum", []) or []
    humidity_series = h_daily.get("relative_humidity_2m_mean", []) or []
    for index, day in enumerate(dates):
        key = str(day)[:7]
        bucket = monthly.setdefault(key, {"temperatures": [], "rain": [], "humidity": []})
        if index < len(temp_series) and temp_series[index] is not None: bucket["temperatures"].append(float(temp_series[index]))
        if index < len(rain_series) and rain_series[index] is not None: bucket["rain"].append(float(rain_series[index]))
        if index < len(humidity_series) and humidity_series[index] is not None: bucket["humidity"].append(float(humidity_series[index]))
    monthly_summary = []
    for month, values in sorted(monthly.items()):
        temps, rain_values, humid = values["temperatures"], values["rain"], values["humidity"]
        monthly_summary.append({"month": month, "days_with_data": max(len(temps), len(rain_values), len(humid)),
            "average_temperature_c": round(sum(temps)/len(temps),1) if temps else None,
            "total_precipitation_mm": round(sum(rain_values),1) if rain_values else None,
            "rainy_days": sum(1 for value in rain_values if value > .1),
            "average_relative_humidity_percent": round(sum(humid)/len(humid),1) if humid else None})
    daily = forecast.get("daily", {}) or {}
    forecast_temps = [float(v) for v in (daily.get("temperature_2m_mean", []) or []) if v is not None]
    forecast_rains = [float(v) for v in (daily.get("precipitation_sum", []) or []) if v is not None]
    forecast_winds = [float(v) for v in (daily.get("wind_speed_10m_max", []) or []) if v is not None]
    forecast_humidities = [float(v) for v in (daily.get("relative_humidity_2m_mean", []) or []) if v is not None]
    weather_descriptions = {0:"Clear sky",1:"Mainly clear",2:"Partly cloudy",3:"Overcast",
        45:"Fog",48:"Depositing rime fog",51:"Light drizzle",53:"Moderate drizzle",55:"Dense drizzle",
        56:"Light freezing drizzle",57:"Dense freezing drizzle",61:"Slight rain",63:"Moderate rain",65:"Heavy rain",
        66:"Light freezing rain",67:"Heavy freezing rain",71:"Slight snowfall",73:"Moderate snowfall",75:"Heavy snowfall",
        77:"Snow grains",80:"Slight rain showers",81:"Moderate rain showers",82:"Violent rain showers",
        85:"Slight snow showers",86:"Heavy snow showers",95:"Thunderstorm",96:"Thunderstorm with slight hail",99:"Thunderstorm with heavy hail"}
    current = dict(forecast.get("current", {}) or {})
    current["weather_description"] = weather_descriptions.get(current.get("weather_code"), "Weather description unavailable")
    daily = dict(daily)
    daily["weather_description"] = [weather_descriptions.get(code, "Unknown conditions") for code in daily.get("weather_code", [])]
    return {"source": "Open-Meteo", "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
        "latitude": latitude, "longitude": longitude, "timezone": forecast.get("timezone"),
        "current": current, "forecast": daily,
        "history": {"start_date": history_start.isoformat(), "end_date": history_end.isoformat(),
            "days_available": len(dates), "monthly_summary": monthly_summary,
            "average_temperature_c": round(sum(valid_means)/len(valid_means), 1) if valid_means else None,
            "average_relative_humidity_percent": round(sum(valid_humidities)/len(valid_humidities), 1) if valid_humidities else None,
            "total_precipitation_mm": round(sum(valid_rains), 1) if valid_rains else None,
            "days_with_rain": sum(1 for v in valid_rains if v > 0.1),
            "note": "Historical values are reanalysis estimates, not a local roadside weather-station measurement." if valid_means else "Historical archive data unavailable."},
        "forecast_summary": {"days": len(daily.get("time", [])),
            "average_temperature_c": round(sum(forecast_temps)/len(forecast_temps),1) if forecast_temps else None,
            "average_relative_humidity_percent": round(sum(forecast_humidities)/len(forecast_humidities),1) if forecast_humidities else None,
            "total_precipitation_mm": round(sum(forecast_rains),1) if forecast_rains else None,
            "days_with_rain": sum(1 for v in forecast_rains if v > 0.1),
            "maximum_daily_wind_speed_kmh": round(max(forecast_winds),1) if forecast_winds else None,
            "maximum_temperature_c": round(max([float(v) for v in (daily.get("temperature_2m_max", []) or []) if v is not None]),1) if any(v is not None for v in (daily.get("temperature_2m_max", []) or [])) else None,
            "minimum_temperature_c": round(min([float(v) for v in (daily.get("temperature_2m_min", []) or []) if v is not None]),1) if any(v is not None for v in (daily.get("temperature_2m_min", []) or [])) else None},
        "units": forecast.get("current_units", {})}


@app.get("/api/weather")
def weather_context(latitude: float = Query(24.89, ge=-90, le=90), longitude: float = Query(67.075, ge=-180, le=180),
                    history_days: int = Query(7, ge=1, le=365)):
    try:
        return fetch_weather_context(latitude, longitude, history_days)
    except Exception as exc:
        raise HTTPException(503, f"Weather service is temporarily unavailable: {exc}") from exc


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
def root_cause(db: Session = Depends(get_db), user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    roads = db.query(RoadSegment).all()
    layers = db.query(InfrastructureLayer).order_by(InfrastructureLayer.created_at.desc()).all()
    latitude = sum(r.latitude for r in roads) / len(roads) if roads else 24.89
    longitude = sum(r.longitude for r in roads) / len(roads) if roads else 67.075
    try:
        weather = fetch_weather_context(latitude, longitude, 7)
        history = weather.get("history", {})
        rainfall_evidence = (f"Open-Meteo reports {history.get('total_precipitation_mm')} mm precipitation over "
            f"{history.get('start_date')} to {history.get('end_date')}; estimated daily reanalysis for the mapped-area centre.")
        rainfall_confidence = "weather context only; not evidence that rain caused a specific defect"
    except Exception as exc:
        weather = {"available": False, "error": str(exc)}
        rainfall_evidence = "Weather service unavailable; rainfall context was not retrieved for this request."
        rainfall_confidence = "not assessed"
    utility_evidence = (f"{len(layers)} user-supplied utility map layer(s) available: " +
        ", ".join(f"{layer.name} ({layer.category}, {layer.feature_count} features)" for layer in layers[:12])
        if layers else "No user utility layers have been uploaded yet.")
    return {"title": "Contextual intelligence", "status": "context available; causation unproven",
            "area_context": {"latitude": round(latitude, 5), "longitude": round(longitude, 5), "weather": weather},
            "possible_factors": [
                {"factor": "Rainfall / water accumulation", "evidence": rainfall_evidence, "confidence": rainfall_confidence},
                {"factor": "Utility excavation / pipeline work", "evidence": utility_evidence + " The prototype displays these layers for human spatial review; it does not establish an excavation event or automatic spatial causation.", "confidence": "context only; layer accuracy and dates need verification"},
                {"factor": "Traffic loading", "evidence": "No measured traffic-count or axle-load dataset is connected.", "confidence": "not assessed"},
                {"factor": "Repeated vibration events", "evidence": f"{db.query(SensorObservation).count()} single-sample records and {db.query(SensorWindowEvent).count()} classified windows; simulated and real records are separately labelled.", "confidence": "signal evidence only; not causal proof"},
                {"factor": "Previous repairs", "evidence": f"{db.query(Repair).count()} repair history records; some may be synthetic demo rows.", "confidence": "depends on record provenance"}
            ],
            "warning": "Correlation is not causation. Nearby pipes, rain, traffic or repairs do not prove why a pothole formed. Check source, date, location accuracy and field evidence before drawing conclusions."}


# ---------- Ollama: grounded summaries only ----------
def ollama_is_enabled() -> bool:
    """The Colab launcher sets this only after a real model reply is verified."""
    return os.getenv("OLLAMA_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


@app.get("/api/llm/status")
def llm_status():
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL") or "qwen3.5:4b"
    if not ollama_is_enabled():
        return {"available": False, "model": model, "models": [], "configured": False,
                "message": "Ollama did not pass the launcher response test. Check /content/ollama-server.log and /content/ollama-install.log."}
    try:
        response = requests.get(base + "/api/tags", timeout=3); response.raise_for_status()
        names = [str(m.get("name", "")) for m in response.json().get("models", [])]
        def present(tag: str) -> bool:
            return tag in names or tag + ":latest" in names or (tag.endswith(":latest") and tag[:-7] in names)
        selected_installed = present(model)
        fallback_config = [x.strip() for x in os.getenv("OLLAMA_FALLBACK_MODELS", "qwen3.5:4b,qwen3.5:2b,qwen3.5:0.8b").split(",") if x.strip()]
        available_fallbacks = [tag for tag in fallback_config if present(tag)]
        usable = selected_installed or bool(available_fallbacks)
        if selected_installed:
            message = "Ollama is reachable and the selected model is installed. Run the live generation test to verify inference."
        elif available_fallbacks:
            message = "The selected model is missing, but backup model(s) are installed: " + ", ".join(available_fallbacks) + ". Run the live generation test."
        else:
            message = "Ollama is reachable, but neither the selected model nor any configured backup is installed."
        return {"available": True, "model": model, "models": names, "configured": bool(usable),
                "selected_model_installed": bool(selected_installed), "fallback_models": available_fallbacks,
                "message": message}
    except Exception as exc:
        return {"available": False, "model": model, "models": [], "configured": False, "message": str(exc)}



def _ollama_chat_text(messages: list[dict], *, model: str | None = None, images: list[str] | None = None,
                      num_ctx: int = 8192, num_predict: int = 1600, timeout: int = 300,
                      allow_fallback: bool = True) -> tuple[str, str]:
    """Generate a final user-facing answer with Ollama.

    Qwen exposes reasoning and final content in separate response fields. The helper
    explicitly disables thinking, reads the documented chat content field, and retries
    through /api/generate if an Ollama build returns no final chat content. It never
    returns the model's private reasoning field as the answer.
    """
    if not ollama_is_enabled():
        raise RuntimeError("OLLAMA_ENABLED is off; the Colab launcher did not mark Ollama ready")
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    preferred = (model or os.getenv("OLLAMA_MODEL") or "qwen3.5:4b").strip()
    tags_response = requests.get(base + "/api/tags", timeout=10)
    tags_response.raise_for_status()
    installed_names = [str(item.get("name", "")) for item in tags_response.json().get("models", [])]
    installed_set = set(installed_names)

    def is_installed(candidate: str) -> bool:
        return candidate in installed_set or candidate + ":latest" in installed_set or (candidate.endswith(":latest") and candidate[:-7] in installed_set)

    candidates = []
    failures = []
    if is_installed(preferred):
        candidates.append(preferred)
    else:
        failures.append(f"{preferred}: configured model tag is not installed")
    if allow_fallback:
        configured_fallbacks = [x.strip() for x in os.getenv("OLLAMA_FALLBACK_MODELS", "qwen3.5:4b,qwen3.5:2b,qwen3.5:0.8b").split(",") if x.strip()]
        for candidate in configured_fallbacks:
            if candidate not in candidates and is_installed(candidate):
                candidates.append(candidate)
    if not candidates:
        raise RuntimeError("No configured or fallback Ollama model is installed. Installed models: " + ", ".join(installed_names or ["none"]))

    # Build a faithful fallback prompt for /api/generate. Ollama's generate API
    # supports a separate system prompt and image input as well as chat does.
    system_parts = [str(item.get("content") or "") for item in messages if item.get("role") == "system"]
    conversation_parts = []
    for item in messages:
        role = str(item.get("role") or "user").upper()
        if role == "SYSTEM":
            continue
        content = str(item.get("content") or "")
        conversation_parts.append(f"{role}:\n{content}")
    fallback_prompt = "\n\n".join(conversation_parts).strip() or "USER:\nReply with READY."
    fallback_system = "\n\n".join(part for part in system_parts if part.strip())

    contexts = {}
    chat_failures = {}
    for index, candidate in enumerate(candidates):
        # Small fallback models use less context to reduce Colab GPU-memory pressure.
        try:
            configured_max_context = int(os.getenv("OLLAMA_MAX_CONTEXT", "16384"))
        except (TypeError, ValueError):
            configured_max_context = 16384
        configured_max_context = max(2048, min(configured_max_context, 32768))
        model_context_limit = configured_max_context if index == 0 else min(configured_max_context, 12288)
        context = max(2048, min(int(num_ctx), model_context_limit))
        prediction = max(128, min(int(num_predict), 1800 if index == 0 else 1200))
        options = {"num_ctx": context, "num_predict": prediction,
                   "temperature": 0.2, "top_p": 0.85}
        contexts[candidate] = options
        message = dict(messages[-1]) if messages else {"role": "user", "content": "Reply with READY."}
        if images:
            message["images"] = images
        chat_payload = {
            "model": candidate,
            "stream": False,
            "think": False,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "20m"),
            "options": options,
            "messages": [*messages[:-1], message] if len(messages) > 1 else [message],
        }
        try:
            response = requests.post(base + "/api/chat", json=chat_payload, timeout=(10, timeout))
            response.raise_for_status()
            result = response.json()
            body = result.get("message") or {}
            answer = str(body.get("content") or result.get("response") or result.get("content") or "").strip()
            if answer:
                return candidate, answer
            thinking_chars = len(str(body.get("thinking") or ""))
            chat_failures[candidate] = f"/api/chat returned empty final content (thinking={thinking_chars} chars)"
        except Exception as exc:
            chat_failures[candidate] = f"/api/chat {type(exc).__name__}: {exc}"

    # Only after all installed chat candidates fail, try /api/generate. This avoids
    # wasting another inference on the primary model when an installed backup already
    # returned a valid final answer through /api/chat.
    for candidate in candidates:
        try:
            generate_payload = {
                "model": candidate,
                "prompt": fallback_prompt + "\n\nASSISTANT: Provide the final answer only. Do not output analysis or hidden reasoning.",
                "stream": False,
                "think": False,
                "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "20m"),
                "options": contexts[candidate],
            }
            if fallback_system:
                generate_payload["system"] = fallback_system
            if images:
                generate_payload["images"] = images
            recovery = requests.post(base + "/api/generate", json=generate_payload, timeout=(10, timeout))
            recovery.raise_for_status()
            recovered = recovery.json()
            answer = str(recovered.get("response") or "").strip()
            if answer:
                return candidate, answer
            failures.append(f"{candidate}: {chat_failures.get(candidate, 'chat failed')}; /api/generate returned empty content")
        except Exception as exc:
            failures.append(f"{candidate}: {chat_failures.get(candidate, 'chat failed')}; recovery {type(exc).__name__}: {exc}")

    raise RuntimeError("No installed Ollama model returned final answer text. " + " | ".join(failures))


@app.post("/api/llm/test")
def llm_test(user: User = Depends(current_user)):
    """Test actual model generation, not just the Ollama tags endpoint."""
    model = os.getenv("OLLAMA_MODEL") or "qwen3.5:4b"
    try:
        used_model, reply = _ollama_chat_text(
            [{"role": "system", "content": "You are a connection test. Reply exactly with READY."},
             {"role": "user", "content": "Return the word READY and nothing else."}],
            model=model, num_ctx=1024, num_predict=32, timeout=120, allow_fallback=True)
        preferred_model = os.getenv("OLLAMA_MODEL") or "qwen3.5:4b"
        message = (f"The selected model {used_model} generated a live response." if used_model == preferred_model
                   else f"The selected model could not complete the test; backup model {used_model} generated a live response.")
        return {"available": True, "model": used_model, "preferred_model": preferred_model,
                "used_fallback": used_model != preferred_model, "reply": reply[:120], "message": message}
    except Exception as exc:
        raise HTTPException(503, f"Ollama is reachable only if /api/tags responds; live model generation failed: {exc}") from exc


@app.post("/api/llm/ask")
def llm_ask(payload: AskAIIn, db: Session = Depends(get_db),
            user: User = Depends(require_roles("super_admin", "official", "inspector", "analyst"))):
    """Answer a free-form question using Ollama and a compact snapshot of project records."""
    if not ollama_is_enabled():
        raise HTTPException(503, "Ollama is disabled. Check the Colab Ollama setup and backend logs.")
    question = payload.question.strip()
    if len(question) < 2:
        raise HTTPException(422, "Enter a question containing at least two characters.")

    roads = db.query(RoadSegment).all()
    defects = db.query(Defect).all()
    observations_count = db.query(SensorObservation).count()
    repairs_count = db.query(Repair).count()
    citizen_count = db.query(CitizenReport).count()
    road_status_counts = {name: sum(1 for road in roads if road.status == name)
                          for name in ["Good", "Fair", "Poor", "Critical", "Insufficient data"]}
    top_roads = sorted(
        [road for road in roads if road.observation_count >= 2 and road.status != "Insufficient data"],
        key=lambda road: (road.condition_score, -road.observation_count),
    )[:8]
    recent_defects = sorted(defects, key=lambda item: item.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:12]
    facts = {
        "dataset_note": "Starter/demo records may be synthetic. They are not verified municipal survey data.",
        "database": "MongoDB" if IS_MONGODB else "SQL compatibility database",
        "dashboard": {
            "road_segments": len(roads), "road_condition_bands": road_status_counts,
            "defects": len(defects), "open_defects": sum(1 for item in defects if item.status not in ("Resolved", "Rejected")),
            "sensor_observations": observations_count, "citizen_reports": citizen_count,
            "repair_records": repairs_count,
            "average_condition_score": round(sum(item.condition_score for item in roads if item.observation_count >= 2) /
                max(1, sum(1 for item in roads if item.observation_count >= 2)), 1)
                if any(item.observation_count >= 2 for item in roads) else None,
        },
        "lowest_condition_assessed_roads": [
            {"id": road.id, "name": road.name, "condition_score": road.condition_score,
             "status": road.status, "observations": road.observation_count}
            for road in top_roads
        ],
        "recent_defects": [
            {"id": item.id, "type": item.defect_type, "severity_1_to_5": item.severity,
             "status": item.status, "road_id": item.road_id, "simulated": item.simulated,
             "description": (item.description or "")[:180]}
            for item in recent_defects
        ],
        "limitations": [
            "A citizen report or AI detection is not automatically a verified defect.",
            "The project does not contain measured traffic counts or axle-load data unless separately supplied.",
            "Nearby rainfall or utility lines do not prove the cause of a pothole.",
            "Synthetic records must be labelled as demonstration data.",
        ],
    }
    system_prompt = (
        "You are RoadIntel AI, a helpful assistant for the Smart Road Intelligence project. "
        "Answer the user's actual question directly and clearly; do not produce a generic executive report unless requested. "
        "For questions about current project records, use the supplied context and never invent missing values. "
        "Clearly distinguish stored project facts, synthetic/demo data, and general technical knowledge. "
        "For general questions about programming, databases, AI, road engineering concepts or algorithms, answer normally. "
        "If the context cannot answer a project-specific question, say what record or integration is missing. "
        "Use concise Markdown, explain technical terms in simple language, and do not claim to have queried external services."
    )
    user_prompt = (
        f"PROJECT CONTEXT (JSON):\n{json.dumps(facts, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"USER QUESTION: {question}\n\nAnswer the question above."
    )
    try:
        used_model, answer = _ollama_chat_text(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            model=os.getenv("OLLAMA_MODEL") or "qwen3.5:4b",
            num_ctx=int(os.getenv("OLLAMA_NUM_CTX", "8192")),
            num_predict=1000, timeout=300, allow_fallback=True,
        )
        return {"available": True, "answer": answer, "model": used_model,
                "context_used": True, "question": question}
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        raise HTTPException(503, f"Ollama could not generate an answer for this question. {detail}") from exc


def build_area_facts_only_report(facts: dict, reason: str = "") -> str:
    """Complete deterministic area/route report when Ollama cannot handle the prompt."""
    scope = facts.get("report_scope", {}) or {}
    network = facts.get("road_network", {}) or {}
    defects = facts.get("defects", {}) or {}
    citizens = facts.get("citizen_reports", {}) or {}
    field = facts.get("field_inspection", {}) or {}
    repairs = facts.get("repairs", {}) or {}
    weather = facts.get("weather_context", {}) or {}
    history = weather.get("history", {}) or {}
    forecast = weather.get("forecast_summary", {}) or {}
    current = weather.get("current", {}) or {}
    roads = network.get("segments", []) or []
    def value(item, suffix=""):
        return "Not available" if item is None else f"{item}{suffix}"

    lines = [
        "SMART ROAD INTELLIGENCE — AREA FACTS REPORT",
        f"Report: {facts.get('report_title', 'Road condition and risk report')}.",
        f"Scope: {scope.get('scope', 'Selected road network')}; {network.get('segment_count', len(roads))} road segment(s); "
        f"{facts.get('records_window_days', 'Not specified')} day incident window.",
        f"Road condition filter: {scope.get('road_condition_filter', 'All')}; defect category: "
        f"{scope.get('defect_type_filter', 'All')}; review status: {scope.get('defect_review_filter', 'All')}.",
        ("Selected inspection route: " + " → ".join(scope.get("route_junctions", [])) + ". "
         + f"Algorithm: {scope.get('algorithm', 'Not recorded')}; distance: {value(scope.get('total_distance_km'), ' km')}; "
         + f"maintenance-cost proxy: {value(scope.get('total_maintenance_cost_proxy'), ' units')}.")
        if scope.get("route_junctions") else f"Area label: {scope.get('area_label', 'Not specified')}.",
        f"Generated: {datetime.now(timezone.utc).isoformat()}.",
        "",
        "1. EXECUTIVE OVERVIEW",
        f"The selected network contains {network.get('segment_count', len(roads))} road segment(s) spanning "
        f"{value(network.get('total_mapped_length_km'), ' km')}. "
        f"{network.get('assessed_segments', 0)} segments have sufficient survey evidence; "
        f"{network.get('segments_without_sufficient_evidence', 0)} do not.",
        f"Average condition score for assessed roads only: {value(network.get('average_condition_score_assessed_roads_only'), '/100')}. "
        f"Average confidence on assessed roads: {value(network.get('average_confidence_percent_assessed'), '%')}.",
        "Condition bands: " + ", ".join(f"{key}: {count}" for key, count in (network.get("condition_band_counts") or {}).items()) + ".",
        "",
        "2. ROAD SEGMENT REGISTER",
    ]
    if roads:
        for road in roads:
            lines.append(
                f"- {road.get('name', 'Unnamed road')}: {road.get('status', 'Unclassified')}; "
                f"score {value(road.get('score'), '/100')}; {road.get('observations', 0)} observation(s); "
                f"confidence {value(road.get('confidence_percent'), '%')}; "
                f"source {road.get('source', 'Not recorded')}; "
                f"{'synthetic/demo' if road.get('simulated') else 'recorded/non-demo'} record."
            )
    else:
        lines.append("No road segment details are available in this report scope.")

    lines += [
        "",
        "3. DEFECTS AND CITIZEN REPORTS",
        f"Defects in the selected area and period: {defects.get('count_in_selected_area_and_period', 0)}; "
        f"synthetic records: {defects.get('synthetic_count', 0)}; photo evidence: {defects.get('photo_evidence_count', 0)}.",
        "Defect types: " + json.dumps(defects.get("by_type", {}), ensure_ascii=False) + ".",
        "Defect review statuses: " + json.dumps(defects.get("by_review_status", {}), ensure_ascii=False) + ".",
        f"Citizen reports: {citizens.get('count', 0)}; synthetic reports: {citizens.get('synthetic_count', 0)}; "
        f"with photo: {citizens.get('with_photo', 0)}.",
        "Citizen report statuses: " + json.dumps(citizens.get("by_status", {}), ensure_ascii=False) + ".",
    ]
    if defects.get("examples"):
        lines.append("Selected defect examples (not the complete incident register):")
        lines.extend(
            f"- {item.get('type', 'Defect')}, severity {item.get('severity_1_to_5', '—')}/5, "
            f"{item.get('status', 'Unreviewed')}, confidence {item.get('confidence_percent', '—')}%, "
            f"road {item.get('road_id', 'not linked')}, {'synthetic' if item.get('simulated') else 'recorded'}."
            for item in defects["examples"]
        )
    if citizens.get("examples"):
        lines.append("Selected citizen submissions (not the complete submission register):")
        lines.extend(
            f"- {item.get('type', 'Issue')}: {item.get('status', 'Unknown status')}; "
            f"{'synthetic' if item.get('simulated') else 'resident-submitted'} record."
            for item in citizens["examples"]
        )

    lines += [
        "",
        "4. FIELD INSPECTION AND VIBRATION",
        f"Sensor observations: {field.get('sensor_observations', 0)}; simulated observations: {field.get('simulated_observations', 0)}; "
        f"average recorded speed: {value(field.get('average_speed_kmh'), ' km/h')}.",
        f"Vibration-window events: {field.get('vibration_window_events', 0)}. "
        "Vibration classifications: " + json.dumps(field.get("vibration_class_counts", {}), ensure_ascii=False) + ".",
        "",
        "5. REPAIRS AND MAINTENANCE",
        f"Repair records: {repairs.get('count', 0)}; simulated repair records: {repairs.get('simulated_count', 0)}; "
        f"recorded cost, including demo records: PKR {float(repairs.get('total_recorded_cost_pkr') or 0):,.0f}.",
        "",
        "6. WEATHER CONTEXT",
        f"Source: {weather.get('source', 'Not available')}. Current temperature: {value(current.get('temperature_2m'), ' °C')}; "
        f"humidity: {value(current.get('relative_humidity_2m'), '%')}; wind: {value(current.get('wind_speed_10m'), ' km/h')}.",
        f"Historical period: {history.get('start_date', '—')} to {history.get('end_date', '—')}; "
        f"average temperature: {value(history.get('average_temperature_c'), ' °C')}; "
        f"total rainfall: {value(history.get('total_precipitation_mm'), ' mm')}; "
        f"rainy days: {value(history.get('days_with_rain'))}.",
        "Monthly pattern: " + ("; ".join(
            f"{item.get('month')}: {value(item.get('average_temperature_c'), ' °C')} average temperature, "
            f"{value(item.get('total_precipitation_mm'), ' mm')} rainfall"
            for item in history.get("monthly_summary", [])
        ) or "Not available in the current records."),
        f"7-day forecast summary: average temperature {value(forecast.get('average_temperature_c'), ' °C')}; "
        f"total rainfall {value(forecast.get('total_precipitation_mm'), ' mm')}; rainy days {value(forecast.get('days_with_rain'))}.",
        "Weather history is gridded reanalysis and is not a street-level station measurement.",
        "",
        "7. INFRASTRUCTURE LAYERS",
    ]
    layers = facts.get("infrastructure_layers", []) or []
    if layers:
        lines.extend(f"- {item.get('name')} ({item.get('category')}): {item.get('feature_count', 0)} feature(s); source {item.get('source', 'Not recorded')}." for item in layers)
    else:
        lines.append("No infrastructure overlays are currently included in this report.")

    lines += [
        "",
        "8. DATA QUALITY AND LIMITATIONS",
        "This deterministic report uses the full set of selected road records and the aggregate counts supplied by the database. "
        "Incident, citizen, sensor and repair examples are supporting samples; their totals and breakdowns cover the selected area and date window.",
        "A citizen submission or AI suggestion is not a confirmed defect until field verified. Synthetic/demo records are not verified municipal survey data.",
        "Nearby rainfall or utility infrastructure does not prove the cause of road damage. Condition scores and deterioration trends are limited by the available observations.",
    ]
    if reason:
        lines.append(f"AI generation note: {reason}")
    return "\n".join(lines)


def build_facts_only_report(facts: dict, reason: str = "") -> str:
    """Readable, deterministic report used only when Ollama cannot generate one."""
    if "road_network" in facts:
        return build_area_facts_only_report(facts, reason)
    scope = facts.get("report_scope", {})
    dashboard = facts.get("overall_dashboard", {})
    roads = facts.get("road_condition", {})
    defects = facts.get("defects", {})
    citizens = defects.get("citizen_reports", {})
    field = facts.get("field_operations", {})
    maintenance = facts.get("maintenance", {})
    weather = facts.get("weather_context", {}) or {}
    current = weather.get("current", {}) or {}
    history = weather.get("history", {}) or {}
    historical_daily = history.get("daily", {}) or {}
    forecast = weather.get("forecast_summary", {}) or {}
    forecast_daily = weather.get("forecast", {}) or {}
    utilities = facts.get("infrastructure_overlays", [])
    bands = roads.get("condition_bands", []) or []
    priorities = facts.get("priority_roads", []) or []
    def val(value, suffix=""):
        return "Not available" if value is None else f"{value}{suffix}"
    lines = [
        "SMART ROAD INTELLIGENCE — AUTOMATED FACTS REPORT",
        f"Report area: {scope.get('area', 'Mapped network area')} (approximate centre: {scope.get('latitude', '—')}, {scope.get('longitude', '—')}).",
        f"Generated: {scope.get('generated_at', 'Not recorded')}.",
        ("Selected route: " + " → ".join(scope.get("route_junctions", [])) +
         f". Algorithm: {scope.get('algorithm', 'Not recorded')}. Route distance: {scope.get('total_distance_km', 'Not available')} km. " +
         f"Maintenance-cost proxy: {scope.get('total_maintenance_cost_proxy', 'Not available')} units.") if scope.get("route_junctions") else
        ("Selected roads: " + ", ".join(scope.get("selected_road_names", [])[:30]) + ".") if scope.get("selected_road_names") else
        (f"Area filter: {scope.get('area_label')}. Road-condition filter: {scope.get('road_condition_filter')}. Defect review filter: {scope.get('defect_review_filter')}.") if scope.get("area_label") else "",
        "",
        "1. EXECUTIVE OVERVIEW",
        f"The system currently stores {dashboard.get('segments', roads.get('total_segments', 0))} road-segment record(s), {defects.get('total', 0)} defect record(s), {citizens.get('total', 0)} citizen report(s), and {maintenance.get('repair_records', 0)} repair record(s).",
        f"Average road-condition score among sufficiently assessed segments: {val(roads.get('average_score_assessed_only'), '/100')}. Higher scores indicate better recorded condition.",
        f"Only {roads.get('assessed_segments', 0)} of {roads.get('total_segments', 0)} segments have enough observations for the basic assessment; {roads.get('unassessed_segments', 0)} need more survey data.",
        "",
        "2. ROAD CONDITION",
        "Condition-band counts: " + (", ".join(f"{b.get('name', 'Unknown')}: {b.get('count', 0)}" for b in bands) if bands else "No band counts available."),
        f"Average stored deterioration trend: {val(roads.get('mean_recorded_monthly_deterioration'), ' score points/month')}. This is based on stored trend fields, not a validated long-term prediction.",
        "",
        "3. DEFECTS AND CITIZEN REPORTS",
        f"Defect categories: {json.dumps(defects.get('by_type', {}), ensure_ascii=False)}.",
        f"Defect review statuses: {json.dumps(defects.get('by_review_status', {}), ensure_ascii=False)}.",
        f"Citizen reports with attached evidence: {citizens.get('with_photo', 0)}; synthetic demo illustrations: {citizens.get('synthetic_demo_illustrations', 0)}; non-demo uploaded photos: {citizens.get('uploaded_photos_not_demo', 0)}.",
        "Synthetic illustrations are examples only. They are not real road photographs or verified resident submissions.",
        "",
        "4. WEATHER — RECENT AND EXPECTED",
        f"Weather source: {weather.get('source', 'Not available')}. Current temperature: {val(current.get('temperature_2m'), ' °C')}; relative humidity: {val(current.get('relative_humidity_2m'), ' %')}; wind speed: {val(current.get('wind_speed_10m'), ' km/h')}; current precipitation: {val(current.get('precipitation'), ' mm')}.",
        f"Current weather description: {current.get('weather_description', 'Not available')}.",
        f"Recent period {history.get('start_date', '—')} to {history.get('end_date', '—')}: average temperature {val(history.get('average_temperature_c'), ' °C')}; average relative humidity {val(history.get('average_relative_humidity_percent'), ' %')}; total precipitation {val(history.get('total_precipitation_mm'), ' mm')}; days with rain {val(history.get('days_with_rain'))}.",
        "Recent daily values: " + ("; ".join(f"{day}: mean temperature {val((historical_daily.get('temperature_2m_mean') or [])[i] if i < len(historical_daily.get('temperature_2m_mean') or []) else None, ' °C')}, mean humidity {val((historical_daily.get('relative_humidity_2m_mean') or [])[i] if i < len(historical_daily.get('relative_humidity_2m_mean') or []) else None, ' %')}, precipitation {val((historical_daily.get('precipitation_sum') or [])[i] if i < len(historical_daily.get('precipitation_sum') or []) else None, ' mm')}" for i,day in enumerate(historical_daily.get('time', [])[:14])) if historical_daily.get('time') else "Daily historical breakdown unavailable."),
        f"Next {forecast.get('days', 0)} forecast day(s): average daily temperature {val(forecast.get('average_temperature_c'), ' °C')}; average relative humidity {val(forecast.get('average_relative_humidity_percent'), ' %')}; minimum/maximum temperature {val(forecast.get('minimum_temperature_c'), ' °C')} / {val(forecast.get('maximum_temperature_c'), ' °C')}; total precipitation {val(forecast.get('total_precipitation_mm'), ' mm')}; rainy days {val(forecast.get('days_with_rain'))}; maximum daily wind speed {val(forecast.get('maximum_daily_wind_speed_kmh'), ' km/h')}.",
        "Daily forecast: " + ("; ".join(f"{day}: {((forecast_daily.get('weather_description') or [])[i] if i < len(forecast_daily.get('weather_description') or []) else 'conditions unavailable')}, min/max temperature {val((forecast_daily.get('temperature_2m_min') or [])[i] if i < len(forecast_daily.get('temperature_2m_min') or []) else None, ' °C')} / {val((forecast_daily.get('temperature_2m_max') or [])[i] if i < len(forecast_daily.get('temperature_2m_max') or []) else None, ' °C')}, mean humidity {val((forecast_daily.get('relative_humidity_2m_mean') or [])[i] if i < len(forecast_daily.get('relative_humidity_2m_mean') or []) else None, ' %')}, precipitation {val((forecast_daily.get('precipitation_sum') or [])[i] if i < len(forecast_daily.get('precipitation_sum') or []) else None, ' mm')}, max wind {val((forecast_daily.get('wind_speed_10m_max') or [])[i] if i < len(forecast_daily.get('wind_speed_10m_max') or []) else None, ' km/h')}" for i,day in enumerate(forecast_daily.get('time', [])[:7])) if forecast_daily.get('time') else "Daily forecast details unavailable."),
        "Monthly historical pattern: " + ("; ".join(f"{item.get('month')}: avg temp {val(item.get('average_temperature_c'), ' °C')}, rainfall total {val(item.get('total_precipitation_mm'), ' mm')}, rainy days {val(item.get('rainy_days'))}, average humidity {val(item.get('average_relative_humidity_percent'), ' %')}" for item in history.get('monthly_summary', [])[:12]) if history.get('monthly_summary') else "Monthly historical pattern unavailable."),
        history.get('note', "Historical weather note: values may be unavailable."),
        "Weather is area-level forecast/reanalysis context, not a weather station at each defect location.",
        "",
        "5. MOTORCYCLE AND VIBRATION DATA",
        f"Registered devices: {field.get('devices', 0)}; sensor observations: {field.get('sensor_observations', 0)}; simulated sensor observations: {field.get('simulated_sensor_observations', 0)}.",
        f"Vibration-window events: {field.get('vibration_window_events', 0)}; classifications: {json.dumps(field.get('vibration_classes', {}), ensure_ascii=False)}.",
        f"Vibration model modes: {json.dumps(field.get('vibration_model_modes', {}), ensure_ascii=False)}. Heuristic or synthetic results are not confirmed pothole detections.",
        "",
        "6. MAINTENANCE AND OUTLOOK",
        f"Repair records: {maintenance.get('repair_records', 0)}; recorded cost including synthetic demo entries: PKR {maintenance.get('recorded_cost_pkr_including_demo', 0):,.0f}.",
        f"Average recorded score improvement after repairs: {val(maintenance.get('mean_recorded_improvement'), ' points')}.",
        maintenance.get('outlook_methodology', "Maintenance method not supplied."),
        "Rule-based inspection queue: " + ("; ".join(f"{item.get('road_name', 'Unnamed road')}: {item.get('priority', 'Unranked')} priority, {item.get('recommended_window', 'window not set')}, risk score {val(item.get('risk_score'))}" for item in (maintenance.get('rule_based_outlook') or [])[:8]) if maintenance.get('rule_based_outlook') else "No rule-based inspection queue is available."),
        "30-day and 90-day condition scenarios: " + ("; ".join(f"{item.get('road_name', 'Unnamed road')}: current {val(item.get('current_score'), '/100')}, 30-day scenario {val(item.get('scenario_score_30_days'), '/100')}, 90-day scenario {val(item.get('scenario_score_90_days'), '/100')}" for item in (facts.get('illustrative_condition_scenarios') or [])[:8]) if facts.get('illustrative_condition_scenarios') else "No assessed road has enough trend data to calculate an illustrative scenario."),
        "These are simple linear scenarios from stored trend fields. They are not trained predictions or guarantees.",
        "",
        "7. LOCATION AND UTILITY MAPS",
        f"Uploaded infrastructure layers: {len(utilities)}. " + (", ".join(f"{item.get('name')} ({item.get('category')}, {item.get('features')} feature(s))" for item in utilities) if utilities else "No custom water, gas, sewer or other utility layers are currently uploaded."),
        "Utility proximity is context only. It does not prove that a pipeline leak or excavation caused any road damage.",
        "",
        "8. PRIORITY ROADS",
    ]
    if priorities:
        lines.extend(f"- {item.get('road_name', 'Unnamed road')}: {item.get('status', 'Unclassified')}, score {val(item.get('condition_score'), '/100')}, triage priority {val(item.get('priority_score'))}." for item in priorities[:8])
    else:
        lines.append("No ranked priority-road records are available.")
    lines += ["", "9. DATA QUALITY AND LIMITATIONS",
        "This is a deterministic facts report because Ollama did not complete the requested AI response. It is not an AI-generated interpretation.",
        "Some starter road, defect, motorcycle, repair and citizen records are synthetic and must be distinguished from real field records.",
        "OpenStreetMap provides road geometry, not measured road condition. Weather history is reanalysis; the forecast is model output.",
        "No rainfall, nearby utility, traffic or repair record should be treated as proven cause without verified local evidence. Inspectors must verify every reported issue before operational decisions."]
    if reason:
        lines += ["", f"Ollama status: {reason}"]
    return "\n".join(lines)


@app.post("/api/llm/report")
def llm_report(db: Session = Depends(get_db), user: User = Depends(current_user)):
    stats = summary(db)
    analytics_data = analytics(db)
    roads = db.query(RoadSegment).all()
    defects = db.query(Defect).all()
    reports = db.query(CitizenReport).all()
    repairs = db.query(Repair).all()
    observations = db.query(SensorObservation).all()
    vibration_events = db.query(SensorWindowEvent).all()
    devices = db.query(Device).all()
    layers = db.query(InfrastructureLayer).all()
    assessed = [r for r in roads if r.observation_count >= 2 and r.status != "Insufficient data" and r.condition_score is not None]
    center_lat = sum(r.latitude for r in roads) / len(roads) if roads else 24.89
    center_lon = sum(r.longitude for r in roads) / len(roads) if roads else 67.075
    weather = None
    try:
        weather = fetch_weather_context(center_lat, center_lon, 7)
    except Exception as exc:
        weather = {"source": "Open-Meteo", "available": False, "error": str(exc),
                   "note": "Weather could not be retrieved at report generation time."}
    defect_types = {}
    defect_statuses = {}
    for item in defects:
        defect_types[item.defect_type] = defect_types.get(item.defect_type, 0) + 1
        defect_statuses[item.status] = defect_statuses.get(item.status, 0) + 1
    vibration_classes = {}
    for event in vibration_events:
        vibration_classes[event.classification] = vibration_classes.get(event.classification, 0) + 1
    trends = [float(r.deterioration_per_month or 0) for r in assessed]
    projections = [{"road_name": r.name, "current_score": round(r.condition_score, 1),
        "recorded_monthly_deterioration_points": round(float(r.deterioration_per_month or 0), 2),
        "scenario_score_30_days": round(max(0, min(100, r.condition_score - float(r.deterioration_per_month or 0))), 1),
        "scenario_score_90_days": round(max(0, min(100, r.condition_score - 3 * float(r.deterioration_per_month or 0))), 1),
        "note": "Simple linear scenario from the stored trend field; not a trained prediction."}
        for r in sorted(assessed, key=lambda road: (road.deterioration_per_month or 0), reverse=True)[:8]]
    facts = {
        "report_scope": {"area": "Approximate mapped road-network centre", "latitude": round(center_lat, 5),
                         "longitude": round(center_lon, 5), "generated_at": datetime.now(timezone.utc).isoformat()},
        "overall_dashboard": stats,
        "road_condition": {"total_segments": len(roads), "assessed_segments": len(assessed),
            "unassessed_segments": len(roads)-len(assessed), "average_score_assessed_only": round(sum(r.condition_score for r in assessed)/len(assessed),1) if assessed else None,
            "condition_bands": analytics_data["condition_bands"], "mean_recorded_monthly_deterioration": round(sum(trends)/len(trends),2) if trends else None,
            "data_sources": {"simulated_roads": sum(1 for r in roads if r.simulated), "non_simulated_roads": sum(1 for r in roads if not r.simulated)}},
        "defects": {"total": len(defects), "by_type": defect_types, "by_review_status": defect_statuses,
            "with_evidence_image": sum(1 for d in defects if d.image_url),
            "synthetic_demo_illustrations": sum(1 for d in defects if (d.image_url or "").startswith("/demo-evidence/")),
            "top_severity_events": [{"type": d.defect_type, "severity_1_to_5": d.severity, "confidence": d.confidence,
                "status": d.status, "source": d.source, "simulated": d.simulated, "description": d.description[:240]}
                for d in sorted(defects, key=lambda x:(x.severity,x.confidence), reverse=True)[:12]],
            "citizen_reports": {"total": len(reports), "simulated": sum(1 for r in reports if r.is_simulated),
                "with_photo": sum(1 for r in reports if r.photo_url),
                "synthetic_demo_illustrations": sum(1 for r in reports if (r.photo_url or "").startswith("/demo-evidence/")),
                "uploaded_photos_not_demo": sum(1 for r in reports if r.photo_url and not r.photo_url.startswith("/demo-evidence/")), "statuses": {status:sum(1 for r in reports if r.status==status) for status in sorted({r.status for r in reports})}}},
        "field_operations": {"devices": len(devices), "sensor_observations": len(observations),
            "simulated_sensor_observations": sum(1 for o in observations if o.simulated),
            "vibration_window_events": len(vibration_events), "vibration_classes": vibration_classes,
            "simulated_vibration_events": sum(1 for v in vibration_events if v.simulated),
            "vibration_model_modes": {mode:sum(1 for v in vibration_events if v.mode==mode) for mode in sorted({v.mode for v in vibration_events})}},
        "maintenance": {"repair_records": len(repairs), "simulated_repairs": sum(1 for r in repairs if r.simulated),
            "recorded_cost_pkr_including_demo": round(sum(r.cost_pkr for r in repairs),2),
            "mean_recorded_improvement": round(sum((r.after_score-r.before_score) for r in repairs if r.after_score is not None)/max(1,sum(1 for r in repairs if r.after_score is not None)),1) if any(r.after_score is not None for r in repairs) else None,
            "rule_based_outlook": maintenance_outlook(db)["items"][:8],
            "outlook_methodology": "Rule-based prioritisation using stored condition, deterioration and survey age. It is not a trained predictive model."},
        "priority_roads": analytics_data["priority_roads"][:8],
        "illustrative_condition_scenarios": projections,
        "infrastructure_overlays": [{"name": l.name, "category": l.category, "features": l.feature_count} for l in layers],
        "weather_context": weather,
        "important_limits": ["Starter/demo data is synthetic unless explicitly marked otherwise.",
            "OSM roads show network geometry, not measured road condition.",
            "Historical weather is reanalysis data and may not match conditions at a specific road.",
            "Nearby pipelines, rain or other context do not prove the cause of a pothole.",
            "The rule-based outlook is not a trained predictive model or an engineering guarantee.",
            "AI suggestions and citizen reports require human verification."]}
    # Use the same tested Ollama path as area and route reports. The previous
    # implementation called /api/chat directly and could fail on empty Qwen
    # final-content responses without trying an installed backup model.
    facts["weather_context"] = _report_weather_brief(center_lat, center_lon)
    return _local_report_from_facts(
        facts,
        "Karachi road network executive report",
        "Write a city-wide briefing. Clearly separate assessed roads from roads with insufficient observations. "
        "Discuss positive-condition roads as well as problem areas. Include the supplied 365-day weather pattern, "
        "the next 7-day forecast, repair history, citizen reports, evidence provenance and actionable priorities.",
    )


def _report_weather_brief(latitude: float, longitude: float):
    """Fetch annual weather context once and avoid duplicating the same arrays in the prompt."""
    try:
        raw = fetch_weather_context(latitude, longitude, 365)
        history = raw.get("history", {})
        history_brief = {
            "start_date": history.get("start_date"), "end_date": history.get("end_date"),
            "days_available": history.get("days_available"),
            "average_temperature_c": history.get("average_temperature_c"),
            "average_relative_humidity_percent": history.get("average_relative_humidity_percent"),
            "total_precipitation_mm": history.get("total_precipitation_mm"),
            "days_with_rain": history.get("days_with_rain"),
            "monthly_summary": history.get("monthly_summary", []),
            "note": history.get("note")}
        return {
            "source": raw.get("source"), "attribution": raw.get("attribution"),
            "coordinates": {"latitude": latitude, "longitude": longitude},
            "current": raw.get("current"), "history": history_brief,
            "forecast_summary": raw.get("forecast_summary"),
            "forecast": raw.get("forecast", {}),
            "method_note": "Historical weather is gridded reanalysis and may differ from street-level measurements."}
    except Exception as exc:
        return {"source": "Open-Meteo", "available": False,
                "error": str(exc), "method_note": "Weather could not be retrieved for this report."}


def _compact_report_facts_for_model(facts: dict, *, include_record_details: bool = True) -> dict:
    """Build a prompt-only view; the full, unmodified facts remain available to the user."""
    compact = json.loads(json.dumps(facts, ensure_ascii=False, default=str))
    weather = compact.get("weather_context")
    if isinstance(weather, dict):
        # Older payloads can contain aliases that repeat identical annual and weekly arrays.
        weather.pop("last_365_days", None)
        weather.pop("next_7_days", None)

    scope = compact.get("report_scope")
    if isinstance(scope, dict):
        selected_ids = scope.pop("selected_road_ids", []) or []
        selected_names = scope.pop("selected_road_names", []) or []
        if selected_ids:
            scope["selected_road_count"] = len(selected_ids)
        if selected_names:
            scope["selected_road_name_count"] = len(selected_names)
            scope["selected_road_name_sample"] = selected_names[:12]

    road_network = compact.get("road_network")
    if isinstance(road_network, dict):
        # The same names are already present in the segment rows and report scope.
        road_network.pop("road_names", None)
        segments = road_network.get("segments") or []
        if include_record_details:
            road_network["segments"] = [{key: item.get(key) for key in (
                "name", "score", "status", "observations", "confidence_percent", "simulated", "source"
            ) if key in item} for item in segments if isinstance(item, dict)]
        else:
            # All aggregate counts still represent every selected road; this compact
            # sample helps the model identify the strongest and weakest examples.
            valid = [item for item in segments if isinstance(item, dict)]
            scored = [item for item in valid if item.get("score") is not None]
            scored.sort(key=lambda item: float(item.get("score", 101)))
            lowest = scored[:12]
            sample = lowest + [item for item in scored[-5:] if item not in lowest]
            road_network["segments"] = [{key: item.get(key) for key in (
                "name", "score", "status", "observations", "confidence_percent", "simulated"
            ) if key in item} for item in sample]
            road_network["detail_note"] = (
                "Aggregate counts and averages cover every selected road segment; "
                "the displayed road rows are a compact sample for prioritisation."
            )

    # Detailed examples support the totals; they must not crowd the actual summary.
    for parent, key, limit in (
        ("defects", "examples", 12), ("citizen_reports", "examples", 10),
        ("field_inspection", "events", 12), ("repairs", "examples", 10),
    ):
        section = compact.get(parent)
        if isinstance(section, dict) and isinstance(section.get(key), list):
            section[key] = [
                {field: (str(value)[:120] if field == "description" else value)
                 for field, value in item.items()
                 if field != "description" or include_record_details}
                for item in section[key][:limit] if isinstance(item, dict)
            ]
    return compact


def _estimate_prompt_tokens(messages: list[dict]) -> int:
    """Conservative prompt-size estimate for mixed prose and JSON data."""
    prompt_chars = sum(len(str(message.get("content") or "")) for message in messages)
    return max(1, math.ceil(prompt_chars / 3.2))


def _local_report_from_facts(facts: dict, title: str, extra_instructions: str = ""):
    """Use Ollama with context-aware data compaction; always retain full source facts."""
    model = os.getenv("OLLAMA_MODEL") or "qwen3.5:4b"
    if not ollama_is_enabled():
        reason = "Ollama is disabled or did not pass the launcher health check."
        return {"available": False, "report_mode": "facts-only fallback", "model": model,
                "report": build_facts_only_report(facts, reason), "error": reason, "facts_used": facts}
    try:
        system_prompt = (
            "You are a senior road-infrastructure analyst writing for a normal citizen and city manager. "
            "Write a polished, easy-to-read executive report in Markdown. Begin with a 3–5 sentence executive summary. "
            "Use clear headings, short paragraphs, concise bullets and a small table only when it helps. "
            "Explain technical terms in simple English. Cover useful supplied facts: roads, condition scores, defects, "
            "citizen reports, inspection activity, vibration events, repairs, utility layers and weather. "
            "Explain what is good, concerning, unknown and what should happen next. Describe monthly climate patterns "
            "only from supplied monthly values. Include the 7-day forecast when supplied. Mark synthetic/demo records. "
            "A citizen report is not a confirmed defect. Nearby rainfall or utility lines do not prove the cause of damage. "
            "Do not invent missing measurements, averages, budgets, dates or causal explanations. Say 'Not available in the current records' "
            "when a value is missing. End with a Data quality and limitations section. " + extra_instructions
        )
        try:
            configured_context = max(2048, int(os.getenv("OLLAMA_NUM_CTX", "8192")))
        except (TypeError, ValueError):
            configured_context = 8192
        try:
            maximum_context = max(4096, min(int(os.getenv("OLLAMA_MAX_CONTEXT", "16384")), 32768))
        except (TypeError, ValueError):
            maximum_context = 16384
        output_tokens = 1800

        def make_messages(prompt_facts: dict):
            facts_json = json.dumps(prompt_facts, ensure_ascii=False, separators=(",", ":"))
            return [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Write the report titled: {title}. Use only the following project facts:\n" + facts_json}
            ]

        prompt_facts = _compact_report_facts_for_model(facts, include_record_details=True)
        messages = make_messages(prompt_facts)
        estimated_context = _estimate_prompt_tokens(messages) + output_tokens + 512
        if estimated_context > maximum_context:
            # Strip descriptive example rows and use a compact road sample. The
            # full, unmodified facts remain attached to the returned report.
            prompt_facts = _compact_report_facts_for_model(facts, include_record_details=False)
            messages = make_messages(prompt_facts)
            estimated_context = _estimate_prompt_tokens(messages) + output_tokens + 512
        if estimated_context > maximum_context:
            raise RuntimeError(
                f"The full report is too large for the configured Ollama context "
                f"({estimated_context:,} estimated tokens; maximum {maximum_context:,}). "
                "Increase OLLAMA_MAX_CONTEXT or select a smaller road area."
            )

        request_context = min(maximum_context, max(configured_context, estimated_context))
        used_model, report_text = _ollama_chat_text(
            messages, model=model, num_ctx=request_context,
            num_predict=output_tokens, timeout=600, allow_fallback=True)
        return {"available": True, "report_mode": "Ollama AI report", "model": used_model,
                "report": report_text, "facts_used": facts}
    except Exception as exc:
        reason = str(exc)
        return {"available": False, "report_mode": "facts-only fallback", "model": model,
                "report": build_facts_only_report(facts, reason), "error": reason, "facts_used": facts}


def _records_near_road_set(items, selected_roads, selected_ids, threshold_m=650):
    anchors = [(float(r.latitude), float(r.longitude)) for r in selected_roads]
    result = []
    for item in items:
        if getattr(item, "road_id", None) in selected_ids:
            result.append(item); continue
        lat, lon = getattr(item, "latitude", None), getattr(item, "longitude", None)
        if lat is None or lon is None:
            continue
        if any(distance_m(float(lat), float(lon), a, b) <= threshold_m for a, b in anchors):
            result.append(item)
    return result


def _build_area_facts(db: Session, selected_roads: list[RoadSegment], title: str,
                      defect_type: str = "All", days: int = 90, report_scope: dict | None = None,
                      review_status: str = "All"):
    road_ids = {r.id for r in selected_roads}
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    all_defects = db.query(Defect).all()
    nearby_defects = _records_near_road_set(all_defects, selected_roads, road_ids, 650)
    if defect_type and defect_type != "All":
        nearby_defects = [d for d in nearby_defects if d.defect_type == defect_type]
    if review_status and review_status != "All":
        nearby_defects = [d for d in nearby_defects if d.status == review_status]
    nearby_defects = [d for d in nearby_defects if (d.created_at is None or (d.created_at.replace(tzinfo=timezone.utc) if d.created_at.tzinfo is None else d.created_at) >= cutoff)]
    all_citizen = db.query(CitizenReport).all()
    citizen = _records_near_road_set(all_citizen, selected_roads, road_ids, 650)
    citizen = [r for r in citizen if r.created_at is None or (r.created_at.replace(tzinfo=timezone.utc) if r.created_at.tzinfo is None else r.created_at) >= cutoff]
    observations = _records_near_road_set(db.query(SensorObservation).all(), selected_roads, road_ids, 650)
    observations = [o for o in observations if o.observed_at is None or (o.observed_at.replace(tzinfo=timezone.utc) if o.observed_at.tzinfo is None else o.observed_at) >= cutoff]
    window_events = [e for e in db.query(SensorWindowEvent).all()
                     if e.latitude is not None and e.longitude is not None and any(
                         distance_m(e.latitude, e.longitude, r.latitude, r.longitude) <= 650 for r in selected_roads)]
    window_events = [e for e in window_events if e.created_at is None or (e.created_at.replace(tzinfo=timezone.utc) if e.created_at.tzinfo is None else e.created_at) >= cutoff]
    repairs = db.query(Repair).filter(Repair.road_id.in_(road_ids)).all() if road_ids else []
    if selected_roads:
        center_lat = sum(r.latitude for r in selected_roads)/len(selected_roads)
        center_lon = sum(r.longitude for r in selected_roads)/len(selected_roads)
    else:
        center_lat, center_lon = 24.89, 67.075
    assessed = [r for r in selected_roads if r.observation_count >= 2 and r.status != "Insufficient data"]
    band_counts = {band:sum(1 for r in selected_roads if r.status == band)
                   for band in ("Good", "Fair", "Poor", "Critical", "Insufficient data")}
    type_counts, status_counts, vibration_counts, citizen_statuses = {}, {}, {}, {}
    for item in nearby_defects:
        type_counts[item.defect_type] = type_counts.get(item.defect_type, 0) + 1
        status_counts[item.status] = status_counts.get(item.status, 0) + 1
    for item in window_events:
        vibration_counts[item.classification] = vibration_counts.get(item.classification, 0) + 1
    for item in citizen:
        citizen_statuses[item.status] = citizen_statuses.get(item.status, 0) + 1
    layers = db.query(InfrastructureLayer).all()
    return {
        "report_title": title, "report_scope": report_scope or {},
        "records_window_days": days,
        "road_network": {"segment_count": len(selected_roads), "road_names": [r.name for r in selected_roads],
            "total_mapped_length_km": round(sum(r.length_km for r in selected_roads),2),
            "condition_band_counts": band_counts,
            "average_condition_score_assessed_roads_only": round(sum(r.condition_score for r in assessed)/len(assessed),1) if assessed else None,
            "assessed_segments": len(assessed), "segments_without_sufficient_evidence": len(selected_roads)-len(assessed),
            "average_confidence_percent_assessed": round(sum(r.confidence for r in assessed)/len(assessed)*100,1) if assessed else None,
            "segments": [{"name":r.name,"score":round(r.condition_score,1) if r.observation_count else None,
                "status":r.status,"observations":r.observation_count,"confidence_percent":round(r.confidence*100),
                "last_surveyed":dt_iso(r.last_surveyed),"monthly_trend_points":r.deterioration_per_month,
                "simulated":r.simulated,"source":r.source} for r in selected_roads]},
        "defects": {"count_in_selected_area_and_period":len(nearby_defects),"by_type":type_counts,
            "by_review_status":status_counts,"synthetic_count":sum(1 for d in nearby_defects if d.simulated),
            "photo_evidence_count":sum(1 for d in nearby_defects if d.image_url),
            "examples":[{"road_id":d.road_id,"type":d.defect_type,"severity_1_to_5":d.severity,
                "confidence_percent":round(d.confidence*100),"status":d.status,"source":d.source,
                "simulated":d.simulated,"reported_at":dt_iso(d.created_at),"description":d.description[:180]} for d in nearby_defects[:20]]},
        "citizen_reports": {"count":len(citizen),"by_status":citizen_statuses,
            "synthetic_count":sum(1 for r in citizen if r.is_simulated),
            "with_photo":sum(1 for r in citizen if r.photo_url),
            "examples":[{"type":r.defect_type,"status":r.status,"simulated":r.is_simulated,
                "reported_at":dt_iso(r.created_at),"description":r.description[:180]} for r in citizen[:15]]},
        "field_inspection": {"sensor_observations":len(observations),
            "simulated_observations":sum(1 for o in observations if o.simulated),
            "average_speed_kmh":round(sum(o.speed_kmh for o in observations)/len(observations),1) if observations else None,
            "vibration_window_events":len(window_events),"vibration_class_counts":vibration_counts,
            "events":[{"classification":e.classification,"confidence_percent":round((e.confidence or 0)*100),
                "model_mode":e.mode,"simulated":e.simulated,"recorded_at":dt_iso(e.created_at)} for e in window_events[:20]]},
        "repairs": {"count":len(repairs),"simulated_count":sum(1 for r in repairs if r.simulated),
            "total_recorded_cost_pkr":round(sum(r.cost_pkr for r in repairs),2),
            "examples":[{"road_id":r.road_id,"repair_type":r.repair_type,"before_score":r.before_score,
                "after_score":r.after_score,"cost_pkr":r.cost_pkr,"date":dt_iso(r.repaired_at),"simulated":r.simulated} for r in repairs[:15]]},
        "infrastructure_layers": [{"name":l.name,"category":l.category,"feature_count":l.feature_count,
            "source":l.source_filename,"demo_layer":l.name.startswith("DEMO") } for l in layers],
        "weather_location": {"latitude":round(center_lat,5),"longitude":round(center_lon,5)},
        "important_notes": ["All starter records are synthetic unless marked as real/recorded.",
            "A citizen report is not a confirmed defect until field verified.",
            "Weather archive values are gridded reanalysis, not roadside station measurements.",
            "Nearby utility infrastructure and rainfall do not prove a defect's cause.",
            "Road deterioration figures are simple stored trend values, not a validated remaining-life prediction."]
    }


@app.post("/api/llm/area-report")
def llm_area_report(payload: AreaReportIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    all_roads = db.query(RoadSegment).all()
    if payload.road_ids:
        unknown = sorted(set(payload.road_ids) - {r.id for r in all_roads})
        if unknown:
            raise HTTPException(400, "Unknown road segment IDs: " + ", ".join(unknown[:8]))
        selected = [r for r in all_roads if r.id in set(payload.road_ids)]
    else:
        selected = all_roads
    area_label = payload.area_label.strip()
    if area_label:
        token = area_label.casefold()
        selected = [r for r in selected if token in f"{r.name} {r.from_node} {r.to_node}".casefold()]
        if not selected:
            raise HTTPException(400, f"No road segments matched area or junction search '{area_label}'. Try a shorter place or road name.")
    if payload.road_status and payload.road_status != "All":
        selected = [r for r in selected if r.status == payload.road_status]
    if not selected:
        raise HTTPException(400, "No road segments match the selected area and road-condition filters. Clear one filter or choose another area.")
    title = f"Road condition and risk report — {area_label}" if area_label else ("Road condition and risk report — selected road area" if payload.road_ids else "Karachi road network executive report")
    facts = _build_area_facts(db, selected, title, payload.defect_type, payload.days,
        {"scope": "selected road segments" if payload.road_ids else "entire available network",
         "area_label": area_label or "Not specified",
         "selected_road_ids": payload.road_ids, "selected_road_names": [r.name for r in selected],
         "road_condition_filter": payload.road_status, "defect_review_filter": payload.review_status,
         "defect_type_filter": payload.defect_type, "record_period_days": payload.days,
         "weather_archive_days": 365}, review_status=payload.review_status)
    facts["weather_context"] = _report_weather_brief(
        facts["weather_location"]["latitude"], facts["weather_location"]["longitude"])
    result = _local_report_from_facts(facts, title,
        "Make this a place-specific report. State the exact selected area, road condition, defect review and date filters near the top. "
        "Discuss both the healthy and weak segments, not only the worst cases.")
    return result


@app.post("/api/llm/route-report")
def llm_route_report(payload: RouteReportIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    unknown = [node for node in payload.path if node not in G]
    if unknown:
        raise HTTPException(400, "Route contains unknown junctions: " + ", ".join(unknown[:8]))
    road_ids, route_anchors, route_names = set(), [], []
    for node in payload.path:
        lat, lon = G.nodes[node].get("pos", (G.nodes[node].get("latitude"), G.nodes[node].get("longitude")))
        if lat is not None and lon is not None: route_anchors.append((float(lat), float(lon)))
        route_names.append(node)
    edge_facts = []
    for start, end in zip(payload.path, payload.path[1:]):
        edge = G.get_edge_data(start, end) or {}
        rid = edge.get("road_id")
        if rid: road_ids.add(str(rid))
        a = G.nodes[start].get("pos"); b = G.nodes[end].get("pos")
        if a and b: route_anchors.append(((float(a[0])+float(b[0]))/2, (float(a[1])+float(b[1]))/2))
        edge_facts.append({"from":start,"to":end,"road_id":rid,"distance_km":round(float(edge.get("length_km",0)),2),
            "maintenance_cost_proxy":round(float(edge.get("cost",0)),2),"risk_level":edge.get("risk"),
            "source":edge.get("source", graph_payload().get("source"))})
    route_roads = [r for r in db.query(RoadSegment).all() if r.id in road_ids]
    # Include nearby segments along the route corridor when imported map IDs differ.
    all_roads = db.query(RoadSegment).all()
    for road in all_roads:
        if road.id in road_ids: continue
        if any(distance_m(road.latitude,road.longitude,lat,lon)<=600 for lat,lon in route_anchors):
            route_roads.append(road)
    route_roads = list({r.id:r for r in route_roads}.values())
    facts = _build_area_facts(db, route_roads, "Motorcycle inspection route intelligence report", "All", 365,
        {"scope":"roads on and near the selected inspection route","route_junctions":route_names,
         "algorithm":payload.algorithm,"targets_ordered":payload.targets_ordered,
         "total_distance_km":payload.total_distance_km,"total_maintenance_cost_proxy":payload.total_cost_units,
         "route_edges":edge_facts,"weather_archive_days":365})
    # Replace the road-centre anchor with the route corridor centroid.
    weather_lat = sum(p[0] for p in route_anchors)/len(route_anchors) if route_anchors else 24.89
    weather_lon = sum(p[1] for p in route_anchors)/len(route_anchors) if route_anchors else 67.075
    facts["weather_location"] = {"latitude":round(weather_lat,5),"longitude":round(weather_lon,5)}
    facts["weather_context"] = _report_weather_brief(weather_lat, weather_lon)
    result = _local_report_from_facts(facts, "Motorcycle inspection route intelligence report",
        "Write a route-by-route brief. Explain each selected stop, the road evidence near it, defects and repairs, "
        "inspection priorities, the previous year's monthly weather and rainfall patterns, and the next 7-day forecast. "
        "Discuss the selected route locations, not the whole city. Note when a route node has no direct survey data.")
    return result


# ---------- Background report jobs ----------
# A report can take longer than a reverse-proxy request window when Ollama is
# generating a long answer or Open-Meteo is retrieving the annual archive. Keep
# generation on the backend and let the browser poll a short status endpoint.
_REPORT_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="roadintel-report")
_REPORT_JOB_LOCK = Lock()
_REPORT_JOBS: dict[str, dict] = {}
_REPORT_JOB_TTL_SECONDS = 2 * 60 * 60


def _report_job_update(job_id: str, **values):
    with _REPORT_JOB_LOCK:
        job = _REPORT_JOBS.get(job_id)
        if job is not None:
            job.update(values)
            job["updated_at"] = datetime.now(timezone.utc).isoformat()


def _execute_report_job(job_id: str, kind: str, payload: dict):
    _report_job_update(job_id, status="running", progress="Collecting road records, inspection evidence and weather context…")
    try:
        with SessionLocal() as job_db:
            if kind == "area-report":
                result = llm_area_report(AreaReportIn(**payload), db=job_db, user=None)
            elif kind == "route-report":
                result = llm_route_report(RouteReportIn(**payload), db=job_db, user=None)
            elif kind == "summary":
                result = llm_report(db=job_db, user=None)
            else:
                raise ValueError(f"Unknown report job type: {kind}")
        report_text = str(result.get("report") or "").strip() if isinstance(result, dict) else ""
        if not report_text:
            raise RuntimeError("The report generator returned an empty report. Check the backend and Ollama logs.")
        _report_job_update(job_id, status="completed", progress="Report ready.", result=result, error=None)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail, ensure_ascii=False)
        _report_job_update(job_id, status="failed", progress="Report could not be prepared.", error=detail)
    except Exception as exc:
        _report_job_update(job_id, status="failed", progress="Report generation failed.",
                           error=f"{type(exc).__name__}: {exc}")


def _start_report_job(kind: str, payload: dict, user: User):
    now = datetime.now(timezone.utc)
    job_id = secrets.token_urlsafe(18)
    with _REPORT_JOB_LOCK:
        expired = []
        for key, job in _REPORT_JOBS.items():
            try:
                updated = datetime.fromisoformat(job.get("updated_at", job.get("created_at", now.isoformat())))
                if (now - updated).total_seconds() > _REPORT_JOB_TTL_SECONDS:
                    expired.append(key)
            except Exception:
                expired.append(key)
        for key in expired:
            _REPORT_JOBS.pop(key, None)
        _REPORT_JOBS[job_id] = {
            "job_id": job_id, "kind": kind, "owner_id": user.id,
            "status": "queued", "progress": "Waiting for the report worker…",
            "created_at": now.isoformat(), "updated_at": now.isoformat(),
            "result": None, "error": None,
        }
    _REPORT_EXECUTOR.submit(_execute_report_job, job_id, kind, dict(payload))
    return {"job_id": job_id, "kind": kind, "status": "queued",
            "progress": "Your report has been queued. You can keep this page open while it is prepared."}


@app.post("/api/llm/jobs/area-report")
def start_area_report_job(payload: AreaReportIn, user: User = Depends(current_user)):
    return _start_report_job("area-report", payload.model_dump(), user)


@app.post("/api/llm/jobs/route-report")
def start_route_report_job(payload: RouteReportIn, user: User = Depends(current_user)):
    return _start_report_job("route-report", payload.model_dump(), user)


@app.post("/api/llm/jobs/summary")
def start_summary_report_job(user: User = Depends(current_user)):
    return _start_report_job("summary", {}, user)


@app.get("/api/llm/jobs/{job_id}")
def get_report_job(job_id: str, user: User = Depends(current_user)):
    with _REPORT_JOB_LOCK:
        job = _REPORT_JOBS.get(job_id)
        if job is None or job.get("owner_id") != user.id:
            raise HTTPException(404, "Report job not found or no longer available")
        # Return a shallow copy so callers cannot mutate shared job state.
        return {key: value for key, value in job.items() if key != "owner_id"}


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
    model = os.getenv("OLLAMA_MODEL") or "qwen3.5:4b"
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    if not ollama_is_enabled():
        raise HTTPException(503, "Ollama is not ready. Check the Colab Ollama installation and model test logs.")
    prompt = ("Review this road-surface photograph for possible visible road defects. Return: "
              "(1) visible observations, (2) possible defect category from pothole, longitudinal crack, "
              "transverse crack, alligator cracking, rough surface, raised manhole, or unclear, "
              "(3) visual evidence, (4) uncertainty and alternative explanations, (5) recommended human verification. "
              "Do not invent GPS, depth, dimensions, cause, or engineering severity. If uncertain, say so. "
              "This is a triage suggestion, not a confirmed defect.")
    try:
        encoded = base64.b64encode(raw).decode("ascii")
        used_model, answer = _ollama_chat_text(
            [{"role": "user", "content": prompt}], model=model, images=[encoded],
            num_ctx=4096, num_predict=1200, timeout=300, allow_fallback=True)
        return {"available": True, "model": used_model, "review": answer,
                "warning": "Vision-language output can miss defects or misread visual patterns. A field inspector must verify it."}
    except Exception as exc:
        raise HTTPException(503, f"Ollama image review failed. Check /content/ollama-server.log. Details: {exc}") from exc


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


# ---------- Colab single-origin frontend serving ----------
# In Colab, Vite builds with VITE_API_BASE="" and this FastAPI process serves
# both the SPA and /api. One Cloudflare tunnel avoids split-origin/tunnel races.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _frontend_file(relative_path: str):
    dist = FRONTEND_DIST.resolve()
    candidate = (dist / relative_path).resolve()
    try:
        candidate.relative_to(dist)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


@app.get("/", include_in_schema=False)
def serve_frontend():
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(503, "Frontend build is missing. Run npm install and npm run build in the frontend folder.")
    return FileResponse(index)


@app.get("/{asset_path:path}", include_in_schema=False)
def serve_frontend_assets(asset_path: str):
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(404, "Frontend is not built")
    # Existing JS/CSS/images are served directly. Unknown client-side routes fall back to index.html.
    asset = _frontend_file(asset_path)
    if asset is not None:
        return FileResponse(asset)
    if asset_path.startswith(("api/", "demo-evidence/")) or Path(asset_path).suffix:
        raise HTTPException(404, "Asset not found")
    return FileResponse(index)

"""Karachi demonstration graph plus five university-search concepts.
The starter graph is explicitly simulated. Optional OSMnx can replace it with OSM road data.
"""
from __future__ import annotations
import math, heapq, json, os
import networkx as nx

# === UNIVERSITY CONCEPT 5: STATE-SPACE REPRESENTATION ===
# Each graph node is a road junction/state. Each edge is a road segment/action with
# distance, estimated maintenance cost, condition, risk, and segment identifier.
DEMO_NODES = {
    "Saddar": (24.8615, 67.0099), "Clifton": (24.8138, 67.0305),
    "Gulshan": (24.9260, 67.0822), "Nazimabad": (24.9274, 67.0359),
    "Korangi": (24.8090, 67.1200), "PECHS": (24.8730, 67.0640),
    "Airport": (24.9065, 67.1600), "North Nazimabad": (24.9500, 67.0500),
    "Lyari": (24.8850, 66.9900), "Malir": (24.8800, 67.1800),
    "Shahrah-e-Faisal": (24.8750, 67.0900), "Jinnah": (24.8780, 67.0300),
    "Gulistan-e-Jauhar": (24.9150, 67.1100), "Bahadurabad": (24.8830, 67.0670),
}
DEMO_EDGES = [
    # The balanced risk values intentionally include good, fair, poor and critical
    # examples so the interface can demonstrate every condition colour.
    ("Saddar", "Clifton", 4.2, 1), ("Saddar", "PECHS", 2.4, 1), ("Saddar", "Lyari", 3.5, 4),
    ("Saddar", "Nazimabad", 5.2, 2), ("PECHS", "Shahrah-e-Faisal", 2.8, 2),
    ("PECHS", "Gulshan", 5.0, 2), ("Clifton", "Korangi", 6.0, 3),
    ("Shahrah-e-Faisal", "Airport", 7.0, 2), ("Shahrah-e-Faisal", "Malir", 8.2, 4),
    ("Gulshan", "Airport", 7.2, 1), ("Gulshan", "North Nazimabad", 5.5, 1),
    ("Nazimabad", "North Nazimabad", 2.1, 3), ("Nazimabad", "Jinnah", 3.0, 2),
    ("Jinnah", "Saddar", 2.5, 1), ("Korangi", "Malir", 8.0, 4),
    ("Lyari", "Jinnah", 3.4, 4), ("Gulshan", "Shahrah-e-Faisal", 3.3, 2),
    ("Gulshan", "Gulistan-e-Jauhar", 3.4, 2), ("Gulistan-e-Jauhar", "Airport", 5.1, 2),
    ("PECHS", "Bahadurabad", 1.7, 1), ("Bahadurabad", "Gulshan", 3.0, 1),
    ("Clifton", "Jinnah", 5.4, 1), ("Korangi", "Airport", 12.5, 3),
    ("Malir", "Airport", 5.4, 2), ("Gulistan-e-Jauhar", "Malir", 8.2, 2),
    ("North Nazimabad", "Bahadurabad", 4.8, 3), ("Bahadurabad", "Shahrah-e-Faisal", 2.7, 2),
    ("Lyari", "Clifton", 5.0, 5), ("Jinnah", "PECHS", 2.2, 1),
    ("Jinnah", "Bahadurabad", 4.4, 2), ("Korangi", "Shahrah-e-Faisal", 8.5, 3),
    ("Malir", "Gulistan-e-Jauhar", 6.2, 2), ("Nazimabad", "Gulshan", 4.1, 2),
    ("Airport", "Jinnah", 8.1, 4),
]
G = nx.Graph()


def _haversine(a: str, b: str) -> float:
    p1, p2 = G.nodes[a]["pos"], G.nodes[b]["pos"]
    lat1, lon1, lat2, lon2 = map(math.radians, [p1[0], p1[1], p2[0], p2[1]])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def load_demo_graph():
    G.clear()
    for name, pos in DEMO_NODES.items():
        G.add_node(name, pos=pos, latitude=pos[0], longitude=pos[1], source="simulated")
    for idx, (a, b, length, risk) in enumerate(DEMO_EDGES, 1):
        # Cost is a transparent proxy: distance × a risk multiplier, not a real PKR estimate.
        cost = length * (1.0 + risk * 0.22)
        G.add_edge(a, b, length_km=length, risk=risk, cost=cost,
                   condition=max(0, 100 - risk * 17), road_id=f"DEMO-{idx:03d}", source="simulated")
    return G


load_demo_graph()


def save_graph_cache(path: str | None = None):
    path = path or os.getenv("SMARTROAD_GRAPH_CACHE") or os.path.join(os.path.dirname(__file__), "..", "data", "karachi_osm_network.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(graph_payload(), handle, ensure_ascii=False)
    return path


def load_graph_payload(payload: dict) -> bool:
    """Load a bounded, validated road graph snapshot without corrupting the active graph."""
    if not isinstance(payload, dict) or payload.get("source") != "OpenStreetMap":
        return False
    nodes_data, edges_data = payload.get("nodes"), payload.get("edges")
    if not isinstance(nodes_data, list) or not isinstance(edges_data, list):
        return False
    # Imports are capped at 2,500 nodes / roughly a few thousand edges. Refuse
    # oversized or malformed snapshots instead of exhausting memory at startup.
    if not nodes_data or not edges_data or len(nodes_data) > 5000 or len(edges_data) > 15000:
        return False
    candidate = nx.Graph()
    try:
        for node in nodes_data:
            node_id = str(node["id"])
            lat, lon = float(node["latitude"]), float(node["longitude"])
            if not node_id or not math.isfinite(lat) or not math.isfinite(lon):
                return False
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return False
            candidate.add_node(node_id, pos=(lat, lon), latitude=lat, longitude=lon, source="OpenStreetMap")
        for edge in edges_data:
            a, b = str(edge["from"]), str(edge["to"])
            if a not in candidate or b not in candidate or a == b:
                continue
            length = float(edge.get("length_km", 1))
            cost = float(edge.get("cost", length * 1.3))
            risk = float(edge.get("risk", 2))
            condition = float(edge.get("condition", 0))
            if not all(math.isfinite(value) for value in (length, cost, risk, condition)) or length <= 0 or cost < 0 or risk < 0:
                continue
            geometry = edge.get("geometry")
            if geometry is not None:
                if not isinstance(geometry, list) or len(geometry) > 10000:
                    geometry = None
                else:
                    safe_geometry = []
                    for point in geometry:
                        if not isinstance(point, (list, tuple)) or len(point) != 2:
                            safe_geometry = []
                            break
                        lat, lon = float(point[0]), float(point[1])
                        if not math.isfinite(lat) or not math.isfinite(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                            safe_geometry = []
                            break
                        safe_geometry.append([lat, lon])
                    geometry = safe_geometry if len(safe_geometry) >= 2 else None
            # If parallel OSM links collapse to the same graph pair, preserve the
            # shorter link; for this import their cost proxy scales with distance.
            existing = candidate.get_edge_data(a, b)
            if existing and existing.get("length_km", float("inf")) <= length:
                continue
            candidate.add_edge(a, b, road_id=edge.get("road_id"),
                road_name=edge.get("road_name", "OSM road"), length_km=length,
                risk=risk, cost=cost, condition=condition,
                source="OpenStreetMap", geometry=geometry)
        if not candidate.nodes or not candidate.edges:
            return False
        largest_component = max(nx.connected_components(candidate), key=len)
        candidate = candidate.subgraph(largest_component).copy()
        G.clear()
        G.add_nodes_from(candidate.nodes(data=True))
        G.add_edges_from(candidate.edges(data=True))
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def load_graph_cache(path: str | None = None) -> bool:
    path = path or os.getenv("SMARTROAD_GRAPH_CACHE") or os.path.join(os.path.dirname(__file__), "..", "data", "karachi_osm_network.json")
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        if load_graph_payload(payload):
            return True
    except Exception:
        pass
    load_demo_graph()
    return False


def heuristic(a: str, b: str) -> float:
    # Scaled straight-line distance is a conservative heuristic for demo-edge weights; for OSM, road lengths are used.
    return _haversine(a, b) * 0.4


def _reconstruct(parent: dict, goal: str) -> list[str]:
    path = [goal]
    while path[-1] in parent:
        path.append(parent[path[-1]])
    return list(reversed(path))


def _result(path: list[str], algorithm: str, explored: list[str], weight: str) -> dict:
    edges = []
    total = 0.0
    for u, v in zip(path, path[1:]):
        data = G[u][v]
        value = float(data.get(weight, data.get("length_km", 1.0)))
        total += value
        edges.append({"from": u, "to": v, "road_id": data.get("road_id"),
                      "length_km": round(float(data.get("length_km", value)), 3),
                      "cost": round(float(data.get("cost", value)), 3), "risk": data.get("risk", 1)})
    return {"algorithm": algorithm, "path": path, "edges": edges, "explored": explored,
            "total_distance_km": round(sum(e["length_km"] for e in edges), 3),
            "total_cost_units": round(sum(e["cost"] for e in edges), 3),
            "objective_value": round(total, 3), "hops": len(edges), "optimality_note": {
                "astar": "Shortest distance for the current graph when the edge lengths and heuristic are valid.",
                "ucs": "Minimum accumulated maintenance-cost units; cost is a demo proxy, not a monetary quote.",
                "bfs": "Minimum number of road connections (hops), not minimum distance.",
                "greedy": "Heuristic-only exploration; fast in some cases but not guaranteed optimal."
            }[algorithm]}


# === UNIVERSITY CONCEPT 1: A* SEARCH ===
# f(n) = g(n) + h(n): accumulated road length plus a lower-bound distance heuristic.
def astar(start: str, goal: str) -> dict:
    frontier = [(heuristic(start, goal), 0.0, start)]
    best = {start: 0.0}
    parent = {}
    explored = []
    closed = set()
    while frontier:
        _, g_cost, current = heapq.heappop(frontier)
        if g_cost > best.get(current, float("inf")) or current in closed:
            continue
        closed.add(current)
        explored.append(current)
        if current == goal:
            break
        for nxt, data in G[current].items():
            tentative = g_cost + float(data.get("length_km", 1))
            if tentative < best.get(nxt, float("inf")):
                best[nxt] = tentative
                parent[nxt] = current
                heapq.heappush(frontier, (tentative + heuristic(nxt, goal), tentative, nxt))
    if goal not in closed:
        raise nx.NetworkXNoPath(f"No road path exists from {start} to {goal}")
    return _result(_reconstruct(parent, goal), "astar", explored, "length_km")


# === UNIVERSITY CONCEPT 2: UNIFORM COST SEARCH (UCS) ===
# UCS always expands the frontier state with the smallest accumulated edge cost g(n).
def ucs(start: str, goal: str) -> dict:
    frontier = [(0.0, start)]
    best = {start: 0.0}
    parent = {}
    explored = []
    closed = set()
    while frontier:
        cost, current = heapq.heappop(frontier)
        if cost > best.get(current, float("inf")) or current in closed:
            continue
        closed.add(current)
        explored.append(current)
        if current == goal:
            break
        for nxt, data in G[current].items():
            candidate = cost + float(data.get("cost", data.get("length_km", 1)))
            if candidate < best.get(nxt, float("inf")):
                best[nxt] = candidate
                parent[nxt] = current
                heapq.heappush(frontier, (candidate, nxt))
    if goal not in closed:
        raise nx.NetworkXNoPath(f"No road path exists from {start} to {goal}")
    return _result(_reconstruct(parent, goal), "ucs", explored, "cost")


# === UNIVERSITY CONCEPT 3: BREADTH-FIRST SEARCH (BFS) ===
# BFS visits all adjacent nodes first, then the next layer; each edge has equal hop cost.
def bfs(start: str, goal: str) -> dict:
    from collections import deque
    queue = deque([start])
    seen = {start}
    parent = {}
    explored = []
    while queue:
        current = queue.popleft()
        explored.append(current)
        if current == goal:
            break
        for nxt in sorted(G.neighbors(current)):
            if nxt not in seen:
                seen.add(nxt)
                parent[nxt] = current
                queue.append(nxt)
    if goal not in seen:
        raise nx.NetworkXNoPath(f"No road path exists from {start} to {goal}")
    return _result(_reconstruct(parent, goal), "bfs", explored, "length_km")


# === UNIVERSITY CONCEPT 4: GREEDY BEST-FIRST SEARCH ===
# Greedy selects the frontier state with the smallest h(n); it ignores path cost g(n).
def greedy(start: str, goal: str) -> dict:
    frontier = [(heuristic(start, goal), start)]
    parent = {}
    seen = {start}
    explored = []
    while frontier:
        _, current = heapq.heappop(frontier)
        explored.append(current)
        if current == goal:
            break
        for nxt in sorted(G.neighbors(current)):
            if nxt not in seen:
                seen.add(nxt)
                parent[nxt] = current
                heapq.heappush(frontier, (heuristic(nxt, goal), nxt))
    if goal not in seen:
        raise nx.NetworkXNoPath(f"No road path exists from {start} to {goal}")
    return _result(_reconstruct(parent, goal), "greedy", explored, "length_km")


ALGORITHMS = {
    "astar": (astar, "A* Search", "Distance-optimal route using g(n) + h(n)."),
    "ucs": (ucs, "Uniform Cost Search", "Lowest accumulated maintenance-cost proxy."),
    "bfs": (bfs, "Breadth-First Search", "Fewest road connections; ignores edge distance."),
    "greedy": (greedy, "Greedy Best-First", "Heuristic-only; not guaranteed to be optimal."),
}


def calculate_route(start: str, goal: str, algorithm: str) -> dict:
    if algorithm not in ALGORITHMS:
        raise ValueError("Unknown algorithm. Choose astar, ucs, bfs, or greedy.")
    if start not in G or goal not in G:
        raise ValueError("Start or destination is not in the current road graph.")
    if start == goal:
        return {"algorithm": algorithm, "path": [start], "edges": [], "explored": [start],
                "total_distance_km": 0, "total_cost_units": 0, "objective_value": 0, "hops": 0}
    return ALGORITHMS[algorithm][0](start, goal)


def graph_payload() -> dict:
    nodes = [{"id": n, "latitude": G.nodes[n]["pos"][0], "longitude": G.nodes[n]["pos"][1],
              "source": G.nodes[n].get("source", "simulated")} for n in G.nodes]
    edges = []
    for a, b, d in G.edges(data=True):
        pa, pb = G.nodes[a]["pos"], G.nodes[b]["pos"]
        edges.append({"from": a, "to": b, "road_id": d.get("road_id"),
                      "road_name": d.get("road_name", f"{a} – {b} corridor"),
                      "latitude": (pa[0] + pb[0]) / 2, "longitude": (pa[1] + pb[1]) / 2,
                      "length_km": float(d.get("length_km", 1)), "risk": d.get("risk", 1),
                      "condition": d.get("condition", 70), "cost": float(d.get("cost", 1)),
                      "source": d.get("source", "simulated"),
                      "geometry": d.get("geometry")})
    return {"nodes": nodes, "edges": edges, "source": next(iter(G.nodes(data=True)))[1].get("source", "simulated") if G.nodes else "unknown"}


def import_osm_karachi() -> dict:
    """Import a connected, capacity-capped central Karachi driving-network extract.

    The complete Karachi polygon can be very large for a free Colab runtime. Fetch a 12 km
    network-distance extract around Saddar, then retain the nearest nodes by network
    distance so the result stays connected and does not select an arbitrary node slice.
    """
    try:
        import osmnx as ox
    except ImportError as exc:
        raise RuntimeError("OSMnx is optional. Install backend/requirements-geospatial.txt first.") from exc

    # A 12 km network-distance extract around Saddar keeps the import useful yet
    # realistic for the free Colab memory/time budget. It is not the full Karachi polygon.
    downloaded = ox.graph_from_point((24.8615, 67.0099), dist=12000, dist_type="network",
                                     network_type="drive", simplify=True, retain_all=False)
    undirected = ox.convert.to_undirected(downloaded)
    if not undirected.nodes or not undirected.edges:
        raise RuntimeError("OpenStreetMap returned an empty driving network.")

    # Karachi city-centre anchor. Keep the nearest 2,500 nodes by network distance.
    anchor = ox.distance.nearest_nodes(undirected, X=67.0099, Y=24.8615)
    network_distances = nx.single_source_dijkstra_path_length(undirected, anchor, weight="length")
    selected = [node for node, _ in sorted(network_distances.items(), key=lambda item: item[1])[:2500]]
    clipped = undirected.subgraph(selected).copy()
    if not clipped.nodes or not clipped.edges:
        raise RuntimeError("No connected OSM road section could be created near the Karachi centre.")
    # Keep exactly one connected subgraph. The network-distance selection should be
    # connected, but this protects the planner from disconnected edge fragments.
    largest_component = max(nx.connected_components(clipped), key=len)
    clipped = clipped.subgraph(largest_component).copy()

    candidate = nx.Graph()
    for node_id, data in clipped.nodes(data=True):
        candidate.add_node(str(node_id), pos=(float(data["y"]), float(data["x"])),
                           latitude=float(data["y"]), longitude=float(data["x"]), source="OpenStreetMap")
    count = 0
    for u, v, data in clipped.edges(data=True):
        su, sv = str(u), str(v)
        length = max(0.01, float(data.get("length", 1000)) / 1000)
        name = data.get("name", "OSM road")
        if isinstance(name, list):
            name = ", ".join(str(part) for part in name)
        geometry = None
        geom = data.get("geometry")
        if geom is not None and hasattr(geom, "coords"):
            geometry = [[float(lat), float(lon)] for lon, lat in geom.coords]
        risk = 2.0
        existing = candidate.get_edge_data(su, sv)
        if existing and existing.get("length_km", float("inf")) <= length:
            continue
        candidate.add_edge(su, sv, length_km=length, risk=risk, cost=length * 1.3,
                           condition=0, road_id=f"OSM-{su}-{sv}", road_name=str(name),
                           source="OpenStreetMap", geometry=geometry)
        count += 1
    if not candidate.nodes or not candidate.edges:
        raise RuntimeError("OSM returned no usable roads; the current graph was left unchanged.")
    G.clear()
    G.add_nodes_from(candidate.nodes(data=True))
    G.add_edges_from(candidate.edges(data=True))
    save_graph_cache()
    return {"nodes": len(G.nodes), "edges": G.number_of_edges(), "source": "OpenStreetMap",
            "extract_note": "Connected central-Karachi network slice capped at 2,500 nodes for free-runtime performance."}

# University demonstration guide

## What the project demonstrates

RoadIntel models a road network as a weighted graph and uses four classic search strategies to plan or explore motorcycle inspection routes. The fifth required concept, state-space representation, defines the graph model used by every search strategy.

## The five required concepts

### 1. State-space representation

- **State / node:** a road junction or road-network point, represented by a stable node ID and latitude/longitude.
- **Action / edge:** travelling along a road segment between two connected nodes.
- **Edge attributes:** road length in kilometres, estimated maintenance-cost units, risk, condition evidence, road ID, and optional road geometry.
- **Initial state:** the selected motorcycle or inspection starting junction.
- **Goal state:** the selected inspection destination.
- **Path cost:** depends on the algorithm: road distance for A*, maintenance-cost proxy for UCS, number of connections for BFS, and heuristic priority for Greedy Best-First.

The exact implementation is in `backend/app/graph.py`, beginning with `UNIVERSITY CONCEPT 5: STATE-SPACE REPRESENTATION`.

### 2. A* Search

A* chooses the next state with the smallest `f(n) = g(n) + h(n)`. `g(n)` is the road distance already travelled. `h(n)` is a scaled straight-line geographic distance to the destination. The scale is deliberately conservative so the heuristic does not overestimate the remaining road distance. On the graph's non-negative distance weights, the selected route is distance-optimal when the heuristic remains admissible.

### 3. Uniform Cost Search (UCS)

UCS expands the state with the lowest accumulated `g(n)`. Here each edge has a maintenance-cost proxy calculated from road distance and a risk multiplier. The result minimizes this proxy, not a real government repair quotation or PKR budget.

### 4. Breadth-First Search (BFS)

BFS uses a FIFO queue. It fully explores the current connection-depth before moving to the next depth. It finds a path with the fewest road links (hops), but it does not minimize kilometres or maintenance cost. It is useful for exploring nearby connected streets.

### 5. Greedy Best-First Search

Greedy Best-First Search selects the frontier node with the smallest heuristic distance to the goal. It does not include the distance already travelled. It can be quick, but it is not guaranteed to find the shortest or cheapest path.

## How to demonstrate in the UI

1. Sign in using the demo administrator locally, or the password you entered in the Colab launcher.
2. Open **Inspection routes**. Choose a start, destination, and algorithm.
3. Run the four algorithms using the same start and destination.
4. Compare the displayed route, explored node order, hops, distance, and cost units.
5. Explain why BFS might choose fewer links while A* chooses fewer kilometres, and why UCS may choose a route with lower cost proxy.
6. Open **System Settings** and import the central Karachi OpenStreetMap extract when network access is available. Repeat the route experiment on that graph.

## What is real and what is simulated

- The bundled named Karachi corridors, initial condition scores, starter defects, devices, example citizen report, and example repair are synthetic teaching records.
- The optional OSMnx operation downloads real OpenStreetMap street geometry around Saddar. It does **not** provide condition scores, traffic, repair, pipeline, drainage, or verified defect observations.
- Imported OSM edges start as **Insufficient data**, with zero observations and zero confidence.
- The multi-stop inspection plan orders selected targets by supplied priority and routes each leg with A*. The complete multi-stop order is a heuristic, not an exact travelling-salesperson solution.
- Sensor readings can be simulated or supplied through the API. A vibration anomaly alone is not proof of a pothole.
- Ollama Qwen vision can describe an uploaded image but is not a trained, calibrated road-damage detector. The optional YOLO endpoint uses compatible trained weights; Colab can fetch an external RDD-YOLO checkpoint. YOLO output is still an AI suggestion. If saved with GPS coordinates, it appears in the defect review queue as `Needs review` and must be verified by staff.

## Source-code search terms

Search in `backend/app/graph.py` for:

- `UNIVERSITY CONCEPT 1: A* SEARCH`
- `UNIVERSITY CONCEPT 2: UNIFORM COST SEARCH (UCS)`
- `UNIVERSITY CONCEPT 3: BREADTH-FIRST SEARCH (BFS)`
- `UNIVERSITY CONCEPT 4: GREEDY BEST-FIRST SEARCH`
- `UNIVERSITY CONCEPT 5: STATE-SPACE REPRESENTATION`

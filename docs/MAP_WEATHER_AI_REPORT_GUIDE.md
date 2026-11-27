# RoadIntel user guide: map, weather, utilities and reports

This guide explains what the dashboard displays in plain language. The same key map explanations are also available in the **How to use** page and as an overlay on **Live road map**.

## 1. Open the full-screen map

Choose **Live road map** in the left sidebar. The map takes over the browser window so the data is easier to inspect. Use the **Back to …** button in the top-right to close the map and return to the section that opened it.

### Map colours and symbols

| Symbol | Meaning |
|---|---|
| Green road line | Good recorded condition, score 80–100 |
| Yellow road line | Fair recorded condition, score 60–79 |
| Orange road line | Poor recorded condition, score 35–59 |
| Red road line | Critical recorded condition, score below 35 |
| Grey road line | Insufficient condition evidence; it is **not** a score of zero |
| Red circle | A defect report or detection marker; circle size indicates its reported severity, not the actual size of the hole |
| Dark dot | A road junction / graph node used by the routing algorithms |
| Thick bright-green line | The currently calculated inspection route |
| Coloured utility line / point | Geometry from a user-uploaded utility GeoJSON layer |

The line colour is based on the stored road condition record. OpenStreetMap supplies road geometry; it does not measure potholes or pavement quality. A grey road means the application has not received enough independent observations to assess it.

### Clicking and filtering

Click a road line to see its name, score, condition band, observation count, confidence and data source. Click a red circle to see the defect category, review status, confidence, description and any attached demo or user photo. Click a utility feature to see its layer name and source attributes.

The search field filters road names, defects and junction IDs. Use the three separate drop-downs to filter road condition, defect review status and defect type. The checkboxes turn road lines, defect markers, junction dots and utility overlays on or off. The Utility map list can hide individual uploaded layers without deleting them.

The weather chip displays current area-level conditions from Open-Meteo at the approximate centre of the mapped road network. It is not a roadside weather station reading.

## 2. Add water, gas or other utility maps

Open **Utility map layers** from the sidebar. Give the layer a useful name, choose the type (water, gas, sewer, drainage, electricity, telecom or custom), select a colour, and upload a `.geojson` or `.json` file.

The application accepts GeoJSON coordinates in **WGS84 / EPSG:4326** (longitude first, latitude second). If you have a shapefile, open it in QGIS, set the project/layer CRS to EPSG:4326, then export/save as GeoJSON. Do not simply rename a `.shp` file to `.geojson`.

Two synthetic test files are included:

- `examples/utility-layers/demo-water-lines.geojson`
- `examples/utility-layers/demo-gas-pipeline.geojson`

Upload those files first to see how the feature works. Their coordinates and pipe attributes are made-up examples, not real Karachi utility records. Uploaded utility layers are available only to staff/analyst roles; citizens do not receive them because utility maps can contain sensitive infrastructure information.

A utility line near a pothole may be relevant context, but it does not prove that a leak, excavation or pipeline caused that pothole. Compare accurate dates, locations, work permits and field evidence before drawing conclusions.

## 3. Weather data

The system calls Open-Meteo directly from the backend and requires no API key. It retrieves:

- Current temperature, apparent temperature, humidity, precipitation, wind and weather description.
- Recent daily historical/reanalysis averages for temperature and relative humidity, total rainfall and rainy-day count.
- A seven-day forecast with daily weather descriptions, temperature range and mean, humidity, precipitation and maximum wind speed.

Weather values describe the approximate network centre. Historical values are model/reanalysis estimates and forecasts are model output, not direct readings at each road segment. Open-Meteo attribution is displayed in the application. The free API is intended for non-commercial use; commercial deployments must review Open-Meteo's terms.

## 4. AI executive report

Open **AI Copilot** and select **Generate executive summary**. When Ollama and the configured Qwen model are healthy, the model writes a detailed report from stored application facts. It is prompted to cover:

1. Network overview and report area.
2. Average road score, assessed vs unassessed segments and condition bands.
3. Defect categories, statuses, high-severity records and evidence images.
4. Current weather, recent averages/rainfall and daily seven-day forecast.
5. Device and sensor counts, vibration-window classifications and source labels.
6. Repair records/costs and rule-based inspection priorities.
7. Simple 30-/90-day condition scenarios from stored trend values.
8. Uploaded utility layers and location context.
9. Recommended inspections, missing information and data-quality limitations.

The language model is instructed to use only supplied facts, explain units, identify missing values and distinguish synthetic data from field records. It must not claim that rain or a nearby pipeline caused a defect without proof.

If Ollama cannot start or the configured model is missing, the AI Copilot returns a **facts-only fallback report**. That report is assembled by the application from actual database and weather response fields; it is clearly labelled as not AI-generated. Refresh model status after restoring Ollama.

## 5. What the other pages do

- **Overview:** quick counts and current network summary.
- **Inspection routes:** demonstrates A*, Uniform Cost Search (UCS), Breadth-First Search (BFS), Greedy Best-First Search and state-space representation on the road graph.
- **Road segments:** road condition and evidence register.
- **Defect register:** staff review queue for reports / possible defects. Verification is a separate step.
- **Motorcycle fleet:** device list, raw sensor observations and multi-sample vibration-window predictions.
- **Citizen reports:** submissions and photos. A citizen can see only their own submissions; staff roles review the queue.
- **Repair verification:** records repair work and before/after observations.
- **Survey coverage:** distinguishes mapped roads from segments that actually have enough condition observations.
- **Maintenance outlook:** rule-based inspection priority only; not a trained road-life prediction.
- **Analytics & exports:** charts and CSV exports for supported registers.
- **Root-cause context:** shows evidence availability and missing data. It does not establish causation.
- **Image detection:** optional YOLO bounding boxes when approved trained weights are installed; otherwise Ollama can perform descriptive visual review when the vision-capable model is available.
- **Ignore system:** location/category exclusions for noisy repeat alerts; it does not erase raw observations.
- **System settings:** network source, backend/database status, role management and audit trail.

## 6. Synthetic samples and real data

The bundled pothole evidence illustrations and demo road/device/repair/citizen records are labelled synthetic. They are included to make the interface demonstrable before field data is collected. They are not real street photos, verified government records or training samples for a real classifier. Real uploaded citizen photos remain separate and protected by role/owner access checks.

Before using the system for municipal maintenance decisions, collect and label real Karachi data, calibrate the motorcycle sensors, validate the models and road scores with engineers, and review all reports in the field.

## 7. Generate a report for one road area

Open **AI copilot**. Select either the whole available network or **Only selected road segments**. In selected mode, search the road list, tick the road segments to include, and use the **Map** action beside a road to inspect it before choosing. You can also type a locality, junction or road-name fragment in **Area / locality / junction search**; this matches names in the current graph and is not a drawn administrative boundary. Combine this with the road-condition band, defect-review status, defect category and 30 / 90 / 180 / 365-day incident window.

The report's source-facts section records the exact selected road names and filters. Weather context uses the approximate centre of the selected roads and includes a 365-day monthly archive summary plus the seven-day forecast. Historical data is gridded reanalysis and is not a weather-station reading at each road. If the selected filters match no roads, the service returns an error instead of silently generating a city-wide report.

## 8. Open records directly on the map

Use the **Map**, **View on map**, **View point** or **View area** action beside a defect, citizen report, sensor event, maintenance item, survey gap or analytics queue entry. The full map opens, centres on that record and highlights it in the feature inspector. The top-right **Back to …** button closes the map and returns to the section that opened it. Clicking the same item again refreshes the map focus.

The map filters are independent: road condition, defect review status and defect category. Use the layer switches to show or hide roads, defects, citizen reports, vibration events, junctions and utility overlays. The map legend explains each colour and marker. A marker is a report or event, not proof that the physical defect has been verified.

## 9. Create a location-specific ignore rule

Open **Ignore system** and click directly on the map in the left panel. The red pin and radius circle move to that point, and the latitude/longitude fields update. Choose the category, radius, reason and optional expiry before saving. The right panel lists existing rules; **Show this point on map** recentres the picker on a saved rule. Ignore rules suppress only matching categories in the configured radius; they do not delete evidence and should be used only for documented recurring false positives.

## 10. Route briefing

Calculate a single-destination route or a multi-stop motorcycle inspection mission in **Inspection routes**. Then choose **Generate AI route briefing** below the calculated route. The report is scoped to the route junctions, route edges and road segments near the route corridor. It includes route distance and algorithm, road-condition evidence, reported defects, sensor and inspection records, repairs, available utility context, a month-by-month 365-day weather overview and the next seven-day forecast. Where a route junction has no direct road survey, the report should say so instead of inventing a condition score.

The briefing uses Ollama when it is ready. If local AI is offline, the application can return a clearly labelled facts-only route briefing; this fallback is generated from saved facts and is not an AI-written narrative.

## 11. Demonstration-data coverage

The starter data includes 34 synthetic road links with Good, Fair, Poor and Critical condition bands, sample defect records in several review states, citizen reports with synthetic SVG evidence, motorcycle sensor readings, vibration-window events, repair records, devices and six synthetic utility-map layers. The Overview page includes a Good-condition road list so the demonstration shows positive examples as well as maintenance priorities. Synthetic sample records and utility geometry must not be presented as verified Karachi infrastructure data.

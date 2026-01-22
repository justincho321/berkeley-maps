# Project Roadmap

## Vision
Build a UC Berkeley-focused multimodal navigation experience that mirrors Google Maps features, optimizes for student-specific constraints (walking, scootering, safety, incline), and exposes an agentic AI layer to adapt routing in real-time.

## Phases
1. **Data Foundation**
   - Pull walking + bike graphs for Berkeley via OSMnx.
   - Store canonical bounding boxes and cache serialized graphs for faster reloads.
   - Augment nodes/edges with elevation (SRTM) and metadata (access restrictions, lighting, safety notes).
2. **Cost Modeling & Routing Core**
   - Define modular edge weight components (distance, grade, safety, weather penalty).
   - Implement Dijkstra + A* wrappers with pluggable heuristics and profile performance on campus-sized graphs.
   - Add validation notebooks/tests to ensure routes stay on legal paths and respect constraints (e.g., no scooters on certain walkways).
3. **Service + API Layer**
   - Create Python services (FastAPI or simple module) exposing routing requests, scenario configs, and diagnostics.
   - Introduce caching for common origin/destination pairs.
4. **Streamlit + Folium UI**
   - Build sidebar inputs for origin/destination, mode (walk/scoot), and constraint sliders.
   - Render Folium maps with interactive markers and polyline overlays; update dynamically per user request.
   - Support mobile-friendly layout + session state for pseudo-PWA feel.
5. **Agentic AI Integration**
   - Use LangChain/OpenAI function-calling to translate natural-language intent into structured routing configs.
   - Add an "Optimization Agent" that inspects runtime metrics and suggests heuristic tweaks or cost weights.
   - Optionally allow agent to pull lightweight external context (weather, safety notices) and adjust weights.
6. **Deployment & Iteration**
   - Package requirements + Streamlit entrypoint for community.cloud deployment.
   - Set up telemetry/logging for route requests to refine costs.
   - Plan future expansions (crowdsourced hazards, scooter battery modeling, etc.).

## Immediate Next Steps
1. Create virtual environment + install `osmnx`, `networkx`, `streamlit`, `folium`, `streamlit-folium`, `elevation`, `pyproj`.
2. Implement a reusable script to download and cache the Berkeley walk graph (1 km radius) and save to `data/raw/`.
3. Prototype elevation annotation function and persist enriched graph to `data/processed/`.
4. Scaffold Streamlit app with sidebar inputs and an empty Folium map placeholder.
5. Wire the routing script into the UI for basic origin/destination selection (manual lat/lon or named waypoints).

## Tracking
- Use `docs/` for design notes and agent prompts.
- Keep notebooks (`notebooks/`) for exploratory analysis.
- Write unit tests around cost calculators before layering AI-driven adjustments.

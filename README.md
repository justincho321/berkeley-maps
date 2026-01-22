# Berk Maps
An approachable UC Berkeley routing playground that mirrors Google Maps-style navigation for walkers and scooter riders, computes effort-aware ETAs, and experiments with an agentic AI layer for constraint reasoning.

## Why this project
- **Tangible domain:** Routing around campus is easy to verify visually and against lived experience.
- **Core CS concepts:** Graph theory (OSMnx/NetworkX), optimization (Dijkstra, A*), lightweight GIS, and Streamlit UI work.
- **AI playground:** Natural-language intent parsing, weight tuning, and optimization insights via an agent framework (LangChain/OpenAI Assistants, etc.).

## Planned stack
| Layer | Tech |
| --- | --- |
| Data ingestion | OSMnx, Elevation/SRTM, Pandas |
| Graph + routing | NetworkX, custom weight modules, caching via Parquet/GraphML |
| UI | Streamlit + Folium + `streamlit-folium` |
| Agentic helpers | LangChain (tool calling), OpenAI/GPT endpoints |

## Getting started
1. **Create environment**
   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install --upgrade pip
   ```
2. **Install project deps** (will grow; for now core geospatial stack)
   ```powershell
   pip install osmnx networkx streamlit folium streamlit-folium elevation rasterio shapely pyproj matplotlib scikit-learn requests
   ```
3. **Download a merged walk/bike graph** (`src/fetch_graph.py` now composes multiple network types and keeps `surface`/`smoothness` tags so mode-specific penalties have data to act on)
   ```powershell
   python -m src.fetch_graph --dist 1200 --network-types walk bike --output data/raw/berkeley_walk.graphml
   ```
   Add additional types (e.g., `all` or `all_private`) if your OSMnx version supports them—the script will warn and skip any unrecognized types. Pass `--drop-islands` if you only want the largest connected component; otherwise every spur and courtyard stays so scooter mode can find street detours.
4. **Enrich the cached graph with elevation + grades** (first run downloads the needed SRTM tile to `data/elevation/`; use `--force-dem` to refresh)
   ```powershell
   python -m src.enrich_elevation --input data/raw/berkeley_walk.graphml --output data/processed/berkeley_walk_elevated.graphml
   ```
5. **Download the UC Berkeley building catalog** (OpenStreetMap footprints cached under `data/places/`)
   ```powershell
   python -m src.fetch_places
   ```
   This uses OSMnx to geocode the campus boundary, pull every building polygon tagged `building=*`, and cache them in `data/places/ucb_buildings.geojson`. The Streamlit search expander will fall back to a tiny built-in list if the download is skipped.
6. **Try a sample route** (Foothill → Dwinelle example; adjust coords as needed)
   ```powershell
   python -m src.route --orig-lat 37.8750 --orig-lon -122.2549 --dest-lat 37.870556 --dest-lon -122.260556 --mode walk
   ```
   This writes a GeoJSON to `data/processed/route.geojson` and an HTML preview to `data/processed/route_map.html`, and prints the distance in miles plus the estimated travel time based on the mode's default speed profile.
7. **Launch the Streamlit UI** (interactive Folium map + sidebar controls)
   ```powershell
   streamlit run app.py
   ```
   Use the sidebar to tweak coordinates and switch between walk/scoot cost functions; the latest route is drawn on the map, shows both distance (miles) and ETA, and is exportable via GeoJSON/HTML.
   The "Search by building name" expander lets you type a landmark like "Soda" or "Sproul" and autofill both coordinates without copy/pasting lat/lon pairs.

## Day-to-day workflow
Once the environment is set up, these are the only commands you need to keep the data fresh and run the app:

1. **Activate the virtualenv** (from the repo root):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. **(Optional) Refresh the merged graph** whenever OSM data changes or you tweak connector parameters:
   ```powershell
   python -m src.fetch_graph --dist 1200 --network-types walk bike --output data/raw/berkeley_walk.graphml
   ```
3. **(Optional) Re-enrich with elevation** after refreshing the raw graph:
   ```powershell
   python -m src.enrich_elevation --input data/raw/berkeley_walk.graphml --output data/processed/berkeley_walk_elevated.graphml
   ```
4. **Run ad-hoc route checks** (helpful to smoke-test new heuristics):
   ```powershell
   python -m src.route --orig-lat 37.8750 --orig-lon -122.2549 --dest-lat 37.870556 --dest-lon -122.260556 --mode walk
   ```
5. **Start the Streamlit UI**:
   ```powershell
   streamlit run app.py
   ```

Feel free to skip steps 2–3 if you only need to tweak UI code; just activate the env and rerun Streamlit.

## Repository layout (in progress)
```
berk-maps/
├── README.md
├── docs/
│   └── roadmap.md
├── data/
│   ├── raw/            # cached OSMnx downloads
│   ├── processed/      # elevation-enriched graphs
│   ├── elevation/      # clipped SRTM rasters (GeoTIFF)
│   └── places/         # official UC Berkeley building catalog (GeoJSON)
├── src/
│   ├── __init__.py
│   ├── fetch_graph.py        # download & merge multimodal graphs + keep surface tags
│   ├── enrich_elevation.py   # clip SRTM DEM + add node/edge attributes
│   ├── weights.py            # edge weight functions per mode
│   └── route.py              # CLI + programmatic routing helpers
├── app.py                    # Streamlit + Folium UI entry point
├── app.py              # Streamlit UI entry point
└── requirements.txt
```

## Next milestones
1. Finish the `src.fetch_graph` helper to pull + cache the Berkeley walk graph.
2. Enrich edges with elevation-aware costs and benchmark A* vs Dijkstra.
3. Scaffold `app.py` (Streamlit) with sidebar text inputs and Folium map placeholder.
4. Integrate LangChain agent that takes natural language ("flat scooter route from Foothill to Dwinelle") and returns structured routing parameters.

## References
- [OSMnx docs](https://osmnx.readthedocs.io/)
- [Streamlit Folium component](https://github.com/randyzwitch/streamlit-folium)
- [Elevation/SRTM CLI](https://pypi.org/project/elevation/)
- [LangChain tools](https://python.langchain.com/)

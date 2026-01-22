from __future__ import annotations

from pathlib import Path

import folium
import osmnx as ox
import streamlit as st
from folium.features import CustomIcon
from streamlit_folium import st_folium

from src.locations import all_places, format_place
from src.route import compute_route, DEFAULT_GRAPH

DEFAULT_ORIGIN = (37.8750, -122.2549)  # Foothill
DEFAULT_DEST = (37.870556, -122.260556)    # Dwinelle
ORIGIN_ICON_PATH = Path("data/images/oski2.png")
DEST_ICON_PATH = Path("data/images/orangepin1.png")
MAX_ICON_WIDTH = 56
MAX_ICON_HEIGHT = 56
CONNECTOR_TAG = "scooter_connector"
CONNECTOR_COLOR = "#ff7f0e"
FEET_PER_METER = 3.28084
COORD_WIDGET_DEFAULTS = {
    "orig_lat_input": DEFAULT_ORIGIN[0],
    "orig_lon_input": DEFAULT_ORIGIN[1],
    "dest_lat_input": DEFAULT_DEST[0],
    "dest_lon_input": DEFAULT_DEST[1],
}

st.set_page_config(page_title="Berk Maps Route Explorer", layout="wide")
st.title("Berk Maps Route Explorer")
st.caption("Visualize UC Berkeley walking vs. scooting routes on the processed OSMnx graph.")

graph_path = Path(DEFAULT_GRAPH)
if not graph_path.exists():
    st.error("Processed graph missing. Run `python -m src.enrich_elevation` first.")
    st.stop()


for widget_key, default_value in COORD_WIDGET_DEFAULTS.items():
    st.session_state.setdefault(widget_key, default_value)


def place_lookup(container, label_prefix: str, lat_key: str, lon_key: str):
    select_key = f"{label_prefix.lower()}_choice"
    catalog_options = [None] + list(all_places())

    def _format(option):
        if option is None:
            return f"Type or Select a {label_prefix.lower()}…"
        return format_place(option)

    selection = container.selectbox(
        f"{label_prefix} building",
        options=catalog_options,
        format_func=_format,
        key=select_key,
    )

    if selection is None:
        container.caption("Tip: open the dropdown and type to filter by name.")
        return

    st.session_state[lat_key] = selection.latitude
    st.session_state[lon_key] = selection.longitude
    container.caption(f"{label_prefix} set to {selection.name}.")


def tight_divider(container, top_px: int = 4, bottom_px: int = 8):
    container.markdown(
        f"<hr style='margin-top:{top_px}px;margin-bottom:{bottom_px}px;border:1px solid #e0e0e0;' />",
        unsafe_allow_html=True,
    )


def _png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as fh:
        header = fh.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a valid PNG file")
    width = int.from_bytes(header[16:20], "big")
    height = int.from_bytes(header[20:24], "big")
    return width, height


def _make_icon(path: Path, anchor_offset: int = 0) -> CustomIcon:
    width, height = _png_size(path)
    scale = min(MAX_ICON_WIDTH / width, MAX_ICON_HEIGHT / height, 1.0)
    scaled_width = max(1, int(width * scale))
    scaled_height = max(1, int(height * scale))
    return CustomIcon(
        str(path),
        icon_size=(scaled_width, scaled_height),
        icon_anchor=(scaled_width // 2, scaled_height + anchor_offset),
    )


@st.cache_resource(show_spinner=False)
def load_graph(path: Path):
    return ox.load_graphml(path)


graph = load_graph(graph_path)
CONNECTOR_SEGMENTS: list[tuple[tuple[float, float], tuple[float, float]]] = []


def _edge_is_connector(data: dict) -> bool:
    highway = data.get("highway")
    if highway is None:
        return False
    if isinstance(highway, (list, tuple, set)):
        return any(str(value).lower() == CONNECTOR_TAG for value in highway)
    return str(highway).lower() == CONNECTOR_TAG


def _extract_connector_segments(G) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    seen: set[tuple[int, int]] = set()
    for u, v, data in G.edges(data=True):
        if not _edge_is_connector(data):
            continue
        key = (min(u, v), max(u, v))
        if key in seen:
            continue
        seen.add(key)
        u_node = G.nodes.get(u)
        v_node = G.nodes.get(v)
        if not u_node or not v_node:
            continue
        if "y" not in u_node or "x" not in u_node or "y" not in v_node or "x" not in v_node:
            continue
        segments.append(((u_node["y"], u_node["x"]), (v_node["y"], v_node["x"])))
    return segments


CONNECTOR_SEGMENTS = _extract_connector_segments(graph)

if "route_result" not in st.session_state:
    st.session_state["route_result"] = None

st.sidebar.header("Route Settings")
mode = st.sidebar.radio("Mode", options=["walk", "scoot"], horizontal=True)
if mode == "scoot":
    st.sidebar.caption("Scooter routing favors streets over footpaths whenever possible.")

lookup_box = st.sidebar.expander("Search by building name", expanded=True)
lookup_box.caption("Autocomplete from the official UC Berkeley building catalog (cached locally).")
place_lookup(lookup_box, "Origin", "orig_lat_input", "orig_lon_input")

place_lookup(lookup_box, "Destination", "dest_lat_input", "dest_lon_input")

coordinate_search = st.sidebar.expander("Search by coordinates", expanded=False)
coordinate_search.number_input(
    "Origin latitude",
    value=st.session_state["orig_lat_input"],
    key="orig_lat_input",
    format="%.6f",
)
coordinate_search.number_input(
    "Origin longitude",
    value=st.session_state["orig_lon_input"],
    key="orig_lon_input",
    format="%.6f",
)
coordinate_search.number_input(
    "Destination latitude",
    value=st.session_state["dest_lat_input"],
    key="dest_lat_input",
    format="%.6f",
)
coordinate_search.number_input(
    "Destination longitude",
    value=st.session_state["dest_lon_input"],
    key="dest_lon_input",
    format="%.6f",
)

display_segments = st.sidebar.checkbox("Show segment table", value=False)
show_connectors = st.sidebar.checkbox("Show scooter connectors", value=False)
plan = st.sidebar.button("Plan route", type="primary")

sample_help = """Sample coordinates:
- Foothill Dorms: 37.8750, -122.2549
- Dwinelle Hall: 37.870556, -122.260556

Tip: pick a building or punch in coordinates above.
"""
st.sidebar.info(sample_help)

orig_lat = st.session_state["orig_lat_input"]
orig_lon = st.session_state["orig_lon_input"]
dest_lat = st.session_state["dest_lat_input"]
dest_lon = st.session_state["dest_lon_input"]

if plan:
    with st.spinner("Computing route..."):
        try:
            result = compute_route(
                graph,
                orig_lat=orig_lat,
                orig_lon=orig_lon,
                dest_lat=dest_lat,
                dest_lon=dest_lon,
                mode=mode,
            )
            st.session_state["route_result"] = result
        except Exception as exc:  # noqa: BLE001
            st.error(f"Routing failed: {exc}")
            st.session_state["route_result"] = None

route_result = st.session_state.get("route_result")
if route_result:
    display_mode = str(route_result.get("mode", mode)).title()
    eta = route_result.get("eta_minutes")
    eta_text = f" · ETA ≈ {eta:.1f} min" if eta else ""
    miles = route_result.get("length_miles")
    miles_val = miles if miles is not None else 0.0
    st.success(
        f"{display_mode} route distance: {miles_val:.2f} mi{eta_text}"
    )
    m = folium.Map(location=[orig_lat, orig_lon], zoom_start=15, tiles="cartodbpositron")
    folium.PolyLine(route_result["coords_latlon"], color="#1f77b4", weight=5).add_to(m)
    origin_icon = _make_icon(ORIGIN_ICON_PATH)
    dest_icon = _make_icon(DEST_ICON_PATH, anchor_offset=3)

    folium.Marker([orig_lat, orig_lon], tooltip="Origin", icon=origin_icon).add_to(m)
    folium.Marker([dest_lat, dest_lon], tooltip="Destination", icon=dest_icon).add_to(m)

    folium.PolyLine(
        [route_result["coords_latlon"][0], [orig_lat, orig_lon]],
        color="#1f77b4",
        weight=2,
        dash_array="4 4",
        opacity=0.6,
    ).add_to(m)
    folium.PolyLine(
        [route_result["coords_latlon"][-1], [dest_lat, dest_lon]],
        color="#1f77b4",
        weight=2,
        dash_array="4 4",
        opacity=0.6,
    ).add_to(m)

    if show_connectors and CONNECTOR_SEGMENTS:
        connector_layer = folium.FeatureGroup(name="Scooter connectors", show=True)
        for start, end in CONNECTOR_SEGMENTS:
            folium.PolyLine(
                [start, end],
                color=CONNECTOR_COLOR,
                weight=2,
                opacity=0.75,
                dash_array="2 4",
            ).add_to(connector_layer)
        connector_layer.add_to(m)
        folium.LayerControl(collapsed=True).add_to(m)
    st_folium(m, width=900, height=520)

    if display_segments:
        st.subheader("Route segments")
        seg_rows = []
        for seg in route_result["segments"]:
            length_ft = seg.get("length_feet")
            if length_ft is None and "length" in seg:
                length_ft = seg["length"] * FEET_PER_METER
            seg_rows.append(
                {
                    "u": seg["u"],
                    "v": seg["v"],
                    "length_ft": round(length_ft or 0.0, 1),
                }
            )
        st.dataframe(seg_rows, use_container_width=True)
else:
    st.info("Set coordinates in the sidebar and click 'Plan route' to visualize a path.")
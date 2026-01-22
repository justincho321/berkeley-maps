from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Tuple

import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, mapping
import json

from .weights import get_weight_fn, _attr_values, FOOTWAY_TAGS, STAIRS_HIGHWAYS

DEFAULT_GRAPH = Path("data/processed/berkeley_walk_elevated.graphml")
DEFAULT_ROUTE_GEOJSON = Path("data/processed/route.geojson")
DEFAULT_ROUTE_HTML = Path("data/processed/route_map.html")
SCOOT_GRAPH_ATTR = "_scoot_pruned_graph"
MILES_PER_METER = 0.000621371
FEET_PER_METER = 3.28084
SCOOT_FLAT_SPEED_MPH = 12.0
SCOOT_STEEP_SPEED_MPH = 5.0
SCOOT_MAX_GRADE = 0.08  # 8% slope pushes scooter to min speed
WALK_SPEED_MPH = 3.02  # ≈ 1.35 m/s
MODE_SPEED_MPH = {
    "walk": WALK_SPEED_MPH,
    "scoot": SCOOT_FLAT_SPEED_MPH,
}

def nearest_nodes_from_coords(G, orig: Tuple[float, float], dest: Tuple[float, float]):
    o_lon, o_lat = orig[1], orig[0]
    d_lon, d_lat = dest[1], dest[0]
    o_node = ox.nearest_nodes(G, o_lon, o_lat)
    d_node = ox.nearest_nodes(G, d_lon, d_lat)
    return o_node, d_node


def nodes_to_linestring(G, nodes: List[int]) -> LineString:
    coords = [(G.nodes[n]["y"], G.nodes[n]["x"]) for n in nodes]
    # shapely expects (x, y) = (lon, lat)
    coords_lonlat = [(x, y) for (y, x) in coords]
    return LineString(coords_lonlat)


def _pruned_graph_for_scooters(G):
    cached = G.graph.get(SCOOT_GRAPH_ATTR)
    if cached is not None:
        return cached

    H = G.copy()
    to_remove: list[tuple[int, int, int]] = []
    for u, v, key, data in H.edges(keys=True, data=True):
        highways = set(_attr_values(data.get("highway")))
        if highways & (FOOTWAY_TAGS | STAIRS_HIGHWAYS):
            to_remove.append((u, v, key))
    for u, v, key in to_remove:
        H.remove_edge(u, v, key)
    G.graph[SCOOT_GRAPH_ATTR] = H
    return H


def _graph_for_mode(G, mode: str):
    mode = (mode or "walk").lower()
    if mode in {"scoot", "scooter"}:
        return _pruned_graph_for_scooters(G)
    return G


def _eta_minutes(length_miles: float, mode: str, segments: List[Dict[str, float]]) -> float | None:
    mode_key = (mode or "walk").lower()
    if mode_key == "scoot":
        total_minutes = 0.0
        total_length = 0.0
        for seg in segments:
            length = float(seg.get("length_miles") or 0.0)
            if length <= 0:
                continue
            grade = seg.get("grade")
            speed_mph = _scoot_speed_for_grade(grade)
            if speed_mph <= 0:
                continue
            total_length += length
            total_minutes += (length / speed_mph) * 60.0
        if total_minutes > 0:
            return total_minutes
        length_miles = total_length or length_miles

    speed_mph = MODE_SPEED_MPH.get(mode_key)
    if not speed_mph or speed_mph <= 0:
        return None
    return (length_miles / speed_mph) * 60.0


def _scoot_speed_for_grade(raw_grade: float | None) -> float:
    if raw_grade is None:
        return SCOOT_FLAT_SPEED_MPH
    uphill = max(0.0, float(raw_grade))
    if uphill <= 0:
        return SCOOT_FLAT_SPEED_MPH
    if uphill >= SCOOT_MAX_GRADE:
        return SCOOT_STEEP_SPEED_MPH
    ratio = uphill / SCOOT_MAX_GRADE
    return SCOOT_FLAT_SPEED_MPH - (SCOOT_FLAT_SPEED_MPH - SCOOT_STEEP_SPEED_MPH) * ratio


def _select_edge_attrs(edata):
    if isinstance(edata, dict):
        if all(isinstance(v, dict) for v in edata.values()):
            return min(edata.values(), key=lambda attrs: float(attrs.get("length", float("inf"))))
        return edata
    if isinstance(edata, (list, tuple)):
        candidates = [getattr(item, "__dict__", {}) for item in edata]
        if not candidates:
            return {}
        return min(candidates, key=lambda attrs: float(attrs.get("length", float("inf"))))
    return edata or {}


def compute_route(
    G,
    orig_lat: float,
    orig_lon: float,
    dest_lat: float,
    dest_lon: float,
    mode: str,
):
    graph = _graph_for_mode(G, mode)
    weight_fn = get_weight_fn(mode)

    o_node, d_node = nearest_nodes_from_coords(graph, (orig_lat, orig_lon), (dest_lat, dest_lon))

    path = nx.shortest_path(graph, o_node, d_node, weight=weight_fn)

    # stats: sum the shortest parallel edge length for each hop
    total_length_m = 0.0
    total_length_miles = 0.0
    segment_records: List[Dict[str, float]] = []
    for u, v in zip(path[:-1], path[1:]):
        edata = graph.get_edge_data(u, v)
        attrs = _select_edge_attrs(edata)
        length_m = float(attrs.get("length", 0.0))
        grade = float(attrs.get("grade", 0.0)) if attrs.get("grade") is not None else 0.0
        length_miles = length_m * MILES_PER_METER
        length_feet = length_m * FEET_PER_METER
        total_length_m += length_m
        total_length_miles += length_miles
        segment_records.append(
            {
                "u": u,
                "v": v,
                "length_m": length_m,
                "length_miles": length_miles,
                "length_feet": length_feet,
                "grade": grade,
            }
        )

    line = nodes_to_linestring(graph, path)
    coords_latlon = [(lat, lon) for lon, lat in list(line.coords)]

    return {
        "origin_node": o_node,
        "dest_node": d_node,
        "path_nodes": path,
        "length_m": total_length_m,
        "length_miles": total_length_miles,
        "length_feet": total_length_m * FEET_PER_METER,
        "segments": segment_records,
        "line": line,
        "coords_latlon": coords_latlon,
        "mode": mode,
        "eta_minutes": _eta_minutes(total_length_miles, mode, segment_records),
    }


def route_graph(
    graph_path: Path,
    orig_lat: float,
    orig_lon: float,
    dest_lat: float,
    dest_lon: float,
    mode: str,
    export_geojson: Path | None = None,
    export_html: Path | None = None,
):
    G = ox.load_graphml(graph_path)
    route = compute_route(G, orig_lat, orig_lon, dest_lat, dest_lon, mode)
    line = route["line"]
    length_m = route["length_m"]
    coords_latlon = route["coords_latlon"]

    if export_geojson:
        export_geojson.parent.mkdir(parents=True, exist_ok=True)
        feature = {"type": "Feature", "geometry": mapping(line), "properties": {"mode": mode, "length_m": length_m}}
        with open(export_geojson, "w") as f:
            json.dump({"type": "FeatureCollection", "features": [feature]}, f)

    if export_html:
        try:
            import folium  # optional
        except Exception:
            folium = None
        if folium is not None:
            m = folium.Map(location=[orig_lat, orig_lon], zoom_start=15, tiles="cartodbpositron")
            folium.PolyLine(locations=coords_latlon, color="blue", weight=5).add_to(m)
            folium.Marker([orig_lat, orig_lon], tooltip="Origin").add_to(m)
            folium.Marker([dest_lat, dest_lon], tooltip="Destination").add_to(m)
            export_html.parent.mkdir(parents=True, exist_ok=True)
            m.save(export_html)

    return route


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Compute a route on the processed Berkeley graph.")
    p.add_argument("--graph", type=Path, default=DEFAULT_GRAPH, help="Path to processed GraphML with elevation/grades")
    p.add_argument("--orig-lat", type=float, required=True)
    p.add_argument("--orig-lon", type=float, required=True)
    p.add_argument("--dest-lat", type=float, required=True)
    p.add_argument("--dest-lon", type=float, required=True)
    p.add_argument("--mode", type=str, default="walk", choices=["walk", "scoot"], help="Routing mode")
    p.add_argument("--save-geojson", type=Path, default=DEFAULT_ROUTE_GEOJSON)
    p.add_argument("--save-html", type=Path, default=DEFAULT_ROUTE_HTML)
    return p.parse_args()


def main() -> None:
    args = parse_args()
    res = route_graph(
        graph_path=args.graph,
        orig_lat=args.orig_lat,
        orig_lon=args.orig_lon,
        dest_lat=args.dest_lat,
        dest_lon=args.dest_lon,
        mode=args.mode,
        export_geojson=args.save_geojson,
        export_html=args.save_html,
    )
    eta = res.get("eta_minutes")
    eta_text = f", ETA {eta:.1f} min" if eta is not None else ""
    miles = res.get("length_miles")
    distance_text = f"{miles:.2f} mi" if miles is not None else f"{res['length_m']:.1f} m"
    print(
        f"Routed {res['mode']} path of {distance_text} from {res['origin_node']} to {res['dest_node']}{eta_text}"
    )


if __name__ == "__main__":
    main()

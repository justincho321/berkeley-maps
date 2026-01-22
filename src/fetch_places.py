from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import osmnx as ox
from osmnx import projection
from shapely.geometry import mapping

DEFAULT_PLACE_QUERY = "UC Berkeley, California"
DEFAULT_DEST = Path("data/places/ucb_buildings.geojson")
DEFAULT_BUFFER_METERS = 250.0


def fetch_places(
    place_query: str = DEFAULT_PLACE_QUERY,
    dest: Path = DEFAULT_DEST,
    buffer_meters: float = DEFAULT_BUFFER_METERS,
) -> Path:
    """Fetch UC Berkeley building footprints from OpenStreetMap via OSMnx."""

    campus_polygon = _campus_polygon(place_query, buffer_meters)
    tags = {"building": True}
    gdf = ox.features_from_polygon(campus_polygon, tags=tags)
    if gdf.empty:
        raise RuntimeError("No buildings returned; check the place query or buffer size.")

    features: list[dict[str, Any]] = []
    for _, row in gdf.iterrows():
        name = row.get("name") or row.get("building")
        if not isinstance(name, str):
            continue
        geometry = row.geometry
        if geometry.is_empty:
            continue
        feature = {
            "type": "Feature",
            "properties": {
                "NAME": name,
                "OSM_ID": row.get("osmid"),
                "BUILDING": row.get("building"),
                "ADDR": row.get("addr:housenumber"),
            },
            "geometry": mapping(geometry),
        }
        features.append(feature)

    dest.parent.mkdir(parents=True, exist_ok=True)
    geojson = {"type": "FeatureCollection", "features": features}
    dest.write_text(json.dumps(geojson, indent=2), encoding="utf-8")
    return dest


def _campus_polygon(place_query: str, buffer_meters: float):
    campus_gdf = ox.geocode_to_gdf(place_query)
    if campus_gdf.empty:
        raise RuntimeError(f"Failed to geocode '{place_query}'.")

    geometry = campus_gdf.geometry.iloc[0]
    if buffer_meters <= 0:
        return geometry

    geom_proj, crs_proj = projection.project_geometry(geometry, to_crs="EPSG:3857")
    buffered_proj = geom_proj.buffer(buffer_meters)
    buffered, _ = projection.project_geometry(buffered_proj, crs=crs_proj, to_crs=campus_gdf.crs)
    return buffered


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download UC Berkeley building footprints from OpenStreetMap.",
    )
    parser.add_argument(
        "--place-query",
        default=DEFAULT_PLACE_QUERY,
        help="Text used to geocode the campus boundary",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help="Where to store the downloaded GeoJSON (default: data/places/ucb_buildings.geojson)",
    )
    parser.add_argument(
        "--buffer-meters",
        type=float,
        default=DEFAULT_BUFFER_METERS,
        help="Expand the campus polygon by this many meters to ensure the building query covers the perimeter",
    )
    args = parser.parse_args()

    path = fetch_places(
        place_query=args.place_query,
        dest=args.dest,
        buffer_meters=args.buffer_meters,
    )
    print(f"Saved {path}")


if __name__ == "__main__":
    main()

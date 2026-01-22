"""Download an enriched UC Berkeley graph that merges multiple network types."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Iterable, Tuple

import numpy as np
import networkx as nx
import osmnx as ox
from sklearn.neighbors import BallTree

BERKELEY_CAMPANILE = (37.8721, -122.2578)
DEFAULT_DIST_METERS = 1000
DEFAULT_NETWORK_TYPES = ("walk", "bike")
DEFAULT_OUTPUT = Path("data/raw/berkeley_walk.graphml")
VALID_NETWORK_TYPES = ("walk", "bike", "drive", "all", "all_private")
EXTRA_TAGS = ("surface", "smoothness", "trail_visibility", "sac_scale")
SCOOTER_FORBIDDEN = {"footway", "path", "pedestrian", "steps", "corridor"}
CONNECTOR_DEFAULT_MAX_METERS = 120.0
EARTH_RADIUS_M = 6_371_008.8


def _configure_osmnx() -> None:
    """Ensure OSMnx keeps the tags needed for weight heuristics."""

    tag_attr = None
    for candidate in ("useful_tags_path", "useful_tags_way"):
        if hasattr(ox.settings, candidate):
            tag_attr = candidate
            break
    if tag_attr is None:
        raise AttributeError("Current OSMnx version lacks useful_tags_* settings")

    useful_tags = list(getattr(ox.settings, tag_attr))
    for tag in EXTRA_TAGS:
        if tag not in useful_tags:
            useful_tags.append(tag)
    setattr(ox.settings, tag_attr, useful_tags)


def fetch_graph(
    center: Tuple[float, float] = BERKELEY_CAMPANILE,
    dist: int = DEFAULT_DIST_METERS,
    network_types: Iterable[str] = DEFAULT_NETWORK_TYPES,
    simplify: bool = True,
    retain_all: bool = True,
    add_connectors: bool = True,
    connector_max_meters: float = CONNECTOR_DEFAULT_MAX_METERS,
):
    """Download an OSMnx graph for the provided center and distance.

    Multiple network types (e.g., walk + bike) are fetched separately and
    combined so scooters can leverage streets while walkers retain footpaths.
    """

    _configure_osmnx()

    graphs = []
    unsupported: list[str] = []
    for network_type in network_types:
        try:
            graph = ox.graph_from_point(
                center,
                dist=dist,
                network_type=network_type,
                simplify=False,
                retain_all=retain_all,
                truncate_by_edge=True,
            )
        except ValueError as exc:
            if "Unrecognized network_type" in str(exc):
                unsupported.append(network_type)
                continue
            raise
        graphs.append(graph)

    if not graphs:
        if unsupported:
            joined = ", ".join(sorted(set(unsupported)))
            raise ValueError(
                f"OSMnx {ox.__version__} does not support the requested network types: {joined}."
                " Remove them from --network-types or upgrade OSMnx."
            )
        raise ValueError("No network types were provided to fetch_graph().")

    if unsupported:
        skipped = ", ".join(sorted(set(unsupported)))
        print(
            f"Warning: skipped unsupported network types ({skipped}) for installed OSMnx {ox.__version__}."
        )

    merged = graphs[0]
    for extra in graphs[1:]:
        merged = nx.compose(merged, extra)

    if simplify:
        merged = ox.simplify_graph(merged)

    # ensure edge lengths exist after compose/simplify
    merged = ox.distance.add_edge_lengths(merged)

    if add_connectors:
        added = _add_scooter_connectors(merged, max_distance_m=connector_max_meters)
        print(
            f"Added {added} synthetic scooter connectors (≤{connector_max_meters:.0f} m)"
            if added
            else "No scooter connectors added (none within distance)"
        )
    return merged


def _attr_values(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(item).lower() for item in raw if item]
    return [str(raw).lower()]


def _edge_supports_scooters(data: dict) -> bool:
    highways = set(_attr_values(data.get("highway")))
    if not highways:
        return True
    return not bool(highways & SCOOTER_FORBIDDEN)


def _add_scooter_connectors(G, max_distance_m: float) -> int:
    if max_distance_m <= 0:
        return 0

    undirected = G.to_undirected(as_view=True)
    scooter_nodes: list[int] = []
    walkway_nodes: list[int] = []
    for node in G.nodes:
        data = G.nodes[node]
        if "x" not in data or "y" not in data:
            continue
        edges = list(undirected.edges(node, keys=True, data=True))
        if not edges:
            continue
        if any(_edge_supports_scooters(edata) for _, _, _, edata in edges):
            scooter_nodes.append(node)
        else:
            walkway_nodes.append(node)

    if not scooter_nodes or not walkway_nodes:
        return 0

    coords = np.array(
        [
            [math.radians(G.nodes[n]["y"]), math.radians(G.nodes[n]["x"])]
            for n in scooter_nodes
        ]
    )
    tree = BallTree(coords, metric="haversine")

    added = 0
    for node in walkway_nodes:
        node_lat = G.nodes[node]["y"]
        node_lon = G.nodes[node]["x"]
        query = np.array([[math.radians(node_lat), math.radians(node_lon)]])
        dist_rad, idx = tree.query(query, k=1)
        meters = dist_rad[0][0] * EARTH_RADIUS_M
        if meters == 0 or meters > max_distance_m:
            continue
        target = scooter_nodes[idx[0][0]]
        if target == node:
            continue
        target_lat = G.nodes[target]["y"]
        target_lon = G.nodes[target]["x"]
        length = max(float(meters), 1.0)
        attrs = {
            "length": length,
            "highway": "scooter_connector",
            "surface": "paved",
            "scooter_connector": 1,
            "synthetic": True,
        }
        G.add_edge(node, target, **attrs)
        G.add_edge(target, node, **attrs)
        added += 2
    return added


def save_graph(graph, output_path: Path) -> None:
    """Persist the graphML file for quick reloads later."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, filepath=output_path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download the UC Berkeley street graph and save it as GraphML."
    )
    parser.add_argument(
        "--dist",
        type=int,
        default=DEFAULT_DIST_METERS,
        help="Radius in meters around the center point to download (default: 1000).",
    )
    parser.add_argument(
        "--network-types",
        "-n",
        nargs="+",
        type=str,
        default=DEFAULT_NETWORK_TYPES,
        choices=VALID_NETWORK_TYPES,
        help=(
            "Space-separated list of OSMnx network types to merge (default: walk bike). "
            "Examples: --network-types walk bike all_private"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Path to save the GraphML file (default: data/raw/berkeley_walk.graphml).",
    )
    parser.add_argument(
        "--no-simplify",
        action="store_true",
        help="Disable OSMnx graph simplification (keeps all intermediate nodes).",
    )
    parser.add_argument(
        "--drop-islands",
        action="store_true",
        help="Discard all but the largest connected component after downloading.",
    )
    parser.add_argument(
        "--no-connectors",
        action="store_true",
        help="Skip adding synthetic scooter connectors between footways and streets.",
    )
    parser.add_argument(
        "--connector-radius",
        type=float,
        default=CONNECTOR_DEFAULT_MAX_METERS,
        help="Maximum distance in meters for synthetic scooter connectors (default: 120).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    graph = fetch_graph(
        center=BERKELEY_CAMPANILE,
        dist=args.dist,
        network_types=args.network_types,
        simplify=not args.no_simplify,
        retain_all=not args.drop_islands,
        add_connectors=not args.no_connectors,
        connector_max_meters=args.connector_radius,
    )
    save_graph(graph, args.output)
    print(f"Saved graph with {graph.number_of_nodes()} nodes to {args.output}")


if __name__ == "__main__":
    main()

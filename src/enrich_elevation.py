"""Enrich cached graphs with local SRTM elevation data and edge grades."""
from __future__ import annotations

import argparse
import gzip
import math
import shutil
from pathlib import Path
from typing import List, Sequence, Tuple

import osmnx as ox
import rasterio
import requests
from rasterio.merge import merge

try:  # optional helper; falls back to manual download when unavailable
    import elevation  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    elevation = None  # type: ignore

DEFAULT_INPUT = Path("data/raw/berkeley_walk.graphml")
DEFAULT_OUTPUT = Path("data/processed/berkeley_walk_elevated.graphml")
DEFAULT_DEM = Path("data/elevation/berkeley_dem.tif")
DEFAULT_BUFFER_DEGREES = 0.002  # ~220 m latitude buffer
TILES_DIR = Path("data/elevation/tiles")
SRTM_TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/skadi/{lat_dir}/{tile}.hgt.gz"
SRTM_NODATA = -32768


def graph_bounds(graph) -> Tuple[float, float, float, float]:
    """Return (west, south, east, north) bounds for the graph."""
    xs: List[float] = []
    ys: List[float] = []
    for _, data in graph.nodes(data=True):
        xs.append(data["x"])
        ys.append(data["y"])
    return (min(xs), min(ys), max(xs), max(ys))


def buffered_bounds(bounds: Tuple[float, float, float, float], buffer_deg: float) -> Tuple[float, float, float, float]:
    west, south, east, north = bounds
    return (
        west - buffer_deg,
        south - buffer_deg,
        east + buffer_deg,
        north + buffer_deg,
    )


def tile_range(bounds: Tuple[float, float, float, float]) -> Sequence[Tuple[int, int]]:
    west, south, east, north = bounds
    lon_range = range(math.floor(west), math.ceil(east))
    lat_range = range(math.floor(south), math.ceil(north))
    return [(lat_idx, lon_idx) for lat_idx in lat_range for lon_idx in lon_range]


def tile_name(lat_idx: int, lon_idx: int) -> str:
    lat_prefix = ("N" if lat_idx >= 0 else "S") + f"{abs(lat_idx):02d}"
    lon_prefix = ("E" if lon_idx >= 0 else "W") + f"{abs(lon_idx):03d}"
    return f"{lat_prefix}{lon_prefix}"


def download_tile(tile: str, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    hgt_path = target_dir / f"{tile}.hgt"
    if hgt_path.exists():
        return hgt_path

    lat_dir = tile[:3]
    url = SRTM_TILE_URL.format(lat_dir=lat_dir, tile=tile)
    gz_path = target_dir / f"{tile}.hgt.gz"
    print(f"Fetching {url}")
    response = requests.get(url, stream=True, timeout=120)
    response.raise_for_status()
    with open(gz_path, "wb") as fh:
        for chunk in response.iter_content(chunk_size=1 << 20):
            if chunk:
                fh.write(chunk)
    with gzip.open(gz_path, "rb") as src, open(hgt_path, "wb") as dst:
        shutil.copyfileobj(src, dst)
    gz_path.unlink(missing_ok=True)
    return hgt_path


def mosaic_tiles(tile_paths: Sequence[Path], dem_path: Path, bounds: Tuple[float, float, float, float]) -> None:
    datasets = [rasterio.open(path) for path in tile_paths]
    if not datasets:
        raise RuntimeError("No SRTM tiles available to mosaic.")

    mosaic, transform = merge(datasets, bounds=bounds)
    profile = datasets[0].profile.copy()
    for ds in datasets:
        ds.close()

    profile.update(
        driver="GTiff",
        height=mosaic.shape[1],
        width=mosaic.shape[2],
        count=mosaic.shape[0],
        transform=transform,
        nodata=SRTM_NODATA,
        compress="lzw",
    )
    dem_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(dem_path, "w", **profile) as dst:
        dst.write(mosaic)


def clip_dem(bounds: Tuple[float, float, float, float], dem_path: Path, force: bool) -> None:
    dem_path.parent.mkdir(parents=True, exist_ok=True)
    if dem_path.exists() and not force:
        print(f"Using cached DEM at {dem_path}")
        return

    if elevation is not None:
        try:
            print("Attempting DEM download via elevation package...")
            elevation.clip(bounds=bounds, output=str(dem_path), product="SRTM1")
            elevation.cleanup()
            return
        except Exception as exc:  # pragma: no cover - fallback path
            print(f"elevation clip failed ({exc}). Falling back to direct SRTM tiles...")

    tile_paths = [download_tile(tile_name(lat, lon), TILES_DIR) for lat, lon in tile_range(bounds)]
    mosaic_tiles(tile_paths, dem_path, bounds)


def enrich_graph(
    input_path: Path,
    output_path: Path,
    dem_path: Path,
    buffer_deg: float,
    cpus: int,
    force_dem: bool,
) -> None:
    graph = ox.load_graphml(input_path)
    base_bounds = graph_bounds(graph)
    dem_bounds = buffered_bounds(base_bounds, buffer_deg)
    clip_dem(dem_bounds, dem_path, force=force_dem)

    cpu_count = max(1, cpus)
    print("Annotating node elevations...")
    ox.add_node_elevations_raster(graph, filepath=dem_path, cpus=cpu_count)
    print("Computing edge grades...")
    ox.add_edge_grades(graph, add_absolute=True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, filepath=output_path)
    print(
        "Saved elevation-enriched graph to"
        f" {output_path} with {graph.number_of_nodes()} nodes and {graph.number_of_edges()} edges"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add SRTM elevations to a cached Berkeley graph.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Path to the raw GraphML file.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Destination GraphML with elevations.")
    parser.add_argument("--dem", type=Path, default=DEFAULT_DEM, help="GeoTIFF path for the clipped DEM cache.")
    parser.add_argument(
        "--buffer-deg",
        type=float,
        default=DEFAULT_BUFFER_DEGREES,
        help="Extra degree buffer to add around graph bounds before clipping SRTM.",
    )
    parser.add_argument(
        "--cpus",
        type=int,
        default=0,
        help="Number of CPUs to use when sampling the raster (0 lets OSMnx decide).",
    )
    parser.add_argument(
        "--force-dem",
        action="store_true",
        help="Redownload the DEM even if the target file already exists.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    enrich_graph(
        input_path=args.input,
        output_path=args.output,
        dem_path=args.dem,
        buffer_deg=args.buffer_deg,
        cpus=args.cpus,
        force_dem=args.force_dem,
    )


if __name__ == "__main__":
    main()

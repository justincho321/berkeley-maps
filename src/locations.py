from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

from shapely.geometry import shape
ROOM_CODE_PATTERN = re.compile(r"^[0-9]{1,4}[A-Za-z]{0,2}$")
ALPHABETIC_NAME_PATTERN = re.compile(r".*[A-Za-z].*")


CATALOG_PATH = Path("data/places/ucb_buildings.geojson")
ALIAS_FIELDS = ("ALIAS", "AKA", "COMMONNAME", "ALTNAME", "SHORTNAME", "LABEL")


@dataclass(frozen=True)
class Place:
    """Named campus location with geographic coordinates."""

    name: str
    latitude: float
    longitude: float
    aliases: tuple[str, ...] = ()
    source_id: str | None = None


BASE_FALLBACK_PLACES: tuple[Place, ...] = (
    Place("Dwinelle Hall", 37.870556, -122.260556),
    Place("Doe Library", 37.872132, -122.259191),
    Place("Memorial Glade", 37.872919, -122.258376),
    Place("Soda Hall", 37.875644, -122.258071),
    Place("Cory Hall", 37.875317, -122.257498),
    Place("Li Ka Shing Center", 37.871468, -122.265012),
    Place("VLSB", 37.871965, -122.26213),
    Place("Sproul Plaza", 37.869507, -122.25944),
    Place("Haas Pavilion", 37.869249, -122.262423),
    Place("Memorial Stadium", 37.869993, -122.250778),
    Place("RSF", 37.868694, -122.265183),
    Place("North Gate", 37.875553, -122.26092),
)

SYNTHETIC_AGGREGATE_PLACES: tuple[Place, ...] = (
    Place(
        "Foothill Residence Halls",
        37.87549424682,
        -122.25562741027753,
        aliases=(
            "Foothill La Loma 1",
            "Foothill La Loma 2",
            "Foothill La Loma 3",
            "Foothill Hillside 4",
            "Foothill Hillside 5",
            "Foothill Hillside 6 - 8",
            "Foothill Hillside 9",
        ),
        source_id="synthetic:foothill",
    ),
    Place(
        "Unit 1 Residence Halls",
        37.86783540240543,
        -122.25515816053871,
        aliases=("Cheney Hall", "Deutsch Hall", "Freeborn Hall", "Putnam Hall"),
        source_id="synthetic:unit1",
    ),
    Place(
        "Unit 2 Residence Halls",
        37.86615560932372,
        -122.25548203331077,
        aliases=(
            "Davidson Hall",
            "Griffiths Hall",
            "Cunningham Hall",
            "Towle Hall",
            "Wada Hall",
            "Beverly Cleary Hall",
        ),
        source_id="synthetic:unit2",
    ),
    Place(
        "Unit 3 Residence Halls",
        37.867189279158325,
        -122.26041333123491,
        aliases=("Spens-Black Hall", "Priestley Hall", "Ida Sproul Hall", "Norton Hall"),
        source_id="synthetic:unit3",
    ),
)

FALLBACK_PLACES: tuple[Place, ...] = BASE_FALLBACK_PLACES + SYNTHETIC_AGGREGATE_PLACES


def _normalize(text: str) -> str:
    return text.casefold().strip()


@lru_cache(maxsize=1)
def _load_catalog() -> tuple[Place, ...]:
    if not CATALOG_PATH.exists():
        logging.info("Building catalog missing at %s; falling back to hardcoded list.", CATALOG_PATH)
        return FALLBACK_PLACES

    try:
        with CATALOG_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        logging.warning("Failed to read %s (%s); using fallback places.", CATALOG_PATH, exc)
        return FALLBACK_PLACES

    features = data.get("features", [])
    places: list[Place] = []
    seen: set[tuple[str, float, float]] = set()
    for feature in features:
        place = _feature_to_place(feature)
        if not place:
            continue
        key = (_normalize(place.name), round(place.latitude, 6), round(place.longitude, 6))
        if key in seen:
            continue
        seen.add(key)
        places.append(place)

    if not places:
        logging.warning("No usable buildings parsed from %s; reverting to fallback list.", CATALOG_PATH)
        return FALLBACK_PLACES

    _extend_with_synthetic_places(places)
    places.sort(key=lambda item: item.name)
    logging.info("Loaded %d buildings from %s", len(places), CATALOG_PATH)
    return tuple(places)


def _extend_with_synthetic_places(places: list[Place]) -> None:
    existing = {_normalize(place.name) for place in places}
    for synthetic in SYNTHETIC_AGGREGATE_PLACES:
        key = _normalize(synthetic.name)
        if key in existing:
            continue
        places.append(synthetic)
        existing.add(key)


def _feature_to_place(feature: dict) -> Place | None:
    properties = feature.get("properties") or {}
    geometry = feature.get("geometry")
    raw_name = (
        properties.get("NAME")
        or properties.get("BLDGNAME")
        or properties.get("BLDG_NAME")
        or properties.get("BLDG_ID")
    )

    if not raw_name or not geometry:
        return None

    name_str = str(raw_name).strip()
    if not name_str or name_str.isdigit():
        return None
    compact = name_str.replace(" ", "").replace("-", "")
    if ROOM_CODE_PATTERN.match(compact):
        return None

    try:
        geom = shape(geometry)
    except Exception:  # noqa: BLE001
        return None

    if geom.is_empty:
        return None

    centroid = geom if geom.geom_type == "Point" else geom.centroid
    lon, lat = centroid.x, centroid.y

    aliases: list[str] = []
    for field in ALIAS_FIELDS:
        value = properties.get(field)
        if not value:
            continue
        for candidate in str(value).split("/"):
            candidate = candidate.strip()
            if candidate and candidate.lower() != raw_name.lower():
                aliases.append(candidate)

    alias_tuple = tuple(dict.fromkeys(aliases))

    source_id = properties.get("BLDG_ID") or properties.get("OBJECTID") or properties.get("GlobalID")
    if source_id is not None:
        source_id = str(source_id)

    return Place(name_str, lat, lon, alias_tuple, source_id)


@lru_cache(maxsize=1)
def _catalog_terms() -> tuple[tuple[str, ...], dict[str, Place]]:
    places = _load_catalog()
    raw_terms: list[str] = []
    seen_terms: set[str] = set()
    norm_map: dict[str, Place] = {}

    for place in places:
        for term in _place_terms(place):
            cleaned = term.strip()
            if not cleaned or cleaned in seen_terms:
                continue
            raw_terms.append(cleaned)
            seen_terms.add(cleaned)
            norm_map.setdefault(_normalize(cleaned), place)

    return tuple(raw_terms), norm_map


def _place_terms(place: Place) -> Iterator[str]:
    yield place.name
    yield from place.aliases


def search_places(query: str, max_results: int = 5) -> list[Place]:
    """Return fuzzy matches for the provided query."""

    if not query or not query.strip():
        return []

    normalized = _normalize(query)
    terms, norm_map = _catalog_terms()

    def _resolve(term: str) -> Place | None:
        return norm_map.get(_normalize(term))

    substring_hits: list[Place] = []
    for term in terms:
        place = _resolve(term)
        if not place:
            continue
        if normalized in _normalize(term) and place not in substring_hits:
            substring_hits.append(place)
        if len(substring_hits) >= max_results:
            break

    fuzzy_terms = get_close_matches(query, terms, n=max_results, cutoff=0.45)
    fuzzy_hits: list[Place] = []
    for term in fuzzy_terms:
        place = _resolve(term)
        if place and place not in substring_hits and place not in fuzzy_hits:
            fuzzy_hits.append(place)
        if len(substring_hits) + len(fuzzy_hits) >= max_results:
            break

    return (substring_hits + fuzzy_hits)[:max_results]


def get_place_by_name(name: str) -> Place | None:
    """Return the exact place when the name matches."""

    if not name:
        return None

    _, norm_map = _catalog_terms()
    return norm_map.get(_normalize(name))


def format_place(place: Place) -> str:
    alias = place.aliases[0] if place.aliases else None
    if alias:
        return f"{place.name}"
    return place.name


def iter_place_names() -> Iterable[str]:
    for place in _load_catalog():
        yield place.name


def all_places() -> tuple[Place, ...]:
    """Expose the full cached catalog for UI components."""

    return tuple(place for place in _load_catalog() if ALPHABETIC_NAME_PATTERN.match(place.name))

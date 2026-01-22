from __future__ import annotations

from typing import Dict, Iterable

EdgeData = Dict[str, float]

FOOTWAY_TAGS = {"footway", "path", "pedestrian"}
SHARED_STREET_TAGS = {"living_street", "service"}
STAIRS_HIGHWAYS = {"steps"}
ROUGH_SURFACES = {
    "gravel",
    "dirt",
    "grass",
    "earth",
    "ground",
    "unpaved",
    "sand",
    "woodchips",
}
CONNECTOR_TAGS = {"scooter_connector"}


def _attr_values(raw: object) -> Iterable[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(item).lower() for item in raw if item]
    return [str(raw).lower()]


def walking_weight(u: int, v: int, data: EdgeData) -> float:
    """Weight edges for pedestrians; uphill matters but is tolerable."""
    length = float(data.get("length", 1.0))
    grade_abs = float(data.get("grade_abs", 0.0))
    uphill = max(0.0, float(data.get("grade", 0.0)))
    highways = set(_attr_values(data.get("highway")))
    scenic_bonus = 0.93 if highways & FOOTWAY_TAGS else 1.0
    connector_penalty = 9.0 if highways & CONNECTOR_TAGS else 1.0
    return length * (1.0 + 1.05 * grade_abs + 0.5 * uphill) * scenic_bonus * connector_penalty


def scoot_weight(u: int, v: int, data: EdgeData) -> float:
    """Weight edges for scooters; aggressively punish uphill climbs."""
    length = float(data.get("length", 1.0))
    grade = float(data.get("grade", 0.0))
    uphill = max(0.0, grade)
    grade_abs = abs(grade)
    highways = set(_attr_values(data.get("highway")))
    surfaces = set(_attr_values(data.get("surface")))

    if highways & FOOTWAY_TAGS and not (highways & CONNECTOR_TAGS):
        return float("inf")

    stairs_factor = 30.0 if highways & STAIRS_HIGHWAYS else 1.0

    if highways & FOOTWAY_TAGS:
        footway_penalty = 50.0
    elif highways & SHARED_STREET_TAGS:
        footway_penalty = 1.5
    else:
        footway_penalty = 1.0
    surface_penalty = 5.0 if surfaces & ROUGH_SURFACES else 1.0
    connector_bonus = 0.5 if highways & CONNECTOR_TAGS else 1.0

    if uphill <= 0.03:
        steep_penalty = 1.0
    elif uphill <= 0.06:
        steep_penalty = 1.0 + ((uphill - 0.03) / 0.01) ** 2
    else:
        steep_penalty = 200.0  # practically forbidden

    grade_term = 1.0 + 1.5 * grade_abs + 6.0 * uphill

    return (
        length
        * grade_term
        * stairs_factor
        * surface_penalty
        * footway_penalty
        * steep_penalty
        * connector_bonus
    )


def get_weight_fn(mode: str):
    mode = (mode or "walk").lower()
    if mode in {"walk", "walking", "foot"}:
        return walking_weight
    if mode in {"scoot", "scooter"}:
        return scoot_weight
    # default to distance-only if unknown
    return lambda u, v, data: float(data.get("length", 1.0))

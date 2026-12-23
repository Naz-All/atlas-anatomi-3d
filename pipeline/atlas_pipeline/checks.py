"""Automatic checks on assembled body parts."""
from __future__ import annotations

import re
from typing import Sequence

import numpy as np
from scipy.spatial import ConvexHull, Delaunay, cKDTree

from .parts import Part
from .skin_field import SkinField

OUTSIDE_MM = 5.0
OUTSIDE_FRACTION = 0.02
_OUTSIDE_SAMPLE = 3000
_VESSELS = ("arterial", "venous")


def _areas(vertices: np.ndarray, faces: np.ndarray) -> float:
    a, b, c = (vertices[faces[:, k]] for k in range(3))
    return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)


def closest_on_triangle(points: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Closest point of each paired triangle (all arrays N×3) to each point, Ericson's closest-point regions."""
    ab, ac, ap = b - a, c - a, points - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = points - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = points - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    closest = np.empty_like(points)
    done = np.zeros(len(points), bool)

    def take(mask, value):
        nonlocal done
        mask = mask & ~done
        closest[mask] = value[mask]
        done |= mask

    take((d1 <= 0) & (d2 <= 0), a)
    take((d3 >= 0) & (d4 <= d3), b)
    with np.errstate(divide="ignore", invalid="ignore"):
        v = d1 / (d1 - d3)
        take((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v[:, None] * ab)
        take((d6 >= 0) & (d5 <= d6), c)
        w = d2 / (d2 - d6)
        take((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w[:, None] * ac)
        w2 = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        take((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w2[:, None] * (c - b))
        denom = 1.0 / (va + vb + vc)
        inside = a + (vb * denom)[:, None] * ab + (vc * denom)[:, None] * ac
    take(np.ones(len(points), bool), inside)
    return closest


def point_triangle_distance(points: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Distance from each point to its paired triangle (all arrays N×3)."""
    return np.linalg.norm(points - closest_on_triangle(points, a, b, c), axis=1)


def signed_surface_distance(points: np.ndarray, vertices: np.ndarray, faces: np.ndarray, k: int = 16) -> np.ndarray:
    """Distance from points to a closed triangle mesh, negative inside: exact distance to the closest of the k
    triangles with nearest centroids, signed by that triangle's normal (outward for positive volume)."""
    a, b, c = (vertices[faces[:, i]] for i in range(3))
    normal = np.cross(b - a, c - a)
    _, idx = cKDTree((a + b + c) / 3).query(points, k=min(k, len(faces)))
    idx = idx.reshape(len(points), -1)
    best, sign = np.full(len(points), np.inf), np.ones(len(points))
    for column in idx.T:
        closest = closest_on_triangle(points, a[column], b[column], c[column])
        offset = points - closest
        distance = np.linalg.norm(offset, axis=1)
        better = distance < best
        best[better] = distance[better]
        sign[better] = np.where(np.einsum("ij,ij->i", offset[better], normal[column][better]) < 0, -1.0, 1.0)
    return best * sign


class SurfaceDistance:
    """Approximate distance from points to a triangle mesh: exact distance to the k triangles with nearest centroids."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray, k: int = 16):
        self.a, self.b, self.c = (vertices[faces[:, i]] for i in range(3))
        self.tree = cKDTree((self.a + self.b + self.c) / 3)
        self.k = min(k, len(faces))

    def __call__(self, points: np.ndarray) -> np.ndarray:
        _, idx = self.tree.query(points, k=self.k)
        idx = idx.reshape(len(points), -1)
        best = np.full(len(points), np.inf)
        for column in idx.T:
            best = np.minimum(best, point_triangle_distance(points, self.a[column], self.b[column], self.c[column]))
        return best


def coincident_pairs(meshes: Sequence[tuple[str, np.ndarray, np.ndarray]], tol_m: float = 0.0005,
                     min_fraction: float = 0.9) -> list[tuple[str, str, float]]:
    """Pairs (smaller, larger, fraction) where most of the smaller mesh lies on the other mesh's surface."""
    rng = np.random.default_rng(11)
    info = []
    for name, vertices, faces in meshes:
        sample = vertices if len(vertices) <= 2000 else vertices[rng.choice(len(vertices), 2000, replace=False)]
        info.append((name, vertices, faces, _areas(vertices, faces), vertices.min(axis=0), vertices.max(axis=0), sample))
    distances: dict[int, SurfaceDistance] = {}
    pairs = []
    for i, (name_a, _, _, area_a, lo_a, hi_a, sample_a) in enumerate(info):
        for j, (name_b, vertices_b, faces_b, area_b, lo_b, hi_b, _) in enumerate(info):
            if i == j or area_a > area_b or (area_a == area_b and i > j):
                continue
            if np.any(lo_a > hi_b + tol_m) or np.any(hi_a < lo_b - tol_m):
                continue
            inside_box = np.all((sample_a >= lo_b - tol_m) & (sample_a <= hi_b + tol_m), axis=1)
            if inside_box.mean() < min_fraction:
                continue
            if j not in distances:
                distances[j] = SurfaceDistance(vertices_b, faces_b)
            fraction = float(np.mean(distances[j](sample_a) <= tol_m))
            if fraction >= min_fraction:
                pairs.append((name_a, name_b, fraction))
    return pairs


def outside_skin(parts: list[Part], skin: SkinField) -> list[dict]:
    """For every part except the skin itself: the share of vertices more than OUTSIDE_MM outside the skin."""
    rows = []
    for part in parts:
        if part.system == "integumentary":
            continue
        vertices = np.asarray(part.vertices, dtype=np.float64)
        if len(vertices) > _OUTSIDE_SAMPLE:
            vertices = vertices[np.random.default_rng(41).choice(len(vertices), _OUTSIDE_SAMPLE, replace=False)]
        distance = skin.signed(vertices)
        rows.append({"id": part.id, "fraction": float(np.mean(distance > OUTSIDE_MM / 1000)),
                     "max_mm": float(distance.max() * 1000)})
    return rows


def hull_excess(points: np.ndarray, container_points: np.ndarray) -> np.ndarray:
    """How far (m) each point lies outside the convex hull of container_points (its largest facet distance;
    negative inside). Outside, it is a lower bound of the true distance to the hull."""
    hull = ConvexHull(np.asarray(container_points, dtype=np.float64))
    normals, offsets = hull.equations[:, :3], hull.equations[:, 3]
    points = np.asarray(points, dtype=np.float64)
    excess = np.empty(len(points))
    chunk = max(1, 4_000_000 // len(offsets))
    for start in range(0, len(points), chunk):
        excess[start:start + chunk] = (points[start:start + chunk] @ normals.T + offsets).max(axis=1)
    return excess


def contained_fraction(points: np.ndarray, container_points: np.ndarray, tolerance_m: float = 0.0) -> float:
    """Share of points inside the convex hull of container_points, or within tolerance_m outside it."""
    if tolerance_m == 0.0:
        return float(np.mean(Delaunay(np.asarray(container_points, float)).find_simplex(np.asarray(points, float)) >= 0))
    return float(np.mean(hull_excess(points, container_points) <= tolerance_m))


def vessel_gaps(fitted: list[Part], hra: list[Part], within_m: float = 0.03) -> list[dict]:
    """For each fitted vessel, the nearest HRA vessel within `within_m` and the gap between them, largest first."""
    hra_vessels = [p for p in hra if p.system in _VESSELS]
    if not hra_vessels:
        return []
    points = np.concatenate([np.asarray(p.vertices, float) for p in hra_vessels])
    owner = np.concatenate([np.full(len(p.vertices), i) for i, p in enumerate(hra_vessels)])
    tree = cKDTree(points)
    rows = []
    for part in fitted:
        if part.system not in _VESSELS:
            continue
        distance, index = tree.query(np.asarray(part.vertices, float), distance_upper_bound=within_m)
        if not np.isfinite(distance).any():
            continue
        best = int(np.argmin(distance))
        rows.append({"fitted": part.id, "hra": hra_vessels[owner[index[best]]].id,
                     "gap_mm": float(distance[best] * 1000)})
    return sorted(rows, key=lambda row: -row["gap_mm"])


def side_mismatches(parts: list[Part], tolerance_m: float = 0.05) -> list[str]:
    """Ids of sided parts whose centre lies more than tolerance_m on the wrong side (atlas space: left is +X)."""
    wrong = []
    for part in parts:
        vertices = np.asarray(part.vertices, float)
        centre = (vertices[:, 0].min() + vertices[:, 0].max()) / 2
        if (part.side == "left" and centre < -tolerance_m) or (part.side == "right" and centre > tolerance_m):
            wrong.append(part.id)
    return wrong


def _plain_name(name: str) -> str:
    return re.sub(r" \([^)]*\)$", "", name).strip().lower()


def duplicate_names(parts: list[Part]) -> list[tuple[str, str]]:
    """Pairs of ids from different sources with the same English name (case and " (x)" ignored) and side."""
    seen: dict[tuple[str, str], list[Part]] = {}
    pairs = []
    for part in parts:
        key = (_plain_name(part.names["en"]), part.side)
        for earlier in seen.get(key, []):
            if earlier.source != part.source:
                pairs.append((earlier.id, part.id))
        seen.setdefault(key, []).append(part)
    return pairs

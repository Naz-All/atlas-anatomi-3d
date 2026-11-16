"""Straighten the fingers of the lying CT hand and point them along the fingers of the standing skin.

BoneHub gives each finger's phalanges as one fused mesh, curled the way the hand lay in the scanner. A rigid turn
at the knuckle cannot make that fit a straight skin finger, so the mesh is unbent along its own centreline first
(the bending happens where the centreline bends, which is at the joints) and then laid from its knuckle towards
the skin's fingertip."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation, Slerp

from .registration import Similarity

_STEP = 0.002
_SEED = 0.003
_SMOOTH = 2
_BALL = 0.012
_SHIFTS = 6


def _rotation_between(a: np.ndarray, b: np.ndarray) -> Rotation:
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    axis, cos = np.cross(a, b), float(np.clip(a @ b, -1.0, 1.0))
    norm = np.linalg.norm(axis)
    if norm < 1e-12:
        if cos > 0:
            return Rotation.identity()
        other = np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0])
        return Rotation.from_rotvec(other / np.linalg.norm(other) * np.pi)
    return Rotation.from_rotvec(axis / norm * np.arccos(cos))


def _band_nodes(points: np.ndarray, band: np.ndarray) -> np.ndarray:
    """Centroids of the bands, leaving out the end bands that hold only a few points (caps)."""
    kept = [b for b in range(band.min(), band.max() + 1) if np.any(band == b)]
    counts = np.array([np.count_nonzero(band == b) for b in kept])
    full = np.flatnonzero(counts >= 0.5 * np.median(counts))
    kept = kept[full[0]:full[-1] + 1] if len(full) >= 3 else kept
    nodes = np.array([points[band == b].mean(axis=0) for b in kept])
    for _ in range(_SMOOTH):
        nodes[1:-1] = (nodes[:-2] + nodes[1:-1] + nodes[2:]) / 3.0
    return nodes


def centerline(vertices: np.ndarray, faces: np.ndarray, base: np.ndarray, ball: float = _BALL,
               shifts: int = _SHIFTS) -> np.ndarray:
    """Polyline through the middle of a tube-like mesh, starting at the end nearest `base`.

    The surface is first drawn in onto its own axis: each vertex is moved, a few times over, to the centroid of
    the mesh's vertices within `ball` of it. The drawn-in points are then grouped in bands of equal distance
    over the surface from the base end, and the line runs through the bands' centroids. Past a bend those bands
    cut the tube at a slant, but since every drawn-in point already lies on the axis, so do their centroids."""
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces)
    tree = cKDTree(vertices)
    drawn = vertices.copy()
    for _ in range(shifts):
        drawn = np.array([vertices[near].mean(axis=0) for near in tree.query_ball_point(drawn, ball)])
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    length = np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)
    graph = coo_matrix((length, (edges[:, 0], edges[:, 1])), shape=(len(vertices),) * 2)
    gap = np.linalg.norm(vertices - base, axis=1)
    reach = dijkstra(graph, directed=False, indices=np.flatnonzero(gap <= gap.min() + _SEED), min_only=True)
    reach[~np.isfinite(reach)] = reach[np.isfinite(reach)].max()
    return _band_nodes(drawn, np.floor(reach / _STEP).astype(int))


@dataclass
class StraightDigit:
    """Placement of one finger: unbend along `line` (CT frame), then `after`. `thin` scales the finger's
    cross-section about the line, for a skin finger that is slimmer than the bone."""
    line: np.ndarray
    after: Similarity
    thin: float = 1.0

    def __post_init__(self) -> None:
        steps = np.diff(self.line, axis=0)
        self._arc = np.concatenate([[0.0], np.cumsum(np.linalg.norm(steps, axis=1))])
        tangents = steps / np.linalg.norm(steps, axis=1)[:, None]
        at_nodes = np.vstack([tangents[:1], tangents[:-1] + tangents[1:], tangents[-1:]])
        at_nodes /= np.linalg.norm(at_nodes, axis=1)[:, None]
        frames = [Rotation.identity()]
        for previous, current in zip(at_nodes[:-1], at_nodes[1:]):
            frames.append(_rotation_between(previous, current) * frames[-1])
        self._frames = Slerp(self._arc, Rotation.concatenate(frames))
        self._start = at_nodes[0]

    @property
    def length(self) -> float:
        return float(self._arc[-1])

    @property
    def direction(self) -> np.ndarray:
        return self._start

    def _along(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(arc length of the nearest point of the line, that point); beyond the ends the line runs on straight."""
        a, b = self.line[:-1], self.line[1:]
        seg = b - a
        t = np.einsum("pij,ij->pi", points[:, None, :] - a[None], seg) / np.einsum("ij,ij->i", seg, seg)
        last = len(seg) - 1
        low = np.where(np.arange(len(seg)) == 0, -np.inf, 0.0)
        high = np.where(np.arange(len(seg)) == last, np.inf, 1.0)
        t = np.clip(t, low, high)
        foot = a[None] + t[:, :, None] * seg[None]
        best = np.linalg.norm(points[:, None, :] - foot, axis=2).argmin(axis=1)
        rows = np.arange(len(points))
        arc = self._arc[best] + t[rows, best] * np.linalg.norm(seg[best], axis=1)
        return arc, foot[rows, best]

    def straighten(self, points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float64)
        out = np.empty_like(points)
        for start in range(0, len(points), 4096):
            chunk = points[start:start + 4096]
            arc, foot = self._along(chunk)
            frames = self._frames(np.clip(arc, 0.0, self._arc[-1]))
            out[start:start + 4096] = self.line[0] + arc[:, None] * self._start \
                + self.thin * frames.inv().apply(chunk - foot)
        return out

    def apply(self, points: np.ndarray) -> np.ndarray:
        return self.after.apply(self.straighten(points))


def skin_fingers(skin_points: np.ndarray, wrist: np.ndarray, elbow: np.ndarray, reach: float = 0.28,
                 edge: float = 0.03, ball: float = 0.015, cap: float = 0.010, link: float = 0.004,
                 length: float = 0.04) -> list[tuple[np.ndarray, np.ndarray]]:
    """(middle of the fingertip, unit axis pointing to the tip) for each finger of the skin's hand, from the skin
    alone. A fingertip is a point of the hand that is farther from the elbow than all skin within `ball` of it;
    the axis runs to it from the middle of the ring of skin about `length` back from the tip, measured over the surface so that
    the neighbouring fingers stay out of it. The skin is cut off at `reach` from the wrist; peaks near that cut
    are the cut itself and are dropped."""
    skin_points = np.asarray(skin_points, dtype=np.float64)
    from_elbow = np.linalg.norm(skin_points - elbow, axis=1)
    from_wrist = np.linalg.norm(skin_points - wrist, axis=1)
    keep = (from_wrist < reach) & (from_elbow > np.linalg.norm(wrist - elbow) - 0.02)
    hand, far, off = skin_points[keep], from_elbow[keep], from_wrist[keep]
    if len(hand) < 100:
        return []
    tree = cKDTree(hand)
    peaks = [i for i, near in enumerate(tree.query_ball_point(hand, ball))
             if far[i] >= far[near].max() and off[i] < reach - edge]
    tips: list[int] = []
    for i in sorted(peaks, key=lambda i: -far[i]):
        if all(np.linalg.norm(hand[i] - hand[j]) > ball for j in tips):
            tips.append(i)
    if not tips:
        return []
    pairs = tree.query_pairs(link, output_type="ndarray")
    graph = coo_matrix((np.linalg.norm(hand[pairs[:, 0]] - hand[pairs[:, 1]], axis=1), (pairs[:, 0], pairs[:, 1])),
                       shape=(len(hand),) * 2)
    over = dijkstra(graph, directed=False, indices=tips, limit=length)
    fingers = []
    for row, i in zip(over, tips):
        middle = hand[tree.query_ball_point(hand[i], cap)].mean(axis=0)
        root = hand[np.isfinite(row) & (row > 0.7 * length)]
        if len(root) < 20:
            continue
        axis = middle - root.mean(axis=0)
        fingers.append((middle, axis / np.linalg.norm(axis)))
    return fingers

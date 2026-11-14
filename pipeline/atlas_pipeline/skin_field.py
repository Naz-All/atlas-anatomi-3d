"""Signed distance to the skin, from a dense sample of its surface (positive outside)."""
from __future__ import annotations

import numpy as np
import trimesh
from scipy.spatial import cKDTree


class SkinField:
    def __init__(self, vertices: np.ndarray, faces: np.ndarray, samples: int = 800_000, seed: int = 7):
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        points, face_index = trimesh.sample.sample_surface(mesh, samples, seed=seed)
        self.points = np.asarray(points, dtype=np.float64)
        self.normals = np.asarray(mesh.face_normals[face_index], dtype=np.float64)
        self._tree = cKDTree(self.points)

    def _nearest(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        points = np.asarray(points, dtype=np.float64)
        _, index = self._tree.query(points)
        return points, index

    def signed(self, points: np.ndarray) -> np.ndarray:
        points, index = self._nearest(points)
        return np.einsum("ij,ij->i", points - self.points[index], self.normals[index])

    def clamp_inside(self, points: np.ndarray, margin: float = 0.001, passes: int = 3) -> np.ndarray:
        """Points closer than `margin` to the skin, or outside it, end up `margin` inside it. The first pass moves
        them along the nearest skin normal, which keeps their place along the skin; points that are still outside
        after that (far off to one side of the normal) are put `margin` inside their nearest skin point."""
        out = np.asarray(points, dtype=np.float64).copy()
        for step in range(passes):
            _, index = self._nearest(out)
            signed = np.einsum("ij,ij->i", out - self.points[index], self.normals[index])
            mask = signed > -margin
            if not mask.any():
                break
            if step == 0:
                out[mask] -= (signed[mask] + margin)[:, None] * self.normals[index[mask]]
            else:
                out[mask] = self.points[index[mask]] - margin * self.normals[index[mask]]
        return out

    def settle_inside(self, points: np.ndarray, margin: float = 0.001, band: float = 0.01, slope: float = 0.5,
                      max_peaks: int = 2000, seed: int = 11) -> np.ndarray:
        """Squeeze the layer of a part that lies near or outside the skin into the space under it, keeping the
        order of its points in depth, so a bulge that sticks out stays a bulge instead of being pressed flat
        onto the skin. How much has to be made up is local: it is the height of the nearest points that stick
        out, falling off by `slope` per metre of distance, so one bulge does not push the rest of a long part
        deeper. Points deeper than `band` plus that height stay where they are."""
        out = np.asarray(points, dtype=np.float64).copy()
        _, index = self._nearest(out)
        signed = np.einsum("ij,ij->i", out - self.points[index], self.normals[index])
        peaks = np.flatnonzero(signed > -margin)
        if not len(peaks):
            return out
        if len(peaks) > max_peaks:
            peaks = np.random.default_rng(seed).choice(peaks, max_peaks, replace=False)
        height = signed[peaks] + margin
        excess = np.zeros(len(out))
        for start in range(0, len(out), 4096):
            rows = slice(start, start + 4096)
            gap = np.linalg.norm(out[rows, None, :] - out[None, peaks, :], axis=2)
            excess[rows] = np.maximum((height[None, :] - slope * gap).max(axis=1), 0.0)
        depth = band + excess
        mask = (excess > 0) & (signed > -depth)
        room = depth[mask] - margin
        target = -depth[mask] + (signed[mask] + depth[mask]) * room / (room + excess[mask])
        out[mask] += (np.minimum(target, signed[mask]) - signed[mask])[:, None] * self.normals[index[mask]]
        return out

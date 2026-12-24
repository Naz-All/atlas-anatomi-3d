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


class ShellBody:
    """Inside and outside of a body whose skin is modelled as a shell (an outer and an inner surface, as
    BodyParts3D's male skin). The skin is voxelized at `voxel` metres and the outside flooded from the edge of the
    grid, with openings narrower than about 2 * seal voxels (nostrils, mouth, eyes) sealed for the flood. Points
    in the skin's own voxels count as inside, so only points more than about a voxel out read as outside."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray, voxel: float = 0.002, seal: int = 3):
        from scipy import ndimage
        self.mesh = trimesh.Trimesh(vertices, faces, process=False)
        points = trimesh.sample.sample_surface(self.mesh, int(self.mesh.area / (voxel / 2) ** 2), seed=7)[0]
        self.lo, self.voxel = points.min(axis=0) - 6 * voxel, voxel
        index = np.floor((points - self.lo) / voxel).astype(int)
        wall = np.zeros(index.max(axis=0) + 7, bool)
        wall[tuple(index.T)] = True
        sealed = ndimage.binary_dilation(wall, iterations=seal)
        self.exterior = ndimage.binary_dilation(~ndimage.binary_fill_holes(sealed), iterations=seal, mask=~wall)

    def outside(self, points: np.ndarray) -> np.ndarray:
        index = np.floor((np.asarray(points, dtype=np.float64) - self.lo) / self.voxel).astype(int)
        valid = np.all((index >= 0) & (index < self.exterior.shape), axis=1)
        out = np.ones(len(index), bool)  # off the grid is outside
        out[valid] = self.exterior[tuple(index[valid].T)]
        return out

    def outer_faces(self, probe: float = 0.003) -> np.ndarray:
        """The triangles of the outer surface: the point `probe` out along the normal lies outside the body (on
        the inner surface it lies inside, which is why a SkinField on the whole shell reads the inside of the body
        as outside)."""
        return self.outside(self.mesh.triangles_center + probe * self.mesh.face_normals)


def outer_faces(vertices: np.ndarray, faces: np.ndarray, voxel: float = 0.002, seal: int = 3) -> np.ndarray:
    return ShellBody(vertices, faces, voxel, seal).outer_faces()

def tuck_into_skin(vertices: np.ndarray, faces: np.ndarray, skin: SkinField, margin: float, max_move: float,
                   rings: int, only: np.ndarray | None = None) -> np.ndarray | None:
    """The mesh with the vertices that come within `margin` of the skin (or poke through it) moved in, the move
    spread over `rings` rings of neighbours with fading weight, so a tip is rounded in rather than cut flat.
    With `only`, just those vertices may be moved themselves. None when nothing has to move or the move would
    exceed `max_move`."""
    from scipy.sparse import coo_matrix, diags
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces)
    move = skin.clamp_inside(vertices, margin=margin) - vertices
    if only is not None:  # vertices known to be inside stay, whatever the field reads there
        move[~only] = 0.0
    size = np.linalg.norm(move, axis=1)
    if size.max() <= 1e-6 or size.max() > max_move:
        return None
    n = len(vertices)
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    adjacency = coo_matrix((np.ones(2 * len(edges)), (np.r_[edges[:, 0], edges[:, 1]], np.r_[edges[:, 1], edges[:, 0]])),
                           shape=(n, n)).tocsr()
    adjacency.data[:] = 1.0
    average = diags(1.0 / np.maximum(np.asarray(adjacency.sum(axis=1)).ravel(), 1)) @ adjacency
    spread = move.copy()
    moved = size[:, None] > 0
    for _ in range(rings):  # each pass carries the move one ring further, weaker
        spread = np.where(moved, move, average @ spread)
    return skin.clamp_inside(vertices + spread, margin=margin)

"""Clean-up of BodyParts3D meshes: weld split vertices, and subdivide the coarse muscles once.

BodyParts3D OBJ files repeat a vertex wherever its normal or texture changes, so every muscle is a patchwork of
pieces that only touch: shading breaks along the seams, and loop subdivision (which treats the seams as open
edges) followed by smoothing tears the surface into spikes. Welded first, the muscles are closed surfaces and
subdivide cleanly."""
from __future__ import annotations

import numpy as np
import trimesh

# A muscle whose edges average longer than this is subdivided once (its triangles show as facets).
COARSE_EDGE_M = 0.004


def weld(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The same surface with vertices at the same place merged into one."""
    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=np.float64), np.asarray(faces), process=False)
    mesh.merge_vertices()
    return np.asarray(mesh.vertices), np.asarray(mesh.faces)


def _closed_without_doubles(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """The mesh without triangles that appear twice (both copies: a flap of zero thickness) and the vertices
    left unused, or None when the rest is not a closed surface with every edge shared by exactly two triangles."""
    ordered = np.sort(faces, axis=1)
    _, first, count = np.unique(ordered, axis=0, return_index=True, return_counts=True)
    kept = faces[np.sort(first[count == 1])]
    if not len(kept):
        return None
    edges = np.sort(np.concatenate([kept[:, [0, 1]], kept[:, [1, 2]], kept[:, [2, 0]]]), axis=1)
    _, uses = np.unique(edges, axis=0, return_counts=True)
    if not (uses == 2).all():
        return None
    mesh = trimesh.Trimesh(vertices, kept, process=False)
    mesh.remove_unreferenced_vertices()
    return np.asarray(mesh.vertices), np.asarray(mesh.faces)


def refine_muscle(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Welded, and when coarse (mean edge over COARSE_EDGE_M) and closed, subdivided once by Loop's scheme, which
    rounds the surface towards its smooth limit (no smoothing pass after it: on these meshes that blew up)."""
    vertices, faces = weld(vertices, faces)
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    if mesh.edges_unique_length.mean() <= COARSE_EDGE_M:
        return vertices, faces
    closed = _closed_without_doubles(vertices, faces)
    if closed is None:
        return vertices, faces
    finer_vertices, finer_faces = trimesh.remesh.subdivide_loop(*closed, iterations=1)
    return np.asarray(finer_vertices), np.asarray(finer_faces)


def taubin(vertices: np.ndarray, faces: np.ndarray, iterations: int, lamb: float = 0.5, nu: float = 0.53
           ) -> np.ndarray:
    """Taubin smoothing (alternating shrink and inflate steps of the umbrella Laplacian), which irons out small
    ridges without shrinking the part. The Laplacian is built here from the mesh's unique edges with every row
    summing to one: trimesh's own (smoothing.laplacian_calculation) leaves rows of welded BodyParts3D muscles
    summing to 0.5, and each step then pulls those vertices half way to the origin."""
    from scipy.sparse import coo_matrix, diags
    vertices = np.asarray(vertices, dtype=np.float64).copy()
    faces = np.asarray(faces)
    n = len(vertices)
    edges = np.unique(np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1), axis=0)
    edges = edges[edges[:, 0] != edges[:, 1]]
    adjacency = coo_matrix((np.ones(2 * len(edges)), (np.r_[edges[:, 0], edges[:, 1]], np.r_[edges[:, 1], edges[:, 0]])),
                           shape=(n, n)).tocsr()
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    average = diags(np.where(degree > 0, 1.0 / np.maximum(degree, 1), 0.0)) @ adjacency
    lonely = degree == 0  # vertices on no edge stay where they are
    for index in range(iterations):
        step = average @ vertices - vertices
        step[lonely] = 0.0
        vertices += (lamb if index % 2 == 0 else -nu) * step
    return vertices

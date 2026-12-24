import numpy as np
import trimesh

from atlas_pipeline.mesh_refine import COARSE_EDGE_M, refine_muscle, weld
from atlas_pipeline.skin_field import outer_faces


def split(mesh):
    """Every triangle with its own three vertices, as BodyParts3D's OBJ files repeat them along seams."""
    return mesh.vertices[mesh.faces].reshape(-1, 3), np.arange(3 * len(mesh.faces)).reshape(-1, 3)


def test_weld_merges_repeated_vertices_and_keeps_the_surface():
    ball = trimesh.creation.icosphere(subdivisions=2, radius=0.03)
    vertices, faces = weld(*split(ball))
    assert len(vertices) == len(ball.vertices)
    assert np.allclose(np.sort(vertices[faces].reshape(-1, 3), axis=0), np.sort(ball.vertices[ball.faces].reshape(-1, 3), axis=0))


def test_refine_muscle_subdivides_a_coarse_split_mesh_into_a_closed_rounder_one():
    coarse = trimesh.creation.icosphere(subdivisions=1, radius=0.03)
    assert coarse.edges_unique_length.mean() > COARSE_EDGE_M
    vertices, faces = refine_muscle(*split(coarse))
    finer = trimesh.Trimesh(vertices, faces, process=False)
    assert len(faces) == 4 * len(coarse.faces) and finer.is_watertight
    radius = np.linalg.norm(vertices, axis=1)
    assert radius.std() < np.linalg.norm(coarse.vertices[coarse.faces].mean(axis=1), axis=1).std() + 1e-9
    assert abs(radius.mean() - 0.03) < 0.003


def test_refine_muscle_only_welds_fine_or_open_meshes():
    fine = trimesh.creation.icosphere(subdivisions=4, radius=0.03)
    assert len(refine_muscle(*split(fine))[1]) == len(fine.faces)
    open_cap = trimesh.creation.icosphere(subdivisions=1, radius=0.03)
    open_cap = trimesh.Trimesh(open_cap.vertices, open_cap.faces[open_cap.triangles_center[:, 2] < 0.02])
    vertices, faces = refine_muscle(*split(open_cap))
    assert len(faces) == len(open_cap.faces)


def test_outer_faces_picks_the_outer_surface_of_a_shell():
    outer = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    inner = trimesh.creation.icosphere(subdivisions=4, radius=0.097)
    inner.faces = inner.faces[:, ::-1]  # the inner surface faces into the body
    shell = trimesh.util.concatenate([outer, inner])
    mask = outer_faces(shell.vertices, shell.faces)
    assert mask[:len(outer.faces)].mean() > 0.98 and mask[len(outer.faces):].mean() < 0.02

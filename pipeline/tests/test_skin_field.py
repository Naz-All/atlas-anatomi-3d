import numpy as np
import trimesh

from atlas_pipeline.skin_field import SkinField


def test_signed_distance_and_clamp_on_a_sphere():
    s = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    field = SkinField(s.vertices, s.faces, samples=50_000)
    d = field.signed(np.array([[0, 0, 0], [0.12, 0, 0]]))
    assert abs(d[0] + 0.1) < 0.003 and abs(d[1] - 0.02) < 0.003
    assert abs(np.linalg.norm(field.clamp_inside(np.array([[0, 0.13, 0]]))) - 0.099) < 0.003


def test_clamp_leaves_points_already_inside():
    s = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    field = SkinField(s.vertices, s.faces, samples=50_000)
    inside = np.array([[0.0, 0.02, 0.0]])
    assert np.array_equal(field.clamp_inside(inside), inside)


def test_clamp_inside_brings_far_points_off_the_normal_back_inside():
    box = trimesh.creation.box(extents=[0.2, 0.2, 0.2])
    skin = SkinField(box.vertices, box.faces, samples=100_000)
    far = np.array([[0.3, 0.3, 0.0], [0.25, -0.4, 0.12], [0.5, 0.0, 0.0]])   # diagonal from an edge or corner
    clamped = skin.clamp_inside(far, margin=0.001)
    assert (np.abs(clamped) <= 0.1 + 1e-9).all()
    assert (skin.signed(clamped) <= 0).all()

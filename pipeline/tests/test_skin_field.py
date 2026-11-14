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


def test_settle_inside_keeps_a_bulge_that_sticks_out_in_shape():
    s = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    field = SkinField(s.vertices, s.faces, samples=200_000)
    radii = np.linspace(0.085, 0.112, 28)                      # a rod that pokes 12 mm out of the skin
    rod = np.column_stack([radii, np.zeros(28), np.zeros(28)])
    far = np.array([[0.0, 0.095, 0.0], [0.0, 0.0, 0.05]])      # near the skin elsewhere, and deep
    settled = field.settle_inside(np.vstack([rod, far]), margin=0.001)
    depth = field.signed(settled[:28])
    assert depth.max() < -0.0005                               # all of it is under the skin
    assert (np.diff(depth) > 0.0002).all()                     # still in order, not pressed onto one surface
    assert np.linalg.norm(field.clamp_inside(settled) - settled, axis=1).max() < 0.0005
    assert np.allclose(settled[28:], far)                      # the rest of the part is left alone


def test_settle_inside_leaves_parts_under_the_skin():
    s = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    field = SkinField(s.vertices, s.faces, samples=50_000)
    inside = np.array([[0.0, 0.09, 0.0], [0.02, 0.0, 0.0]])
    assert np.array_equal(field.settle_inside(inside), inside)

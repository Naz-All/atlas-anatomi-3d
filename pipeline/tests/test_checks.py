import numpy as np
import pytest
import trimesh

from atlas_pipeline.checks import (coincident_pairs, contained_fraction, duplicate_names, outside_skin,
                                   side_mismatches, vessel_gaps)
from atlas_pipeline.parts import Part
from atlas_pipeline.skin_field import SkinField


def grid(n, z=0.0, size=0.1):
    xs = np.linspace(0, size, n)
    v = np.array([[x, y, z] for x in xs for y in xs])
    f = [[i * n + j, i * n + j + 1, (i + 1) * n + j] for i in range(n - 1) for j in range(n - 1)]
    return v, np.array(f)


def test_coincident_pairs_finds_patch_on_surface_and_ignores_offset_copy():
    big_v, big_f = grid(20)
    patch_v, patch_f = grid(6, size=0.04)
    far_v, far_f = grid(6, z=0.01, size=0.04)
    pairs = coincident_pairs([("big", big_v, big_f), ("patch", patch_v, patch_f), ("far", far_v, far_f)])
    assert [(a, b) for a, b, _ in pairs] == [("patch", "big")]


def P(id, en, side, source, verts, system="muscular"):
    return Part(id, system, side, "perempuan-asli", source, id, {"en": en}, np.asarray(verts, float),
                np.array([[0, 1, 2]]))


def test_outside_skin_measures_the_part_that_pokes_out():
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    pts = np.array([[0, 0, 0], [0.0, 0.05, 0], [0.13, 0, 0], [0, 0.13, 0]])
    (row,) = outside_skin([P("a", "A", "none", "hra", pts)], SkinField(sphere.vertices, sphere.faces, samples=50_000))
    assert abs(row["fraction"] - 0.5) < 1e-9 and abs(row["max_mm"] - 30) < 3


def test_outside_skin_skips_the_skin_itself():
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    skin_part = P("s", "Skin", "none", "hra", sphere.vertices * 1.2, "integumentary")
    assert outside_skin([skin_part], SkinField(sphere.vertices, sphere.faces, samples=50_000)) == []


def test_contained_fraction_in_a_cube():
    cube = trimesh.creation.box().vertices
    assert contained_fraction(np.array([[0, 0, 0], [0.4, 0.4, 0.4], [2, 0, 0], [0, 0, 3]]), cube) == 0.5


def test_vessel_gaps_reports_millimetres():
    a = P("BP3D:FJ1", "Right subclavian artery", "right", "bodyparts3d", [[0, 0, 0], [0.01, 0, 0], [0.02, 0, 0]],
          "arterial")
    b = P("HRA:x", "Brachiocephalic artery", "none", "hra", [[0.025, 0, 0], [0.03, 0, 0], [0.04, 0, 0]], "arterial")
    assert vessel_gaps([a], [b]) == [{"fitted": "BP3D:FJ1", "hra": "HRA:x", "gap_mm": pytest.approx(5.0)}]


def test_vessel_gaps_ignores_far_vessels_and_sorts_largest_first():
    a = P("BP3D:FJ1", "A", "none", "bodyparts3d", [[0, 0, 0], [0.01, 0, 0], [0.02, 0, 0]], "arterial")
    c = P("BP3D:FJ2", "C", "none", "bodyparts3d", [[0, 1, 0], [0.01, 1, 0], [0.02, 1, 0]], "venous")
    far = P("BP3D:FJ3", "F", "none", "bodyparts3d", [[5, 5, 5], [5.01, 5, 5], [5, 5.01, 5]], "venous")
    b = P("HRA:x", "B", "none", "hra", [[0.021, 0, 0], [0.03, 0, 0], [0.04, 0, 0]], "arterial")
    d = P("HRA:y", "D", "none", "hra", [[0.03, 1, 0], [0.04, 1, 0], [0.05, 1, 0]], "venous")
    rows = vessel_gaps([a, c, far], [b, d])
    assert [r["fitted"] for r in rows] == ["BP3D:FJ2", "BP3D:FJ1"] and rows[0]["hra"] == "HRA:y"


def test_side_mismatches_flags_left_part_on_the_right():
    def tri(x):
        return [[x, 1, 0], [x + 0.01, 1, 0], [x, 1.1, 0]]

    parts = [P("a", "Left femur", "left", "bonehub", tri(-0.12)), P("b", "Left x", "left", "hra", tri(0.1)),
             P("c", "Left y", "left", "hra", tri(-0.02)), P("d", "Right z", "right", "hra", tri(0.2))]
    assert side_mismatches(parts) == ["a", "d"]


def test_duplicate_names_across_sources():
    v = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    parts = [P("HRA:a", "Left ureter", "left", "hra", v), P("BP3D:FJ1", "left ureter", "left", "bodyparts3d", v),
             P("HRA:b", "Renal papilla (a)", "left", "hra", v), P("HRA:c", "Renal papilla (b)", "left", "hra", v)]
    assert duplicate_names(parts) == [("HRA:a", "BP3D:FJ1")]


def test_contained_fraction_with_a_tolerance_and_hull_excess():
    from atlas_pipeline.checks import hull_excess
    cube = trimesh.creation.box().vertices                                # ±0,5 m
    points = np.array([[0, 0, 0], [0.55, 0, 0], [0.62, 0, 0], [0, 0, 3]])
    assert contained_fraction(points, cube, tolerance_m=0.1) == 0.5
    assert np.allclose(hull_excess(points, cube), [-0.5, 0.05, 0.12, 2.5])

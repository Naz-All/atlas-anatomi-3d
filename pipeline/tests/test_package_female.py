import numpy as np
import pytest

from atlas_pipeline.package_female import AssemblyError, assemble_female, fma_crosswalk
from atlas_pipeline.parts import Part


def tri(x, y=1.0, z=0.0):
    return np.array([[x, y, z], [x + 0.01, y, z], [x, y + 0.05, z + 0.01]]), np.array([[0, 1, 2]])


def P(id, en, side, source, x, system="skeletal", origin="perempuan-asli", y=1.0, z=0.0, fma=None):
    v, f = tri(x, y, z)
    return Part(id, system, side, origin, source, id, {"en": en}, v, f, fma=fma)


GROUPS = {
    "hra": [P("HRA:VH_F_skin", "Skin", "none", "hra", -0.2, "integumentary", y=-0.79),
            P("HRA:nose", "Nose", "none", "hra", 0.0, "integumentary", y=0.8, z=0.12)],
    "bonehub": [P("BH:FEMUR_LEFT", "Left femur", "left", "bonehub", 0.12)],
    "andreassen": [P("AND:muscle:soleus:right", "Right soleus", "right", "andreassen", -0.1, "muscular")],
    "bodyparts3d": [P("BP3D:FJ1", "Left deltoid", "left", "bodyparts3d", 0.2, "muscular", "dipasang-dari-laki-laki")],
}


def test_assembled_body_keeps_left_positive_x_and_front_positive_z(tmp_path):
    parts = {p["id"]: p for p in assemble_female(GROUPS, tmp_path, [], frozenset())["parts"]}

    def cx(p):
        return (p["bounds"][0][0] + p["bounds"][1][0]) / 2

    assert cx(parts["BH:FEMUR_LEFT"]) > 0 > cx(parts["AND:muscle:soleus:right"])
    assert parts["HRA:nose"]["bounds"][1][2] == max(p["bounds"][1][2] for p in parts.values())
    assert min(p["bounds"][0][1] for p in parts.values()) == 0.0
    assert {p["origin"] for p in parts.values()} == {"perempuan-asli", "dipasang-dari-laki-laki"}


def test_assembly_rejects_wrong_side_duplicates_and_male_origin(tmp_path):
    for bad in (P("BH:x", "Left x", "left", "bonehub", -0.3),
                P("BP3D:FJ2", "Left femur", "left", "bodyparts3d", 0.12, origin="dipasang-dari-laki-laki"),
                P("BP3D:FJ3", "Thing", "none", "bodyparts3d", 0.0, origin="laki-laki-asli"),
                P("BH:FEMUR_LEFT", "Left femur again", "left", "bonehub", 0.12)):
        with pytest.raises(AssemblyError, match=bad.id):
            assemble_female({**GROUPS, "extra": [bad]}, tmp_path, [], frozenset())


def test_assembly_fails_when_a_part_pokes_out_unless_allowed(tmp_path):
    outside = [{"id": "BH:FEMUR_LEFT", "fraction": 0.3, "max_mm": 12.0}]
    with pytest.raises(AssemblyError, match="BH:FEMUR_LEFT"):
        assemble_female(GROUPS, tmp_path, outside, frozenset())
    assert assemble_female(GROUPS, tmp_path, outside, frozenset({"BH:FEMUR_LEFT"}))["body"] == "female"


def test_fma_crosswalk_takes_only_single_counterparts():
    male = [P("BP3D:FJ1", "Left femur", "left", "bodyparts3d", 0.1, fma="FMA24474"),
            P("BP3D:FJ2", "Left temporal bone", "left", "bodyparts3d", 0.1, fma="FMA52737"),
            P("BP3D:FJ3", "Frontal bone", "none", "bodyparts3d", 0.0, fma="FMA52734"),
            P("BP3D:FJ4", "Left soleus", "left", "bodyparts3d", 0.1, "muscular", fma="FMA22542"),
            P("BP3D:FJ5", "Left adductor magnus", "left", "bodyparts3d", 0.1, "muscular", fma="FMA22443"),
            P("BP3D:FJ6", "Left adductor minimus", "left", "bodyparts3d", 0.1, "muscular", fma="FMA74997")]
    by_stem, by_key = fma_crosswalk(male)
    assert by_stem == {"FEMUR_LEFT": "FMA24474"}
    assert by_key == {("soleus", "left"): "FMA22542"}


def test_conform_to_skin_moves_tissue_under_the_skin_and_notes_reshaped_parts():
    import trimesh
    from atlas_pipeline.package_female import conform_to_skin
    from atlas_pipeline.skin_field import SkinField
    ball = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    skin = SkinField(ball.vertices, ball.faces, samples=100_000)
    poking = np.array([[0.0, 0.0, 0.0], [0.13, 0.0, 0.0], [0.0, 0.12, 0.0]])
    deep = np.array([[0.0, 0.0, 0.0], [0.02, 0.0, 0.0], [0.0, 0.02, 0.0]])
    faces = np.array([[0, 1, 2]])
    a = Part("AND:muscle:a:left", "muscular", "left", "perempuan-asli", "andreassen", "a", {"en": "A"}, poking, faces,
             notes=("pose-disesuaikan",))
    b = Part("AND:muscle:b:left", "muscular", "left", "perempuan-asli", "andreassen", "b", {"en": "B"}, deep, faces,
             notes=("pose-disesuaikan",))
    moved, kept = conform_to_skin([a, b], skin, margin=0.003, smooth=0)
    assert (skin.signed(moved.vertices) <= -0.002).all()
    assert moved.notes == ("pose-disesuaikan", "bentuk-disesuaikan")
    assert np.allclose(kept.vertices, deep) and kept.notes == ("pose-disesuaikan",)


def test_conform_to_skin_smooths_ridges_and_keeps_the_part_under_the_skin_and_its_size():
    import trimesh
    from atlas_pipeline.package_female import conform_to_skin
    from atlas_pipeline.skin_field import SkinField
    ball = trimesh.creation.icosphere(subdivisions=4, radius=0.1)
    skin = SkinField(ball.vertices, ball.faces, samples=100_000)
    blob = trimesh.creation.icosphere(subdivisions=4, radius=0.05)
    rough = blob.vertices * (1 + 0.04 * np.sign(np.sin(blob.vertices[:, 1] * 400)))[:, None]  # undakan seperti irisan CT
    part = Part("AND:muscle:c:left", "muscular", "left", "perempuan-asli", "andreassen", "c", {"en": "C"}, rough,
                np.asarray(blob.faces))

    def ridges(vertices):
        mesh = trimesh.Trimesh(vertices, blob.faces, process=False)
        lap = trimesh.smoothing.laplacian_calculation(mesh)
        return np.linalg.norm(lap.dot(vertices) - vertices, axis=1).mean()

    (smoothed,) = conform_to_skin([part], skin, margin=0.003)
    assert ridges(smoothed.vertices) < 0.5 * ridges(rough)
    assert (skin.signed(smoothed.vertices) <= -0.002).all()
    size = lambda v: np.linalg.norm(v - v.mean(axis=0), axis=1).mean()  # noqa: E731
    assert abs(size(smoothed.vertices) - size(rough)) < 0.03 * size(rough)


def test_tuck_into_skin_rounds_a_poking_tip_in_and_leaves_the_rest():
    import trimesh
    from atlas_pipeline.package_female import BONE_SKIN_MARGIN_M, tuck_into_skin
    from atlas_pipeline.skin_field import SkinField
    ball = trimesh.creation.icosphere(subdivisions=5, radius=0.1)
    skin = SkinField(ball.vertices, ball.faces, samples=200_000)
    rod = trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(
        *(lambda m: (m.vertices, m.faces))(trimesh.creation.cylinder(radius=0.005, height=0.06, sections=24)), 0.002))
    rod.vertices[:, 2] += 0.072  # the tip at z = 0.102: 2 mm through the skin
    out = tuck_into_skin(rod.vertices, rod.faces, skin)
    assert out is not None
    assert (skin.signed(out) <= -BONE_SKIN_MARGIN_M + 1e-4).all()
    far = rod.vertices[:, 2] < 0.06
    assert np.allclose(out[far], rod.vertices[far])
    deep = trimesh.creation.cylinder(radius=0.005, height=0.04, sections=24)
    assert tuck_into_skin(deep.vertices, deep.faces, skin) is None
    rod.vertices[:, 2] += 0.02  # 22 mm through: too far to tuck
    assert tuck_into_skin(rod.vertices, rod.faces, skin) is None

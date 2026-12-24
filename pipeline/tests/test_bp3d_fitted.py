import numpy as np
import pytest
import trimesh

from atlas_pipeline.bp3d_fitted import fit_bp3d, long_bone_stretches, select_fitted
from atlas_pipeline.bp3d_tables import ElementConcepts
from atlas_pipeline.parts import Part
from atlas_pipeline.skin_field import SkinField

BOX = trimesh.creation.box(extents=[0.01, 0.01, 0.01])


def part(name, system, fj="FJ1"):
    return Part(f"BP3D:{fj}", system, "none", "laki-laki-asli", "bodyparts3d", fj, {"en": name}, BOX.vertices,
                BOX.faces)


@pytest.mark.parametrize("name,system,partof,kept", [
    ("Left gluteus maximus", "muscular", (), False), ("Left deltoid", "muscular", (), True),
    ("Left medial rectus", "muscular", (), False), ("Rectus capitis anterior", "muscular", (), True),
    ("Hyoid bone", "skeletal", (), True), ("Left femur", "skeletal", (), False),
    ("Lower secondary canine tooth", "skeletal", (), False),
    ("Left first costal cartilage", "connective", (), True), ("Intervertebral disk of axis", "connective", (), False),
    ("Stomach", "digestive", (), True), ("Liver", "digestive", (), False), ("Left adrenal gland", "endocrine", (), True),
    ("Left renal artery", "arterial", (), False), ("Left femoral artery", "arterial", (), True),
    ("Brachiocephalic trunk", "arterial", (), False), ("Left testicular artery", "arterial", (), False),
    ("Left sciatic nerve", "nervous", ("FMA9903",), True), ("Pons", "nervous", ("FMA50801",), False),
    ("External ear", "sensory", (), True), ("Left lens", "sensory", (), False),
    ("Skin", "integumentary", (), False), ("Urethra", "urinary", (), False), ("Spleen", "lymphatic", (), False),
    # tambahan
    ("Left ureter", "urinary", (), False), ("Left optic nerve", "nervous", (), False),
    ("Left frontal nerve", "nervous", (), True), ("Corpus callosum", "nervous", (), False),
    ("Left vocal ligament", "respiratory", (), True), ("Trachea", "respiratory", (), False),
    ("Left lacrimal gland", "sensory", (), True), ("Flexor retinaculum of left wrist", "sensory", (), True),
    ("Prostate", "reproductive", (), False), ("Left femoral vein", "venous", (), True),
    ("Inferior vena cava", "venous", (), False), ("Left adductor minimus", "muscular", (), False),
])
def test_select_fitted_rules(name, system, partof, kept):
    p = part(name, system)
    selected, report = select_fitted([p], {p.id: ElementConcepts(frozenset(), frozenset(partof))},
                                     {"left renal artery"})
    assert (selected == [p]) is kept and len(report) == 1
    assert report[0]["id"] == p.id and report[0]["name"] == name and report[0]["reason"]


def test_select_fitted_takes_fallback_bones(monkeypatch):
    import atlas_pipeline.bp3d_fitted as fitted
    monkeypatch.setattr(fitted, "SEGMENT_FALLBACKS", frozenset({"CAPITATE_LEFT"}))
    p, q = part("Left capitate", "skeletal", "FJ2"), part("Right capitate", "skeletal", "FJ3")
    selected, _ = select_fitted([p, q], {}, set())
    assert selected == [p]


def test_fit_bp3d_follows_bones_and_stays_inside_skin():
    femur = trimesh.creation.cylinder(radius=0.02, segment=[[0.1, 0.5, 0], [0.1, 0.9, 0]])
    bone = Part("BP3D:FJ9", "skeletal", "left", "laki-laki-asli", "bodyparts3d", "FJ9", {"en": "Left femur"},
                femur.vertices, femur.faces)
    shell = trimesh.creation.cylinder(radius=0.06, segment=[[0.15, 0.4, 0], [0.15, 1.0, 0]])
    skin = SkinField(shell.vertices, shell.faces, samples=100_000)
    muscle = part("Left vastus lateralis", "muscular", "FJ8")
    muscle = Part(**{**muscle.__dict__, "vertices": femur.vertices + [0.035, 0, 0]})
    (fitted,) = fit_bp3d([muscle], [bone], None, {"FEMUR_LEFT": femur.vertices + [0.05, 0, 0]}, skin)
    assert fitted.origin == "dipasang-dari-laki-laki" and fitted.source == "bodyparts3d" and fitted.id == "BP3D:FJ8"
    assert abs(fitted.vertices[:, 0].mean() - (muscle.vertices[:, 0].mean() + 0.05)) < 0.01
    assert (skin.signed(fitted.vertices) <= 0).all()


def test_stem_transforms_keep_the_global_scale_and_follow_a_turned_hand():
    from scipy.spatial.transform import Rotation
    from atlas_pipeline.bp3d_fitted import stem_transforms
    from atlas_pipeline.registration import Similarity

    def bone(extents, centre):
        return trimesh.creation.box(extents=extents).subdivide().subdivide().apply_translation(centre)

    male = {"FEMUR_LEFT": bone([0.04, 0.40, 0.04], [0.1, 0.6, 0.0]),
            "TIBIA_LEFT": bone([0.035, 0.38, 0.035], [0.1, 0.2, 0.0]),
            "VERTEBRA_L1": bone([0.05, 0.03, 0.04], [0.0, 1.1, -0.05]),
            "VERTEBRA_L2": bone([0.05, 0.03, 0.045], [0.0, 1.06, -0.05]),
            "SACRUM": bone([0.10, 0.10, 0.05], [0.0, 0.95, -0.08]),
            "METACARPAL_2_LEFT": bone([0.010, 0.07, 0.012], [0.40, 0.75, 0.0]),
            "METACARPAL_3_LEFT": bone([0.011, 0.075, 0.012], [0.42, 0.75, 0.0]),
            "PHALANGE_HAND_2_LEFT": bone([0.009, 0.08, 0.010], [0.40, 0.66, 0.0])}
    turn = Similarity(1.0, Rotation.from_rotvec([0, 0, np.pi / 2]).as_matrix(), np.zeros(3))
    hand_pivot = np.array([0.41, 0.79, 0.0])
    female = {}
    for stem, mesh in male.items():
        v = np.asarray(mesh.vertices) + [0.01, 0.0, 0.0]
        if "HAND" in stem or "METACARPAL" in stem:                       # tangan perempuan diputar 90°
            v = (v - hand_pivot) @ turn.rotation.T + hand_pivot + [0.05, 0.0, 0.0]
        female[stem] = v
    grouped = {s: (np.asarray(m.vertices), np.asarray(m.faces)) for s, m in male.items()}
    transforms = stem_transforms(grouped, female)
    for stem, (v, _) in grouped.items():
        assert abs(transforms[stem].scale - 1.0) < 0.02
        assert np.abs(transforms[stem].apply(v) - female[stem]).max() < 0.01, stem


def _rod(length, x=0.0):
    mesh = trimesh.creation.cylinder(radius=0.01, height=length, sections=16)
    mesh = mesh.subdivide().subdivide()
    return np.asarray(mesh.vertices) + [x, 0.0, 0.0], np.asarray(mesh.faces)


def test_long_bone_stretch_lays_the_male_bone_end_to_end_on_the_female_one():
    from atlas_pipeline.registration import Similarity
    male = {"FEMUR_LEFT": _rod(0.46, 0.1), "FEMUR_RIGHT": _rod(0.46, -0.1), "SKULL_CRANIAL_MAXILLA": _rod(0.2)}
    left, right = _rod(0.42, 0.1)[0], _rod(0.42, -0.1)[0]
    right = right[right[:, 2] < 0.13]                          # the right femur is cut 80 mm short at the top
    female = {"FEMUR_LEFT": left, "FEMUR_RIGHT": right, "SKULL_CRANIAL_MAXILLA": _rod(0.2)[0]}
    same = Similarity(1.0, np.eye(3), np.zeros(3))
    stretches = long_bone_stretches(male, female, {stem: same for stem in male})
    assert set(stretches) == {"FEMUR_LEFT", "FEMUR_RIGHT"}
    whole = stretches["FEMUR_LEFT"].apply(male["FEMUR_LEFT"][0])[:, 2]
    assert abs(whole.min() + 0.21) < 1e-6 and abs(whole.max() - 0.21) < 1e-6
    cut = stretches["FEMUR_RIGHT"].apply(male["FEMUR_RIGHT"][0])[:, 2]
    assert abs(cut.min() + 0.21) < 1e-3 and abs(cut.max() - 0.21) < 1e-3   # reaches where the whole bone would end

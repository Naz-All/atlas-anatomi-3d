import numpy as np
import pytest
import trimesh

from atlas_pipeline.andreassen import ANDREASSEN_MUSCLES, TissueItem, classify_member, tissue_to_parts, warp_ct_tissue
from atlas_pipeline.registration import Similarity
from atlas_pipeline.skeleton_fit import SkeletonFit

ROOT = "Final 3D STL Models-stl"


@pytest.mark.parametrize("member,expected", [
    ("VHF/Left/Muscles/Semitendonosus.stl", ("muscle", "semitendinosus", "left")),
    ("VHF/Right/Muscles/lliacus.stl", ("muscle", "iliacus", "right")),
    ("Gastrocnemius_Lateral_L.stl", ("muscle", "gastrocnemius lateral", "left")),
    ("R_Biceps_Femoris_Short.stl", ("muscle", "biceps femoris short", "right")),
    ("VHF/Left/Bones/Femur.stl", ("bone", "femur", "left")),
    ("VHF/Left/Ligaments/Anterior_Cruciate.stl", ("ligament", "anterior cruciate", "left")),
    ("VHF/Right/Cartilage/Tibiofemoral_Cartilage.stl", ("cartilage", "tibiofemoral", "right")),
    ("VHF/Left/Fat/Outer_Fat.stl", None),
    # nama anggota zip asli
    (f"{ROOT}/Left/VHF_Left_Muscle_Illiacus_smooth.stl", ("muscle", "iliacus", "left")),
    (f"{ROOT}/Right/VHF_Right_Muscle_QuadratisFemoris_smooth.stl", ("muscle", "quadratus femoris", "right")),
    (f"{ROOT}/Right/VHF_Right_Muscle_Semitendonosus_smooth.stl", ("muscle", "semitendinosus", "right")),
    (f"{ROOT}/Right/VHF_Right_Muscle_BicepsFemorisLongHead_smooth.stl", ("muscle", "biceps femoris long", "right")),
    (f"{ROOT}/Left/VHF_Left_Muscle_TensorFasciaeLatae_smooth.stl", ("muscle", "tensor fasciae latae", "left")),
    (f"{ROOT}/Left/VHF_Left_Ligament_ACL_smooth.stl", ("ligament", "anterior cruciate", "left")),
    (f"{ROOT}/Right/VHF_Right_Ligament_MCL_smooth.stl", ("ligament", "medial collateral", "right")),
    (f"{ROOT}/Left/VHF_Left_Cartilage_PelvisAcetabulum_smooth.stl", ("cartilage", "pelvis acetabulum", "left")),
    (f"{ROOT}/Left/VHF_Left_Bone_Calcaneous_smooth.stl", ("bone", "calcaneous", "left")),
])
def test_classify_member_handles_typos_and_sides(member, expected):
    assert classify_member(member) == expected


def test_unknown_member_is_an_error():
    with pytest.raises(ValueError, match="Mystery"):
        classify_member("VHF/Left/Muscles/Mystery.stl")


def test_muscle_table_has_38_muscles_named_like_bodyparts3d():
    assert len(ANDREASSEN_MUSCLES) == 38
    box = trimesh.creation.box()
    item = TissueItem("muscle", "biceps femoris long", "left", "", "m.stl", box.vertices, box.faces)
    (part,) = tissue_to_parts([item], {("biceps femoris long", "left"): "FMA22357"})
    assert (part.id, part.names["en"], part.fma, part.origin) == (
        "AND:muscle:biceps-femoris-long:left", "Long head of left biceps femoris", "FMA22357", "perempuan-asli")
    assert part.system == "muscular" and part.notes == ("pose-disesuaikan",)


def test_connective_items_get_readable_names_and_skip_bones():
    box = trimesh.creation.box()
    acl = TissueItem("ligament", "anterior cruciate", "right", "", "a.stl", box.vertices, box.faces)
    bone = TissueItem("bone", "femur", "right", "", "b.stl", box.vertices, box.faces)
    (part,) = tissue_to_parts([acl, bone], {})
    assert (part.id, part.system, part.names["en"]) == (
        "AND:ligament:anterior-cruciate:right", "connective", "Right anterior cruciate ligament")


def test_align_andreassen_undoes_a_half_turn_about_the_vertical():
    from scipy.spatial.transform import Rotation
    from atlas_pipeline.andreassen import align_andreassen
    def lopsided(height, y0, neck):                                 # batang + "leher" ke satu sisi, tidak simetris
        shaft = trimesh.creation.box([0.03, height, 0.03]).apply_translation([0.1, y0 + height / 2, 0.0])
        side = trimesh.creation.box([neck, 0.03, 0.02]).apply_translation([0.1 + neck / 2, y0 + height - 0.02, 0.02])
        return trimesh.util.concatenate([shaft.subdivide().subdivide(), side.subdivide().subdivide()])
    femur = lopsided(0.4, 0.5, 0.07)
    tibia = lopsided(0.36, 0.1, 0.04)
    turn = Similarity(1.0, Rotation.from_rotvec([0, np.pi, 0]).as_matrix(), np.array([0.78, 0.0, -0.69]))
    items = [TissueItem("bone", "femur", "left", "", "f.stl", turn.apply(femur.vertices), femur.faces),
             TissueItem("bone", "tibia", "left", "", "t.stl", turn.apply(tibia.vertices), tibia.faces),
             TissueItem("muscle", "soleus", "left", "", "s.stl", turn.apply(tibia.vertices + [0, 0, -0.03]), tibia.faces)]
    aligned, offset = align_andreassen(items, {"FEMUR_LEFT": femur, "TIBIA_LEFT": tibia})
    assert offset > 100
    assert np.abs(aligned[0].vertices - femur.vertices).max() < 1e-3
    assert np.abs(aligned[2].vertices - (tibia.vertices + [0, 0, -0.03])).max() < 1e-3


def test_warp_ct_tissue_follows_bone_placements():
    femur = trimesh.creation.cylinder(radius=0.02, segment=[[0.1, 0.5, 0], [0.1, 0.9, 0]])
    shift = Similarity(1.0, np.eye(3), np.array([0.05, 0.0, 0.0]))
    fit = SkeletonFit(Similarity.identity(), {"FEMUR_LEFT": shift}, {"FEMUR_LEFT": "thigh-left"}, {}, frozenset())
    muscle = TissueItem("muscle", "vastus lateralis", "left", "", "m.stl", femur.vertices + [0.03, 0, 0], femur.faces)
    (moved,) = warp_ct_tissue([muscle], {"FEMUR_LEFT": femur}, fit)
    assert np.allclose(moved.vertices, muscle.vertices + [0.05, 0, 0], atol=1e-4)


@pytest.mark.realdata
def test_real_andreassen(raw_dir):
    import json
    from atlas_pipeline.andreassen import align_andreassen, read_andreassen
    from atlas_pipeline.bonehub import find_bonehub, load_bonehub
    from atlas_pipeline.fetch import require_andreassen
    items = read_andreassen(require_andreassen(raw_dir))
    muscles = [i for i in items if i.kind == "muscle"]
    assert len(muscles) == 76
    assert {i.side for i in muscles} == {"left", "right"} and sum(i.side == "left" for i in muscles) == 38
    assert len({(i.key, i.side) for i in muscles}) == 76
    from scipy.spatial import cKDTree
    stems = {k: v for k, v in find_bonehub(raw_dir).items() if k.startswith(("FEMUR_", "TIBIA_"))}
    bones = load_bonehub(stems)
    aligned, offset = align_andreassen(items, bones)
    residual = {}
    for item in aligned:
        if item.kind == "bone" and item.key in ("femur", "tibia"):
            stem = f"{item.key.upper()}_{item.side.upper()}"
            residual[stem] = float(cKDTree(bones[stem].vertices).query(item.vertices)[0].mean() * 1000)
    report = {"offsetMm": offset, "residualMm": residual,
              "kinds": {k: sum(i.kind == k for i in items) for k in ("muscle", "ligament", "cartilage", "bone")}}
    out = raw_dir.parent / "work" / "female"
    out.mkdir(parents=True, exist_ok=True)
    (out / "andreassen-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    assert len(residual) == 4 and max(residual.values()) <= 3.0, report

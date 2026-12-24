import json
from pathlib import Path

import numpy as np
import trimesh

from atlas_pipeline.package_body import build_male

FIX = Path(__file__).parent / "fixtures" / "bp3d"
LABELS = {"FMA5018": {"id": "tulang paha", "la": "femur"}}


def build(tmp_path):
    return build_male(FIX, tmp_path, LABELS)


def test_writes_one_glb_per_system_and_manifest(tmp_path):
    manifest = build(tmp_path)
    files = sorted(p.name for p in (tmp_path / "male").glob("*.glb"))
    assert files == ["arterial.glb", "connective.glb", "skeletal.glb", "urinary.glb"]
    assert len(manifest["parts"]) == 4
    assert json.loads((tmp_path / "male" / "manifest.draft.json").read_text("utf-8")) == manifest


def test_floor_is_zero_and_body_centered(tmp_path):
    parts = build(tmp_path)["parts"]
    lo = np.min([p["bounds"][0] for p in parts], axis=0)
    hi = np.max([p["bounds"][1] for p in parts], axis=0)
    assert abs(lo[1]) < 1e-9
    assert abs((lo[0] + hi[0]) / 2) < 1e-9 and abs((lo[2] + hi[2]) / 2) < 1e-9


def test_left_parts_are_positive_x_and_face_is_front(tmp_path):
    parts = {p["names"]["en"]: p for p in build(tmp_path)["parts"]}
    center_x = lambda p: (p["bounds"][0][0] + p["bounds"][1][0]) / 2
    assert center_x(parts["Left test femur"]) > 0 > center_x(parts["Right test artery"])
    nose_z = parts["Test nose"]["bounds"][1][2]
    assert nose_z == max(p["bounds"][1][2] for p in parts.values())


def test_glb_nodes_are_part_ids(tmp_path):
    build(tmp_path)
    scene = trimesh.load(tmp_path / "male" / "skeletal.glb", force="scene")
    assert set(scene.graph.nodes_geometry) == {"BP3D:FJ1"}


def test_names_side_origin_and_report(tmp_path):
    manifest = build(tmp_path)
    femur = next(p for p in manifest["parts"] if p["id"] == "BP3D:FJ1")
    assert femur["names"] == {"en": "Left test femur", "id": "tulang paha", "la": "femur"}
    assert (femur["side"], femur["origin"], femur["source"]) == ("left", "laki-laki-asli", "bodyparts3d")
    report = json.loads((tmp_path / "male" / "classification-report.json").read_text("utf-8"))
    assert report["default"] == ["Test nose"]


def test_side_corrections_flip_side_and_drop_labels(tmp_path, monkeypatch):
    from atlas_pipeline import package_body
    monkeypatch.setattr(package_body, "SIDE_CORRECTIONS", {"FJ1": "right"})
    femur = next(p for p in build(tmp_path)["parts"] if p["id"] == "BP3D:FJ1")
    assert femur["side"] == "right" and femur["names"] == {"en": "Right test femur"}


def _part(pid, name, system, mesh):
    from atlas_pipeline.parts import Part
    return Part(pid, system, "midline", "laki-laki-asli", "bodyparts3d", pid, {"en": name},
                np.asarray(mesh.vertices, float), np.asarray(mesh.faces))


def test_separate_bones_moves_the_clavicle_off_the_sternum_and_notes_it():
    import trimesh
    from atlas_pipeline.package_body import JOINT_OVERLAP_M, separate_bones
    sternum = trimesh.creation.box([0.04, 0.05, 0.02])
    clavicle = trimesh.creation.box([0.10, 0.012, 0.012]).apply_translation([0.068, 0.0, 0.0])  # 3 mm in
    parts, report = separate_bones([_part("S", "Manubrium", "skeletal", sternum),
                                    _part("C", "Left clavicle", "skeletal", clavicle)])
    moved = parts[1]
    assert report and report[0]["moved"] == "CLAVICLE_LEFT" and report[0]["overlapAfterMm"] <= JOINT_OVERLAP_M * 1000
    assert moved.vertices[:, 0].min() >= 0.02 - JOINT_OVERLAP_M - 1e-6
    assert "pose-disesuaikan" in moved.notes
    assert np.allclose(parts[0].vertices, sternum.vertices)


def test_tuck_under_skin_brings_a_poking_vein_in_and_leaves_inner_parts_and_the_eye():
    import trimesh
    from atlas_pipeline.package_body import tuck_under_skin
    outer = trimesh.creation.icosphere(subdivisions=5, radius=0.1)
    inner = trimesh.creation.icosphere(subdivisions=5, radius=0.098)
    inner.faces = inner.faces[:, ::-1]
    skin = trimesh.util.concatenate([outer, inner])  # a shell, as the male skin is
    vein = trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(
        *(lambda m: (m.vertices, m.faces))(trimesh.creation.cylinder(radius=0.002, height=0.06)), 0.002))
    vein.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    vein.apply_translation([0.0, 0.0, 0.104])  # lying on top of the skin
    deep = trimesh.creation.icosphere(subdivisions=2, radius=0.02)
    cornea = trimesh.creation.icosphere(subdivisions=2, radius=0.01).apply_translation([0.0, 0.0, 0.1])
    parts, report = tuck_under_skin([_part("K", "Skin", "integumentary", skin), _part("V", "Left vein", "venous", vein),
                                     _part("D", "Liver", "digestive", deep), _part("E", "Left cornea", "sensory", cornea)])
    assert [r["id"] for r in report] == ["V"]
    assert np.linalg.norm(parts[1].vertices, axis=1).max() < 0.1
    assert np.allclose(parts[2].vertices, deep.vertices) and np.allclose(parts[3].vertices, cornea.vertices)

import json
from pathlib import Path

import pytest

from atlas_pipeline.crosswalk import FIT_ONLY_BONES, andreassen_key_for, bonehub_stem_for, is_tooth


@pytest.mark.parametrize("name,stem", [
    ("Fifth thoracic vertebra", "VERTEBRA_T5"), ("Atlas", "VERTEBRA_C1"), ("Axis", "VERTEBRA_C2"),
    ("Body of sternum", "STERNUM"), ("Xiphoid process", "STERNUM"), ("Left temporal bone", "SKULL_CRANIAL_MAXILLA"),
    ("Mandible", "SKULL_MANDIBLE"), ("Left hip bone", "HIP_LEFT"), ("Left eighth rib", "RIB_8_LEFT"),
    ("Proximal phalanx of left thumb", "PHALANGE_HAND_1_LEFT"),
    ("Distal phalanx of right little toe", "PHALANGE_FOOT_5_RIGHT"),
    ("Navicular bone of left foot", "NAVICULAR_LEFT"), ("Left triquetral", "TRIQUETRUM_LEFT"),
    ("Left first metatarsal bone", "METATARSAL_1_LEFT"), ("Right fifth metacarpal bone", "METACARPAL_5_RIGHT"),
    ("Hyoid bone", None),
    # tambahan: nama lain dari daftar laki-laki
    ("Sacrum", "SACRUM"), ("Manubrium", "STERNUM"), ("Ethmoid", "SKULL_CRANIAL_MAXILLA"),
    ("Right inferior nasal concha", "SKULL_CRANIAL_MAXILLA"), ("Left medial cuneiform bone", "MEDIAL_CUNEIFORM_LEFT"),
    ("Right cuboid bone", "CUBOID_RIGHT"), ("Seventh cervical vertebra", "VERTEBRA_C7"),
    ("Fifth lumbar vertebra", "VERTEBRA_L5"), ("Middle phalanx of left ring finger", "PHALANGE_HAND_4_LEFT"),
    ("Right patella", "PATELLA_RIGHT"), ("Left scapula", "SCAPULA_LEFT"), ("Lower secondary canine tooth", None),
])
def test_bonehub_stem_for(name, stem):
    assert bonehub_stem_for(name) == stem


def test_every_male_bone_has_a_female_counterpart_or_rule():
    manifest = json.loads((Path(__file__).parents[2] / "public/models/male/manifest.json").read_text("utf-8"))
    loose = [p["names"]["en"] for p in manifest["parts"] if p["system"] == "skeletal"
             and bonehub_stem_for(p["names"]["en"]) is None and p["names"]["en"] not in FIT_ONLY_BONES
             and not is_tooth(p["names"]["en"])]
    assert loose == []


def test_andreassen_key_for():
    assert andreassen_key_for("Long head of right biceps femoris") == ("biceps femoris long", "right")
    assert andreassen_key_for("Left adductor minimus") == ("adductor magnus", "left")
    assert andreassen_key_for("Left fibularis brevis") is None
    assert andreassen_key_for("Right gemellus superior") == ("superior gemellus", "right")
    assert andreassen_key_for("Medial head of left gastrocnemius") == ("gastrocnemius medial", "left")

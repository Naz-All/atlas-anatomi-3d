import numpy as np
import trimesh

from atlas_pipeline.parts import Part
from atlas_pipeline.totalseg import drop_covered, read_totalseg, totalseg_to_parts


def _part(part_id, system, mesh):
    return Part(part_id, system, "none", "dipasang-dari-laki-laki", "bodyparts3d", part_id, {"en": part_id},
                np.asarray(mesh.vertices), np.asarray(mesh.faces))


def test_read_totalseg_gives_a_left_and_a_right_back_muscle_beside_the_spine():
    left, right = read_totalseg()
    assert (left.side, right.side) == ("left", "right")
    assert left.vertices[:, 0].mean() > right.vertices[:, 0].mean()        # body left is +X in atlas space
    assert 0.4 < np.ptp(left.vertices[:, 1]) < 0.7                        # sacrum to upper thorax, in metres
    parts = totalseg_to_parts([left, right])
    assert [p.id for p in parts] == ["TS:muscle:autochthon:left", "TS:muscle:autochthon:right"]
    assert all(p.origin == "perempuan-asli" and p.source == "totalsegmentator" and p.system == "muscular"
               for p in parts)
    assert parts[0].names["id"] == "Otot punggung dalam kiri"


def test_drop_covered_leaves_out_only_fitted_muscles_inside_the_original():
    original = _part("orig", "muscular", trimesh.creation.box(extents=[0.1, 0.5, 0.1]))
    inside = _part("inside", "muscular", trimesh.creation.icosphere(radius=0.03))
    half = trimesh.creation.icosphere(radius=0.03)
    half.apply_translation([0.05, 0.0, 0.0])                             # straddles the surface: half inside
    nerve = _part("nerve", "nervous", trimesh.creation.icosphere(radius=0.02))
    kept, dropped = drop_covered([inside, _part("half", "muscular", half), nerve], [original])
    assert [p.id for p in kept] == ["half", "nerve"]
    assert [row["id"] for row in dropped] == ["inside"] and dropped[0]["inside"] > 0.95

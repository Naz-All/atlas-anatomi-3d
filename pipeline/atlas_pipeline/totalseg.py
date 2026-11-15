"""Deep back muscles of the Visible Human Female, segmented from her CT with TotalSegmentator. The meshes in
`assets/totalseg/` were made once with `tools/totalseg_meshes.py`; they are in the frame of the BoneHub bones."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

from .andreassen import TissueItem
from .obj_mesh import to_atlas_space
from .parts import Part
from .skin_field import SkinField

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "totalseg"
# TotalSegmentator calls the erector spinae and transversospinal muscles of one side together "autochthon".
NAMES = {
    "left": {"en": "Left deep back muscles (erector spinae and transversospinal)", "id": "Otot punggung dalam kiri",
             "la": "Musculi dorsi proprii sinistri"},
    "right": {"en": "Right deep back muscles (erector spinae and transversospinal)",
              "id": "Otot punggung dalam kanan", "la": "Musculi dorsi proprii dextri"},
}
# A fitted male muscle with this share of its vertices inside the female mesh is the same tissue shown twice.
COVERED_MIN = 0.6
_FIELD_SAMPLES = 150_000


def read_totalseg(assets: Path = ASSETS) -> list[TissueItem]:
    items = []
    for side in ("left", "right"):
        path = assets / f"autochthon_{side}.stl"
        mesh = trimesh.load(path, file_type="stl", process=True, force="mesh")
        items.append(TissueItem("muscle", "deep back muscles", side, NAMES[side]["en"], path.name,
                                to_atlas_space(np.asarray(mesh.vertices)), np.asarray(mesh.faces)))
    return items


def totalseg_to_parts(items: list[TissueItem]) -> list[Part]:
    return [Part(f"TS:muscle:autochthon:{item.side}", "muscular", item.side, "perempuan-asli", "totalsegmentator",
                 item.member, dict(NAMES[item.side]), item.vertices, item.faces, notes=("pose-disesuaikan",))
            for item in items]


def drop_covered(fitted: list[Part], originals: list[Part], minimum: float = COVERED_MIN
                 ) -> tuple[list[Part], list[dict]]:
    """Fitted muscles that lie inside one of the original female muscles are left out; returns what was dropped."""
    fields = [SkinField(part.vertices, part.faces, samples=_FIELD_SAMPLES) for part in originals]
    kept, dropped = [], []
    for part in fitted:
        inside = max((float(np.mean(field.signed(part.vertices) < 0)) for field in fields), default=0.0)
        if part.system == "muscular" and inside >= minimum:
            dropped.append({"id": part.id, "name": part.names["en"], "inside": inside})
        else:
            kept.append(part)
    return kept, dropped



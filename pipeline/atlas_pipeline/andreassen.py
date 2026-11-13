"""Lower-limb muscles, knee ligaments and joint cartilage of the Visible Human Female (Andreassen et al. 2023).

The STL files share BoneHub's aligned-CT frame; they are moved into the HRA pose with a thin-plate spline built
from where each BoneHub bone was placed.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .bonehub import bone_segment
from .obj_mesh import to_atlas_space
from .parts import Part
from .registration import Similarity, icp
from .skeleton_fit import SkeletonFit
from .warp import ThinPlateWarp, sample_control_points

# (key, English name in BodyParts3D style) for the 38 muscles of the paper's Table 3.
ANDREASSEN_MUSCLES: tuple[tuple[str, str], ...] = (
    ("adductor brevis", "{Side} adductor brevis"),
    ("adductor longus", "{Side} adductor longus"),
    ("adductor magnus", "{Side} adductor magnus"),
    ("biceps femoris long", "Long head of {side} biceps femoris"),
    ("biceps femoris short", "Short head of {side} biceps femoris"),
    ("extensor digitorum longus", "{Side} extensor digitorum longus"),
    ("extensor hallucis longus", "{Side} extensor hallucis longus"),
    ("flexor digitorum longus", "{Side} flexor digitorum longus"),
    ("flexor hallucis longus", "{Side} flexor hallucis longus"),
    ("gastrocnemius lateral", "Lateral head of {side} gastrocnemius"),
    ("gastrocnemius medial", "Medial head of {side} gastrocnemius"),
    ("gluteus maximus", "{Side} gluteus maximus"),
    ("gluteus medius", "{Side} gluteus medius"),
    ("gluteus minimus", "{Side} gluteus minimus"),
    ("gracilis", "{Side} gracilis"),
    ("iliacus", "{Side} iliacus"),
    ("inferior gemellus", "{Side} gemellus inferior"),
    ("obturator externus", "{Side} obturator externus"),
    ("obturator internus", "{Side} obturator internus"),
    ("pectineus", "{Side} pectineus"),
    ("peroneus longus", "{Side} fibularis longus"),
    ("piriformis", "{Side} piriformis"),
    ("plantaris", "{Side} plantaris"),
    ("popliteus", "{Side} popliteus"),
    ("psoas major", "{Side} psoas major"),
    ("quadratus femoris", "{Side} quadratus femoris"),
    ("rectus femoris", "{Side} rectus femoris"),
    ("sartorius", "{Side} sartorius"),
    ("semimembranosus", "{Side} semimembranosus"),
    ("semitendinosus", "{Side} semitendinosus"),
    ("soleus", "{Side} soleus"),
    ("superior gemellus", "{Side} gemellus superior"),
    ("tensor fasciae latae", "{Side} tensor fasciae latae"),
    ("tibialis anterior", "{Side} tibialis anterior"),
    ("tibialis posterior", "{Side} tibialis posterior"),
    ("vastus intermedius", "{Side} vastus intermedius"),
    ("vastus lateralis", "{Side} vastus lateralis"),
    ("vastus medialis", "{Side} vastus medialis"),
)
_MUSCLE_KEYS = {key: template for key, template in ANDREASSEN_MUSCLES}
_KINDS = {"bone": "bone", "bones": "bone", "muscle": "muscle", "muscles": "muscle", "ligament": "ligament",
          "ligaments": "ligament", "cartilage": "cartilage", "cartilages": "cartilage", "fat": "fat"}
_SIDES = {"left": "left", "l": "left", "right": "right", "r": "right"}
_NOISE = {"vhf", "smooth", "final", "3d", "stl", "models"}
_ACRONYMS = {"acl": "anterior cruciate", "pcl": "posterior cruciate", "mcl": "medial collateral",
             "lcl": "lateral collateral"}
_TYPOS = {"illiacus": "iliacus", "quadratis": "quadratus", "semitendonosus": "semitendinosus"}
_WARP_TRUNK = {"SACRUM", "HIP_LEFT", "HIP_RIGHT", *{f"VERTEBRA_L{i}" for i in range(1, 7)}}
_FRAME_BONES = {"femur": "FEMUR", "tibia": "TIBIA"}


@dataclass
class TissueItem:
    kind: str
    key: str
    side: str
    name_en: str
    member: str
    vertices: np.ndarray
    faces: np.ndarray


def _words(text: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return [w.lower() for w in re.split(r"[\s_\-./]+", spaced) if w]


def _fix(word: str) -> str:
    word = _TYPOS.get(word, word)
    if re.match(r"l[ln]", word):  # an "l" scanned in place of a capital "I": lliacus, lnferior, lnternus
        word = "i" + word[1:]
    return _TYPOS.get(word, word)


def classify_member(member: str) -> tuple[str, str, str] | None:
    """(kind, key, side) of one zip member; None for fat, which is not used."""
    path_words = _words(member.rsplit(".", 1)[0])
    kind = next((_KINDS[w] for w in path_words if w in _KINDS), None)
    side = next((_SIDES[w] for w in path_words if w in _SIDES), "none")
    stem = member.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    words = [_fix(w) for w in _words(stem)
             if w not in _KINDS and w not in _SIDES and w not in _NOISE]
    words = [part for w in words for part in _ACRONYMS.get(w, w).split()]
    if kind == "fat":
        return None
    if kind in (None, "muscle"):
        words = [w for w in words if w != "head"]
    key = " ".join(words)
    if kind is None:
        if key not in _MUSCLE_KEYS:
            raise ValueError(f"anggota zip Andreassen tidak dikenal: {member}")
        kind = "muscle"
    if kind == "muscle" and key not in _MUSCLE_KEYS:
        raise ValueError(f"otot Andreassen tidak dikenal: {member}")
    return kind, key, side


def tissue_name(kind: str, key: str, side: str) -> str:
    if kind == "muscle":
        return _MUSCLE_KEYS[key].format(side=side, Side=side.capitalize())
    suffix = "" if kind == "bone" else f" {kind}"
    prefix = f"{side.capitalize()} " if side != "none" else ""
    name = f"{prefix}{key}{suffix}"
    return name[:1].upper() + name[1:]


def read_andreassen(zip_path: Path) -> list[TissueItem]:
    items = []
    with zipfile.ZipFile(zip_path) as archive:
        for member in sorted(n for n in archive.namelist() if n.lower().endswith(".stl")):
            found = classify_member(member)
            if found is None:
                continue
            kind, key, side = found
            mesh = trimesh.load(io.BytesIO(archive.read(member)), file_type="stl", process=True, force="mesh")
            items.append(TissueItem(kind, key, side, tissue_name(kind, key, side), member,
                                    to_atlas_space(np.asarray(mesh.vertices)), np.asarray(mesh.faces)))
    return items


def _frame_pairs(items: list[TissueItem], bones_ct: dict[str, trimesh.Trimesh]) -> list[tuple[np.ndarray, np.ndarray]]:
    pairs = []
    for item in items:
        if item.kind == "bone" and item.key in _FRAME_BONES and item.side != "none":
            stem = f"{_FRAME_BONES[item.key]}_{item.side.upper()}"
            if stem in bones_ct:
                pairs.append((item.vertices, np.asarray(bones_ct[stem].vertices)))
    return pairs


def align_andreassen(items: list[TissueItem], bones_ct: dict[str, trimesh.Trimesh]
                     ) -> tuple[list[TissueItem], float]:
    """Check Andreassen's frame against BoneHub's (same CT); if femur and tibia differ by more than 3 mm, move
    every item by a rigid ICP fit of those bones. Returns the items and the initial mean offset in mm."""
    pairs = _frame_pairs(items, bones_ct)
    if not pairs:
        raise ValueError("femur/tibia Andreassen atau BoneHub tidak ada untuk memeriksa kerangka koordinat")
    distances = [cKDTree(target).query(source)[0] for source, target in pairs]
    offset = float(np.concatenate(distances).mean() * 1000)
    if offset <= 3.0:
        return items, offset
    source = np.concatenate([s for s, _ in pairs])
    target = np.concatenate([t for _, t in pairs])
    tree = cKDTree(target)
    best, best_error = None, np.inf
    # The published STL files can be turned 180° relative to BoneHub (same CT, other axis convention), which ICP
    # alone cannot undo; try each half-turn after matching centroids and keep the best rigid fit.
    for rotvec in ([0, 0, 0], [np.pi, 0, 0], [0, np.pi, 0], [0, 0, np.pi]):
        rotation = Rotation.from_rotvec(rotvec).as_matrix()
        start = Similarity(1.0, rotation, target.mean(axis=0) - rotation @ source.mean(axis=0))
        found = icp(source, target, start, with_scale=False)
        error = float(tree.query(found.apply(source))[0].mean())
        if error < best_error:
            best, best_error = found, error
    return [replace(item, vertices=best.apply(item.vertices)) for item in items], offset


def warp_ct_tissue(items: list[TissueItem], bones_ct: dict[str, trimesh.Trimesh], fit: SkeletonFit
                   ) -> list[TissueItem]:
    stems = [s for s in sorted(bones_ct) if s in fit.placement
             and (s in _WARP_TRUNK or bone_segment(s) in ("thigh", "patella", "shank", "foot"))]
    sources, targets = [], []
    for stem in stems:
        points = sample_control_points(np.asarray(bones_ct[stem].vertices), np.asarray(bones_ct[stem].faces), 40,
                                       seed=21)
        sources.append(points)
        targets.append(fit.placement[stem].apply(points))
    warp = ThinPlateWarp.fit(np.concatenate(sources), np.concatenate(targets))
    return [replace(item, vertices=warp(item.vertices)) for item in items]


def tissue_to_parts(items: list[TissueItem], fma_by_key: dict[tuple[str, str], str]) -> list[Part]:
    parts = []
    for item in items:
        if item.kind not in ("muscle", "ligament", "cartilage"):
            continue
        system = "muscular" if item.kind == "muscle" else "connective"
        parts.append(Part(f"AND:{item.kind}:{item.key.replace(' ', '-')}:{item.side}", system, item.side,
                          "perempuan-asli", "andreassen", item.member,
                          {"en": tissue_name(item.kind, item.key, item.side)}, item.vertices, item.faces,
                          fma=fma_by_key.get((item.key, item.side)), notes=("pose-disesuaikan",)))
    return parts
